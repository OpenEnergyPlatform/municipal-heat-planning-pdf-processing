"""
upstream.py: Pulls the files a profile is written against, at the version
upstream currently calls its own.

A profile names its sources in `profiles/<name>/sources.json` (`docpipe.sources`). This
module resolves each one to a version, downloads it into a cache keyed by that
version, and returns a record of what it got. What a file is for (a closure to
snapshot, shapes to validate against, regions to offer) is the profile's.

Six kinds:

  release_asset  An asset of the repository's latest GitHub release. A
                 repository without a release is an error, unless the source
                 says `until_released`: then it is skipped with a note.
  release_file   A file in the repository at the tag of its latest release,
                 for a project that attaches nothing to its releases. The
                 same rule for a repository without a release.
  repo_files     Files at the head of a branch. The version is a digest over
                 their bytes. A source may name the commit its profile was
                 `reviewed` against, and the record then lists every file that
                 differs from that commit.
  repo_tree      Every file under some folders at the head of a branch, taken
                 from the branch's archive, for a tree a profile cannot name
                 file by file without the API. The version is a digest over
                 the files taken.
  sparql         A query against the OEKG endpoint. The token comes from the
                 environment variable `token_env` names and is written nowhere.
  url            One file at a fixed address, for a publisher that is not a
                 repository. Fetched again on every refresh; the version is a
                 digest over its bytes.

Of GitHub, only github.com (which redirects an archive to
codeload.github.com) and raw.githubusercontent.com are asked, never
api.github.com: the API allows 60 unauthenticated requests an hour per
address, and every user of a shared machine shares one address.

Network access goes through urllib with the proxy settings the environment
already has. A source whose server fails or that gives no reply is asked
again as a model request is, without a limit (owner decision 2026-11-14,
`_asked`); a source that cannot be fetched otherwise raises. A run against an
old ontology that believes it has the current one is what this module
prevents.

Author: Felix Vossel
"""
from __future__ import annotations

import datetime
import hashlib
import http.client
import io
import json
import logging
import os
import tarfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from docpipe.profile import ROOT, shared_file

log = logging.getLogger(__name__)

CACHE = Path(os.environ.get("DOCPIPE_UPSTREAM_CACHE")
             or shared_file("upstream", ROOT / "data" / "upstream"))
GITHUB = "https://github.com"
RAW = "https://raw.githubusercontent.com"
TIMEOUT = 120
AGENT = {"User-Agent": "docpipe-upstream"}


class UpstreamError(RuntimeError):
    """A source that could not be resolved or fetched.

    `status` is the HTTP status when there was one, so a file that does not
    exist (404) can be told apart from a server or a network that failed.
    """

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _no_reply(exc: BaseException) -> bool:
    """A request that got no reply at all: its connection could not be made
    or broke off (HTTPException covers IncompleteRead, a transfer the
    connection cut short, which is neither an OSError nor a URLError), or it
    timed out. These are the failures a model request counts as no reply
    (`providers.no_reply`), whose client wraps each of them, a name that did
    not resolve too, in its connection error. A URLError with no failure of
    the network behind it, such as an address urllib cannot ask ("unknown
    url type"), is a fault of our own, and asked again it fails again."""
    if isinstance(exc, urllib.error.URLError) \
            and not isinstance(exc, urllib.error.HTTPError):
        return isinstance(exc.reason, OSError)
    return isinstance(exc, (OSError, http.client.HTTPException))


def _asked(url: str, ask: Callable):
    """What *ask*() returns, asked again as a model request is (owner
    decision 2026-11-14, "Wiederholen wie Modell"): while the server answers
    a status of the rule `server_failure_statuses` (429, 5xx) or no reply
    comes (`_no_reply`), without a limit or as often as the rule
    `server_retry_most` says, each time after the wait of a request whose
    server failed (`runner.retry_wait`) and with a line in the log. Any
    other status, such as a 404, and any other failure raise at once: asked
    again, a refused request is refused again."""
    attempt = 0
    while True:
        attempt += 1
        try:
            return ask()
        except urllib.error.HTTPError as exc:
            failure, cause = UpstreamError(f"{url}: HTTP {exc.code}",
                                           exc.code), exc
        except (urllib.error.URLError, OSError,
                http.client.HTTPException) as exc:
            if not _no_reply(exc):
                raise UpstreamError(f"{url}: {exc!r}") from exc
            failure, cause = UpstreamError(f"{url}: {exc!r}"), exc
        # Read only when a request failed: the rules of the model requests.
        from docpipe import rules
        from docpipe.extraction import runner
        ranges, _timeout = runner.failure_statuses()
        if failure.status is not None and not any(
                low <= failure.status <= high for low, high in ranges):
            raise failure from cause
        most = rules.get("server_retry_most")
        if most and attempt >= most:
            raise failure from cause
        wait = runner.retry_wait(attempt, transport=True)
        log.warning("upstream: %s (attempt %d), asked again in %.0f s",
                    failure, attempt, wait)
        time.sleep(wait)


def _get(url: str, *, data: Optional[bytes] = None,
         headers: Optional[dict] = None) -> bytes:
    request = urllib.request.Request(url, data=data,
                                     headers={**AGENT, **(headers or {})})

    def ask() -> bytes:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.read()
    return _asked(url, ask)


def _location(url: str) -> Optional[str]:
    """Where `url` redirects to, without following it; None if it does not."""
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(url, headers=AGENT)

    def ask() -> Optional[str]:
        try:
            with opener.open(request, timeout=TIMEOUT):
                return None
        except urllib.error.HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308):
                return exc.headers.get("Location")
            raise
    return _asked(url, ask)


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _partial(target: Path) -> Path:
    """A file name of its own to write *target* to before it is moved into
    place, so that two threads storing one file do not write the same
    partial file (`shared`)."""
    return target.with_name(
        f"{target.name}.{os.getpid()}.{threading.get_ident()}.part")


def _store(url: str, target: Path, *, reuse: bool) -> dict:
    """Download `url` to `target` and describe the file.

    `reuse` for a file whose name already fixes its content (a release tag, a
    commit): it is kept if present. A branch head is always fetched again.
    """
    if not (reuse and target.is_file()):
        body = _get(url)
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = _partial(target)
        partial.write_bytes(body)
        partial.replace(target)
    return {"url": url, "path": str(target), "sha256": sha256(target),
            "bytes": target.stat().st_size}


def latest_release(repo: str) -> Optional[str]:
    """The tag of the latest release, or None if the repository has none.

    github.com answers /releases/latest with a redirect to the release's tag
    page, and a repository without a release with one to /releases.
    """
    target = _location(f"{GITHUB}/{repo}/releases/latest") or ""
    marker = "/releases/tag/"
    if marker in target:
        return target.split(marker, 1)[1].strip("/")
    if target.rstrip("/").endswith("/releases"):
        return None
    raise UpstreamError(f"{repo}: unexpected answer for the latest release: "
                        f"{target or 'no redirect'}")


def _released(name: str, source: dict, cache: Path, what: str, path: str,
              url: str) -> dict:
    """`path` of the latest release of the source's repository, from `url`
    (which names the tag as `{tag}`)."""
    repo = source["repo"]
    tag = latest_release(repo)
    if tag is None:
        if source.get("until_released"):
            return {"version": None, "files": [],
                    "note": f"{repo} has no release yet, skipped"}
        raise UpstreamError(f"{repo} has no release")
    try:
        record = _store(url.format(tag=tag), cache / name / tag / path,
                        reuse=True)
    except UpstreamError as exc:
        if exc.status != 404:
            raise
        raise UpstreamError(f"{repo} {tag} has no {what} {path!r} "
                            f"({exc})", 404) from exc
    return {"version": tag, "files": [record]}


def _release_asset(name: str, source: dict, cache: Path) -> dict:
    repo, asset = source["repo"], source["asset"]
    return _released(name, source, cache, "asset", asset,
                     f"{GITHUB}/{repo}/releases/download/{{tag}}/{asset}")


def _release_file(name: str, source: dict, cache: Path) -> dict:
    repo, path = source["repo"], source["file"]
    return _released(name, source, cache, "file", path,
                     f"{RAW}/{repo}/{{tag}}/{path}")


def _repo_files(name: str, source: dict, cache: Path) -> dict:
    repo, ref = source["repo"], source["ref"]
    files, digest = [], hashlib.sha256()
    for path in source["files"]:
        target = cache / name / "head" / ref / path
        record = _store(f"{RAW}/{repo}/{ref}/{path}", target, reuse=False)
        files.append({"repo_path": path, **record})
        digest.update(f"{path}\0{record['sha256']}\n".encode())
    out = {"version": digest.hexdigest()[:12], "ref": ref, "files": files}
    reviewed = source.get("reviewed")
    if reviewed:
        changed = []
        for record in files:
            path = record["repo_path"]
            try:
                old = _store(f"{RAW}/{repo}/{reviewed}/{path}",
                             cache / name / reviewed / path, reuse=True)
            except UpstreamError as exc:
                if exc.status != 404:
                    raise
                changed.append(f"{path} (new since {reviewed[:7]})")
                continue
            if old["sha256"] != record["sha256"]:
                changed.append(path)
        out["reviewed"] = reviewed
        out["changed_since_reviewed"] = changed
        if changed:
            out["compare"] = f"{GITHUB}/{repo}/compare/{reviewed}...{ref}"
    return out


def tree_members(body: bytes, paths, suffix: str = "") -> list:
    """[(path, data)] by path, for the regular files of a gzipped tar branch
    archive that sit under one of `paths` and end in `suffix`.

    GitHub puts every member under one top folder; a path is the name below
    it. A member that is absolute or climbs out with `..` is refused, so no
    name an archive carries can place a file outside the cache.
    """
    paths = tuple(paths)
    found = {}
    with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as archive:
        for member in archive:
            parts = member.name.replace("\\", "/").split("/")
            if member.name.startswith(("/", "\\")) or ".." in parts \
                    or (len(parts[0]) == 2 and parts[0][1] == ":"):
                raise UpstreamError(f"archive member {member.name!r} leaves "
                                    f"its folder")
            if not member.isreg():
                continue
            path = "/".join(parts[1:])
            if path.startswith(paths) and path.endswith(suffix):
                found[path] = archive.extractfile(member).read()
    return sorted(found.items())


def _repo_tree(name: str, source: dict, cache: Path) -> dict:
    repo, ref = source["repo"], source["ref"]
    body = _get(f"{GITHUB}/{repo}/archive/refs/heads/{ref}.tar.gz")
    members = tree_members(body, source["paths"], source.get("suffix", ""))
    if not members:
        raise UpstreamError(f"{repo} {ref} has no file under "
                            f"{list(source['paths'])}")
    files, digest = [], hashlib.sha256()
    for path, data in members:
        target = cache / name / "head" / ref / path
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = _partial(target)
        partial.write_bytes(data)
        partial.replace(target)
        record = {"repo_path": path, "path": str(target),
                  "sha256": sha256(target), "bytes": target.stat().st_size}
        files.append(record)
        digest.update(f"{path}\0{record['sha256']}\n".encode())
    return {"version": digest.hexdigest()[:12], "ref": ref, "files": files}


def sparql(endpoint: str, query: str, token: str) -> list:
    """[{variable: value}] from the OEKG endpoint.

    The endpoint answers with a JSON string that itself holds the JSON result,
    so the body is decoded twice.
    """
    body = _get(endpoint,
                data=json.dumps({"query": query, "format": "json"}).encode(),
                headers={"Content-Type": "application/json",
                         "Authorization": f"Token {token}"})
    result = json.loads(body)
    if isinstance(result, str):
        result = json.loads(result)
    return [{key: cell.get("value") for key, cell in binding.items()}
            for binding in result["results"]["bindings"]]


def _sparql(name: str, source: dict, cache: Path) -> dict:
    variable = source["token_env"]
    token = os.environ.get(variable, "").strip()
    if not token:
        raise UpstreamError(f"{name}: {variable} is not set; this source is "
                            f"read live from {source['endpoint']}")
    rows = sparql(source["endpoint"], source["query"], token)
    target = cache / name / "rows.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(rows, ensure_ascii=False, indent=1,
                                 sort_keys=True) + "\n", encoding="utf-8")
    return {"version": sha256(target)[:12], "rows": len(rows),
            "files": [{"path": str(target), "sha256": sha256(target),
                       "bytes": target.stat().st_size}]}


def _url(name: str, source: dict, cache: Path) -> dict:
    record = _store(source["url"], cache / name / source["file"], reuse=False)
    return {"version": record["sha256"][:12], "files": [record]}


KINDS = {"release_asset": _release_asset, "release_file": _release_file,
         "repo_files": _repo_files, "repo_tree": _repo_tree,
         "sparql": _sparql, "url": _url}


def fetch(sources: dict, cache: Path = CACHE) -> dict:
    """{name: record} for every source, in the order the profile names them."""
    out = {}
    for name, source in sources.items():
        kind = KINDS.get(source.get("kind"))
        if kind is None:
            raise UpstreamError(f"{name}: unknown kind {source.get('kind')!r}")
        out[name] = {"kind": source["kind"], **kind(name, source, Path(cache))}
    return out


def lock_path(profile: str, cache: Path = CACHE) -> Path:
    return Path(cache) / f"{profile}.lock.json"


def write_lock(profile: str, records: dict, cache: Path = CACHE) -> Path:
    path = lock_path(profile, cache)
    path.parent.mkdir(parents=True, exist_ok=True)
    stamped = {"fetched_at": datetime.datetime.now(datetime.timezone.utc)
               .isoformat(timespec="seconds"), "sources": records}
    path.write_text(json.dumps(stamped, ensure_ascii=False, indent=1,
                               sort_keys=True) + "\n", encoding="utf-8")
    return path


def load_lock(profile: str, cache: Path = CACHE) -> Optional[dict]:
    path = lock_path(profile, cache)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def files(record: Optional[dict], suffix: str = "") -> list:
    """The local paths of a record's files, optionally by suffix."""
    return [Path(f["path"]) for f in (record or {}).get("files") or ()
            if f["path"].endswith(suffix)]


def summary(name: str, record: dict) -> str:
    """One English log line per source."""
    if record.get("note"):
        return f"{name}: {record['note']}"
    line = f"{name}: {record['kind']} {record['version']}"
    if "rows" in record:
        line += f", {record['rows']} row(s)"
    if record.get("reviewed"):
        changed = record.get("changed_since_reviewed") or []
        line += (f", {len(changed)} file(s) changed since reviewed "
                 f"{record['reviewed'][:7]}: {', '.join(changed)} "
                 f"({record.get('compare')})" if changed
                 else f", unchanged since reviewed {record['reviewed'][:7]}")
    return line
