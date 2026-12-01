"""
server.py: The local server of `docpipe edit` and the one file guard.

`App` answers a request as plain data (method, path, query and body in, a
status and an object out), so every promise of the endpoints can be held to
without a socket. What an endpoint says comes from the logic beside it
(`specs.py`, `prompts.py`, `phrases.py`, `flow.py`, `measured.py`); this
module only reads the file, asks the logic and, where the logic says so,
writes. The drawing of the chat is drawn, checked, saved and tried through
/api/chat (`chatpage.py`).

`Files` is the one place the editor touches a file: it may write, and take a
file away, only inside the profile's own folder and read only inside the
folders of the profiles in
effect, the harvest it was given, the page itself, the generated
documentation and the folder the prompt review writes into
(`<temp>/docpipe-prompt-review`). One more guard writes the upstream cache
and nothing else: "Apply" of a fetch puts the fetched files and the lock
there (`sourcespage.apply`); a fetch itself writes only into a folder of its
own in the temp directory (`<temp>/docpipe-sources-fetch`). A path is
resolved first, so `..` and links cannot lead out. A trace is read by the run's own reader after the guard has
checked its path (`Files.checked`). A server that `docpipe edit` started
(start.py) has one more guard, which writes the note of a switch of the
profile and nothing else, into the temporary folder the command made for it.

A server runs on one profile. Where `docpipe edit` started it, the head of
the page offers every profile the installation finds; a switch to another
writes that profile and the server's port into the note and ends the server
once its answer is sent, and the command starts it again with that profile
(start.py). A server started otherwise offers only its own profile.

The HTTP layer binds 127.0.0.1 only, answers only a `Host` it knows (a page
of another site cannot reach the server by a name of its own) and takes a
POST only with the header the page sends (a form on another site cannot send
it). A request it answers without having read it to the end, a refusal, is
read off before the connection closes, so that the answer arrives. The
standard library is all this needs.

Author: Felix Vossel
"""
from __future__ import annotations

import dataclasses

import functools
import hashlib
import json
import logging
import os
import socket
import subprocess
import re
import sys
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from stat import S_ISFIFO
from typing import Callable, Optional, Sequence
from urllib.parse import parse_qsl, urlsplit

from .. import graphfile
from .. import newprofile
from .. import phrases as phrase_files
from .. import rules as rule_files
from .. import settings
from .. import shared
from .. import sources as source_files
from .. import upstream
from ..extraction import conditions
from ..extraction import flow as flow_files
from ..extraction import passflow
from ..extraction import spec as spec_module
from ..extraction import trace as trace_files
from ..profile import available_profiles
from . import chatpage
from . import flow as flow_view
from . import flowtry
from . import (changes, datafiles, graphpage, measured, phrases, prompts,
               rulespage, sourcespage, specs, staged, stagespage, start,
               statsview, trying)
from . import requests as recorded

LOG = logging.getLogger(__name__)

WEB = Path(__file__).resolve().parent / "web"
MAX_BODY = 64 * 1024 * 1024
GIT_TIMEOUT = 10          # seconds
RUN_TIMEOUT = 600         # seconds, each generating command
LINGER = 2.0              # seconds, reading off a request that was not read
WATCH = 0.5               # seconds between two looks at the command's pipe
STAMP_GLOB = "*.stamp.json"
EDIT_HEADER = "X-Docpipe-Edit"
REVIEW_FOLDER = "docpipe-prompt-review"     # what render_prompts.py writes to
PROMPT_ID = re.compile(r"[A-Za-z0-9_-]+/[A-Za-z0-9_-]+")
PAGE_LIMIT = 500                            # requests in one answer, at most
# the notes of a recorded request the preview shows
PREVIEW_NOTES = ("parameter", "coordinate", "owner", "value", "at", "attempt",
                 "ms", "prompt_tokens", "completion_tokens", "doc", "page",
                 "heading", "item", "sections")
# what the model of a try is reached with: never sent to the page
SECRET_SETTINGS = ("base_url", "api_key")
# what is served at "/": path -> (file in WEB, content type)
PAGES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/forms.js": ("forms.js", "text/javascript; charset=utf-8")}
# the built page (docpipe/editor/ui, `npm run build`) under /assets/: a plain
# file name, no folder, with one of these endings
ASSETS = "/assets/"
ASSET_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*")
ASSET_KINDS = {".js": "text/javascript; charset=utf-8",
               ".css": "text/css; charset=utf-8"}


def page_file(path: str) -> Optional[tuple]:
    """The file of the page a GET of *path* is answered with, as (its name
    in WEB, its content type); None where the page has no such file."""
    if path in PAGES:
        return PAGES[path]
    if path.startswith(ASSETS):
        name = path[len(ASSETS):]
        kind = ASSET_KINDS.get(os.path.splitext(name)[1])
        if kind and ASSET_NAME.fullmatch(name) and ".." not in name:
            return "assets/" + name, kind
    return None


# -- the one file guard --------------------------------------------------------

class Files:
    """Every byte the editor reads or writes itself goes through `open`."""

    def __init__(self, write_root: Path, read_roots: Sequence[Path]):
        self.write_root = Path(write_root).resolve()
        self.read_roots = [Path(root).resolve() for root in read_roots]

    @staticmethod
    def _inside(path: Path, root: Path) -> bool:
        return path == root or root in path.parents

    def _allowed(self, path: Path, writing: bool) -> bool:
        if self._inside(path, self.write_root):
            return True
        return not writing and any(self._inside(path, root)
                                   for root in self.read_roots)

    def _resolve(self, path, writing: bool) -> Path:
        resolved = Path(path).resolve()
        if not self._allowed(resolved, writing):
            raise PermissionError(
                f"{path} is outside what the editor may "
                f"{'write' if writing else 'read'}")
        return resolved

    def checked(self, path) -> Path:
        """*path* resolved, for a reader that opens the file itself;
        PermissionError where `open` would refuse it."""
        return self._resolve(path, False)

    def open(self, path, mode: str = "rb"):
        writing = any(flag in mode for flag in "wax+")
        return open(self._resolve(path, writing), mode)

    def read(self, path) -> bytes:
        with self.open(path, "rb") as handle:
            return handle.read()

    def write(self, path, data: bytes) -> None:
        """The whole file or the old one: written beside it, then put in its
        place."""
        target = self._resolve(path, True)
        os.makedirs(target.parent, exist_ok=True)   # inside the write root
        # a name of its own, so that two saves of one file at the same time
        # do not write the same temporary file
        temporary = target.with_name(
            f"{target.name}.{os.getpid()}-{threading.get_ident()}.editing")
        try:
            with self.open(temporary, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        except BaseException:
            try:
                temporary.unlink()
            except OSError:
                pass
            raise

    def remove(self, path) -> None:
        """A file of the profile's own folder is taken away; one that is
        not there is left as it is."""
        target = self._resolve(path, True)
        try:
            target.unlink()
        except FileNotFoundError:
            pass

    def digest(self, path) -> str:
        """The sha256 of a file's bytes, as hex."""
        sha = hashlib.sha256()
        with self.open(path, "rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                sha.update(block)
        return sha.hexdigest()

    def stamps(self, folder) -> list:
        """The stamp files directly in a folder, sorted."""
        resolved = self._resolve(folder, False)
        return sorted(resolved.glob(STAMP_GLOB))

    def tree(self, folder) -> list:
        """Every file below a folder, sorted; [] where there is none."""
        resolved = self._resolve(folder, False)
        if not resolved.is_dir():
            return []
        return sorted(path for path in resolved.rglob("*")
                      if path.is_file())


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# -- the application -----------------------------------------------------------

class _Refusal(Exception):
    """An answer the endpoint gives instead of a result."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


class App:
    """The endpoints of CONTRACT section 3, without a socket."""

    def __init__(self, profile, harvest: Optional[Path] = None,
                 root: Optional[Path] = None, cache: Optional[Path] = None,
                 fetch_root: Optional[Path] = None,
                 switch: Optional[Callable[[str], None]] = None,
                 home: Optional[Path] = None):
        # how a switch to another profile is said to the command that
        # started this server (start.py); None: it offers only its own
        self.switch = switch
        self.switched: Optional[str] = None
        if root is None:
            from ..profile import ROOT
            root = ROOT
        # where "Apply" writes a fetch, and where "Fetch" pulls into
        self.cache = Path(cache or upstream.CACHE).resolve()
        self.fetch_root = Path(fetch_root
                               or sourcespage.fetch_root()).resolve()
        self.cache_files = Files(self.cache, [self.fetch_root])
        self.profile = profile
        self.root = Path(root).resolve()
        self.harvest = Path(harvest).resolve() if harvest else None
        folder = Path(profile.package_dir)
        roots = [Path(p.package_dir) for p in profile.lineage()]
        self.review_root = Path(tempfile.gettempdir()) / REVIEW_FOLDER
        roots += [WEB, self.root / "docs", self.review_root]
        if self.harvest:
            roots.append(self.harvest)
        # the documents' folders of stages 4 and 5, with their request
        # logs and the pictures those requests showed (owner request
        # 2026-11-19, A3)
        self.processed = Path(profile.processed_dir).resolve()
        roots.append(self.processed)
        self.files = Files(folder, roots)
        self.traces = recorded.Traces(
            self.harvest, lines=lambda path: trace_files.lines(
                self.files.checked(path)), stages=self.processed,
            profile=profile)
        spec_path = profile.component("extraction", "SPEC_PATH")
        # A profile made with a draft of its spec and no spec yet (`docpipe
        # init --shapes`, a new profile of the page): its Spec tab edits the
        # draft, and the spec is written once the draft lacks nothing.
        draft = folder / newprofile.DRAFT_FILE
        # threads change the pair together (`_set_paths`), read it together
        self._paths = shared.Shared(
            [spec_path, draft if spec_path is None and draft.is_file()
             else None], "spec and draft path")
        # the project a new profile is made in (`newprofile`)
        self.home = Path(home or settings.project_dir()).resolve()
        # built once, whole before any thread sees it; `reset` where a fetch
        # changed the vocabulary
        self._snapshot_once = shared.Once(self._load_snapshot,
                                          "ontology snapshot")
        # {trace name: (state of its file, what its requests say)}, counted
        # by one thread per name at a time (`_measuring`): two pages that
        # asked at once each read the whole trace.
        self._measured = shared.PerKey("trace facts")
        self._measuring = shared.Locks("trace facts being measured")

    @property
    def spec_path(self):
        return self._paths.copy()[0]

    @spec_path.setter
    def spec_path(self, value) -> None:
        with self._paths.changing() as paths:
            paths[0] = value

    @property
    def draft_path(self):
        return self._paths.copy()[1]

    @draft_path.setter
    def draft_path(self, value) -> None:
        with self._paths.changing() as paths:
            paths[1] = value

    def _set_paths(self, spec, draft) -> None:
        """Both at once, so that no thread sees one of them changed."""
        with self._paths.changing() as paths:
            paths[:] = [spec, draft]

    # -- helpers --

    def shown(self, path) -> str:
        """A path as the user sees it: relative to the repository with
        forward slashes where it lies under it, else absolute."""
        resolved = Path(path).resolve()
        try:
            return resolved.relative_to(self.root).as_posix()
        except ValueError:
            return resolved.as_posix()

    def snapshot(self) -> Optional[dict]:
        """The ontology snapshot of the profile, loaded once; None where the
        profile has none."""
        return self._snapshot_once.get()

    def _load_snapshot(self) -> Optional[dict]:
        load = self.profile.component("vocabulary", "load")
        return load() if load else None

    def _stamps(self) -> Optional[list]:
        return None if self.harvest is None \
            else self.files.stamps(self.harvest)

    def _git(self, *args: str) -> Optional[str]:
        try:
            done = subprocess.run(
                ["git", "-C", str(self.root), *args], capture_output=True,
                text=True, encoding="utf-8", errors="replace",
                timeout=GIT_TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            return None
        return done.stdout if done.returncode == 0 else None

    def _git_bytes(self, *args: str) -> Optional[bytes]:
        """Like `_git`, the bytes as git wrote them (no newline is
        changed); None where git refuses."""
        try:
            done = subprocess.run(["git", "-C", str(self.root), *args],
                                  capture_output=True, timeout=GIT_TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            return None
        return done.stdout if done.returncode == 0 else None

    def _spec_entries(self) -> Optional[dict]:
        """The entries the profile's spec adds to a condition's open
        properties (its value types, the built-in ones among them), None
        where it has no spec or draft the page can read."""
        path = next(filter(None, self._paths.copy()), None)
        try:
            data = json.loads(self.files.read(path)) if path else None
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        own = data.get("value_types")
        return {"value_types": tuple(spec_module.BUILTIN_TYPES) + tuple(
            name for name in (own if isinstance(own, dict) else {})
            if name not in spec_module.BUILTIN_TYPES)}

    def _need_spec(self) -> Path:
        spec_path, draft_path = self._paths.copy()
        if spec_path is None and draft_path is not None:
            return draft_path
        if spec_path is None:
            raise _Refusal(404, f"profile {self.profile.name!r} has no "
                                f"extraction spec")
        return Path(spec_path)

    @staticmethod
    def _need_data(body) -> dict:
        if not isinstance(body, dict):
            raise _Refusal(400, "the body must be a JSON object")
        if not isinstance(body.get("data"), dict):
            raise _Refusal(400, "the body needs \"data\": the spec as an "
                                "object")
        return body["data"]

    # -- the request --

    def call(self, method: str, path: str, query: dict,
             body) -> tuple:
        """(status, object) of a request: nothing is raised."""
        try:
            return self._route(method.upper(), path, query or {}, body)
        except _Refusal as exc:
            return exc.status, {"error": exc.message}
        except PermissionError as exc:
            return 403, {"error": str(exc)}
        except Exception as exc:
            LOG.exception("%s %s failed", method, path)
            return 500, {"error": f"{type(exc).__name__}: {exc}"}

    def _route(self, method: str, path: str, query: dict, body) -> tuple:
        routes = {
            "/api/state": ("GET", self._state),
            "/api/profile": ("GET", self._profile),
            "/api/profile/switch": ("POST", self._profile_switch),
            "/api/profile/new": ("POST", self._profile_new),
            "/api/spec": ("GET", self._spec),
            "/api/spec/check": ("POST", self._check),
            "/api/spec/save": ("POST", self._save),
            "/api/spec/copy": ("POST", self._copy),
            "/api/spec/remove": ("POST", self._remove),
            "/api/terms": ("GET", self._terms),
            "/api/stats": ("GET", self._stats),
            "/api/generate": ("POST", self._generate),
            "/api/prompts": ("GET", self._prompts),
            "/api/prompt": ("GET", self._prompt),
            "/api/prompt/check": ("POST", self._prompt_check),
            "/api/prompt/save": ("POST", self._prompt_save),
            "/api/review": ("POST", self._review),
            "/api/phrases": ("GET", self._phrases),
            "/api/phrases/check": ("POST", self._phrases_check),
            "/api/phrases/save": ("POST", self._phrases_save),
            "/api/phrases/shown": ("POST", self._phrases_shown),
            "/api/requests": ("GET", self._requests),
            "/api/request/preview": ("POST", self._request_preview),
            "/api/request/try": ("POST", self._request_try),
            "/api/request/try/stop": ("POST", self._request_try_stop),
            "/api/flow": ("GET", self._flow),
            "/api/flow/check": ("POST", self._flow_check),
            "/api/flow/save": ("POST", self._flow_save),
            "/api/flow/measured": ("POST", self._flow_measured),
            "/api/flow/try": ("POST", self._flow_try),
            "/api/flow/documents": ("GET", self._flow_documents),
            "/api/flow/passes": ("GET", self._pass_list),
            "/api/flow/pass": ("GET", self._pass),
            "/api/flow/pass/check": ("POST", self._pass_check),
            "/api/flow/pass/save": ("POST", self._pass_save),
            "/api/chat": ("GET", self._chat),
            "/api/chat/check": ("POST", self._chat_check),
            "/api/chat/save": ("POST", self._chat_save),
            "/api/chat/template": ("POST", self._chat_template),
            "/api/chat/try": ("POST", self._chat_try),
            "/api/rules": ("GET", self._rules),
            "/api/rules/check": ("POST", self._rules_check),
            "/api/rules/save": ("POST", self._rules_save),
            "/api/rules/measured": ("POST", self._rules_measured),
            "/api/machine/save": ("POST", self._machine_save),
            "/api/sources": ("GET", self._sources),
            "/api/sources/check": ("POST", self._sources_check),
            "/api/sources/save": ("POST", self._sources_save),
            "/api/sources/fetch": ("POST", self._sources_fetch),
            "/api/sources/apply": ("POST", self._sources_apply),
            "/api/sources/take": ("POST", self._sources_take),
            "/api/stages": ("GET", self._stages),
            "/api/stages/measured": ("POST", self._stages_measured),
            "/api/data": ("GET", self._data),
            "/api/data/file": ("GET", self._data_file),
            "/api/data/check": ("POST", self._data_check),
            "/api/data/save": ("POST", self._data_save),
            "/api/graph": ("GET", self._graph),
            "/api/graph/check": ("POST", self._graph_check),
            "/api/graph/save": ("POST", self._graph_save),
            "/api/graph/probe": ("POST", self._graph_probe),
            "/api/graph/preview": ("POST", self._graph_preview),
            "/api/graph/try_block": ("POST", self._graph_try_block),
            "/api/graph/python": ("POST", self._graph_python),
            "/api/graph/probe/cancel": ("POST", self._graph_probe_cancel),
            "/api/changes": ("GET", self._changes),
            "/api/changes/revert": ("POST", self._changes_revert),
        }
        if path not in routes:
            raise _Refusal(404, f"no such endpoint: {path}")
        wanted, handler = routes[path]
        if method != wanted:
            raise _Refusal(405, f"{path} takes {wanted}")
        if wanted == "POST" and not isinstance(body, dict):
            raise _Refusal(400, "the body must be a JSON object")
        if path.startswith("/api/spec"):
            self._need_spec()
        # a condition about the kind of value of a field is checked against
        # the value types of the profile's spec (`conditions.added`)
        with conditions.added(self._spec_entries()):
            answer = handler(query, body)
        # a handler that answers with another status gives (status, object)
        status, said = answer if isinstance(answer, tuple) else (200, answer)
        if wanted == "POST":
            said = changes.with_effect(path, said, self._harvest_documents,
                                       self._read_by_rule)
        return status, said

    def _harvest_documents(self) -> Optional[int]:
        """How many documents the harvest of the page holds (the count the
        head shows), None where it has none."""
        if self.harvest is None:
            return None
        try:
            return len(self.files.stamps(self.harvest))
        except OSError:
            return None

    def _read_by_rule(self, name) -> tuple:
        """(whether the documents read from now on read the rule *name*,
        the stages that read it, `stagespage.stages_reading`)."""
        one = rule_files.registry(self.profile).get(name)
        if one is None:
            return True, []
        return (stagespage.harvest_reads(one),
                stagespage.stages_reading(one))

    # -- endpoints --

    def _state(self, query, body) -> dict:
        folder = Path(self.profile.package_dir)
        shown_spec = next(filter(None, self._paths.copy()), None)
        branch = self._git("rev-parse", "--abbrev-ref", "HEAD")
        status = self._git("status", "--porcelain", "--", str(folder))
        changed: list = []
        for line in (status or "").splitlines():
            name = line[3:].split(" -> ")[-1].strip().strip('"')
            if name:
                changed.append(name)
        return {
            "profile": self.profile.name,
            "profiles": self._profiles(),
            "spec": self.shown(shown_spec) if shown_spec else None,
            "branch": branch.strip() if branch else None,
            "changed": changed,
            "harvest": self.harvest.as_posix() if self.harvest else None,
            "harvest_documents": (len(self.files.stamps(self.harvest))
                                  if self.harvest else None),
            "tabs": ["spec", "prompts", "flow", "sources", "graph",
                     "stages"],
            # the file each tab edits, as the head of the page names it
            # (owner request 2026-11-19, A9)
            "files": {
                "spec": self.shown(shown_spec) if shown_spec else None,
                "prompts": self.shown(folder / "prompts"),
                "flow": self.shown(flow_files.path_of(self.profile)),
                "sources": self.shown(source_files.path_of(self.profile)),
                "graph": self.shown(graphfile.path_of(self.profile))},
        }

    def _profiles(self) -> list:
        """The profiles the head of the page offers: every one the
        installation finds where the server can switch, else its own."""
        if self.switch is None:
            return [self.profile.name]
        return sorted(set(available_profiles()) | {self.profile.name})

    def _profile(self, query, body) -> dict:
        return {"profile": self.profile.name, "profiles": self._profiles()}

    def _profile_switch(self, query, body) -> dict:
        """A switch to another of the offered profiles: said to the command,
        which starts the server again with it once this answer is sent
        (`_Handler.do_POST`); the own profile is no switch."""
        name = body.get("profile")
        offered = self._profiles()
        if not isinstance(name, str) or name not in offered:
            raise _Refusal(400, f"no profile {name!r} to switch to "
                                f"(offered: {', '.join(offered)})")
        if name == self.profile.name:
            return {"profile": name, "restart": False}
        self.switch(name)
        self.switched = name
        return {"profile": name, "restart": True}

    def _profile_new(self, query, body) -> dict:
        """A new profile in the profile folder of the project (owner request
        2026-11-14, wish 5): empty, extending the profile docpipe brings, or
        a copy of one the installation finds; the addresses of an ontology,
        shapes and a graph its sources, fetched before anything is written;
        a draft of its spec from the shapes fetched or from the small shape
        docpipe brings, made as `docpipe init --shapes` makes it. Says what
        was written and what the draft still lacks; the head then switches
        to it."""
        if not isinstance(body, dict):
            raise _Refusal(400, "the body must be a JSON object")
        name = str(body.get("name") or "").strip()
        start = body.get("start", "empty")
        copy_of = body.get("from") if start == "copy" else None
        drafted = body.get("draft", "none")
        if start not in ("empty", "copy") \
                or drafted not in ("none", "shapes", "bundled"):
            raise _Refusal(400, "start is empty or copy, draft none, shapes "
                                "or bundled")
        try:
            newprofile.check_name(name)
            if start == "copy" and copy_of not in available_profiles():
                raise newprofile.ProfileError(
                    f"no profile {copy_of!r} to copy")
            sources = newprofile.addressed_sources(body.get("addresses"))
            if drafted == "shapes" and "shapes" not in sources:
                raise newprofile.ProfileError(
                    "a draft from the shapes needs the address of the "
                    "shapes")
            # Fetched before anything is written: an address that gives
            # nothing leaves no half of a profile behind.
            records = upstream.fetch(sources, self.cache) if sources else {}
            draft = None
            if start == "empty" and drafted == "shapes":
                draft, _ = newprofile.draft_from_shapes(
                    upstream.files(records["shapes"])[0])
            elif start == "empty" and drafted == "bundled":
                draft, _ = newprofile.draft_from_shapes(True)
            written = newprofile.write_profile(
                self.home, name, copy_of=copy_of, draft=draft,
                sources=sources)
            if records:
                upstream.write_lock(name, records, self.cache)
        except (newprofile.ProfileError, upstream.UpstreamError,
                OSError, IndexError) as exc:
            raise _Refusal(400, str(exc))
        return {"profile": name, "written": [self.shown(p) for p in written],
                "missing": newprofile.missing(draft),
                "fetched": sorted(records),
                "switch": self.switch is not None}

    def _spec(self, query, body) -> dict:
        raw = self.files.read(self._need_spec())
        data = specs.parse(raw)
        snapshot = self.snapshot()
        drafting = self._drafting()
        return {"data": data, "base": sha256(raw),
                **({"draft": True, "missing": newprofile.missing(data)}
                   if drafting else {}),
                "form": specs.form(self.profile),
                "library": specs.library(data),
                "pin": specs.pin(data, snapshot) if snapshot else {},
                "notes": specs.notes(data, snapshot) if snapshot else [],
                "ontology": specs.ontology_lists(snapshot, self.profile)}

    def _check(self, query, body) -> dict:
        data = self._need_data(body)
        spec = self._need_spec()
        report = specs.judge(self.files.read(spec), data, self._stamps(),
                             self.snapshot(), self.shown(spec))
        report.pop("text", None)        # the page gets the diff
        return report

    def _drafting(self) -> bool:
        spec_path, draft_path = self._paths.copy()
        return spec_path is None and draft_path is not None

    def _save_draft(self, raw: bytes, data: dict) -> dict:
        """The draft as the page has it, whatever it still lacks; and, once
        it lacks nothing, the spec and the graph file beside it, as `docpipe
        compile apply --out` writes them (owner request 2026-11-14, wish 5:
        the strict check takes the draft once a real example is in)."""
        from ..compile import draft as drafting
        report = specs.judge(raw, data, None, None,
                             self.shown(self.draft_path))
        text = report.pop("text").encode("utf-8")
        self.files.write(self.draft_path, text)
        missing = newprofile.missing(data)
        report.update(saved=True, base=sha256(text), draft=True,
                      missing=missing)
        if missing:
            return report
        folder = self.draft_path.parent
        spec = folder / "extraction_spec.json"
        self.files.write(spec, (json.dumps(
            drafting.finished(data), ensure_ascii=False, indent=1)
            + "\n").encode("utf-8"))
        graph = folder / graphfile.FILE
        said = drafting.graph_file(data)
        if said and not graph.exists():
            self.files.write(graph, graphfile.dump(said).encode("utf-8"))
        from ..compile import examples as proposing
        kept = drafting.set_aside(self.draft_path, spec, self.files, with_it=(
            proposing.review_path(self.draft_path),))
        self._set_paths(spec, None)
        report.update(draft=False, spec_written=self.shown(spec),
                      **({"draft_kept": self.shown(kept)} if kept else {}))
        return report

    def _save(self, query, body) -> dict:
        data = self._need_data(body)
        spec = self._need_spec()
        raw = self.files.read(spec)
        if body.get("base") != sha256(raw):
            return {"saved": False, "reason": "moved",
                    "message": "the file changed on disk since the page "
                               "loaded it; reload it before saving"}
        if self._drafting():
            return self._save_draft(raw, data)
        report, written = specs.save(
            raw, data, confirm=bool(body.get("confirm")),
            stamps=self._stamps(), snapshot=self.snapshot(),
            name=self.shown(spec))
        if written is not None:
            self.files.write(spec, written)
            report["base"] = sha256(written)
        return report

    def _copy(self, query, body) -> dict:
        data = self._need_data(body)
        kind = body.get("kind")
        try:
            if kind == "field":
                made = specs.copy_field(data, body.get("field"),
                                        body.get("key"))
            elif kind == "coordinate":
                made = specs.copy_coordinate(
                    data, body.get("field"), body.get("coordinate"),
                    body.get("key"))
            else:
                raise _Refusal(400, f"kind must be field or coordinate, "
                                    f"not {kind!r}")
        except specs.Refused as exc:
            return {"ok": False, "error": exc.said()}
        return {"ok": True, "data": made}

    def _remove(self, query, body) -> dict:
        data = self._need_data(body)
        kind = body.get("kind")
        if not isinstance(kind, str):
            raise _Refusal(400, "the body needs \"kind\"")
        named = {key: value for key, value in body.items()
                 if key not in ("data", "kind")}
        try:
            made = specs.remove(data, kind, **named)
        except specs.Refused as exc:
            return {"ok": False, "error": exc.said()}
        return {"ok": True, "data": made}

    def _terms(self, query, body) -> dict:
        snapshot = self.snapshot()
        if not snapshot:
            return {"terms": [], "total": 0}
        try:
            limit = int(query.get("limit", 50))
        except (TypeError, ValueError):
            raise _Refusal(400, "limit must be a whole number") from None
        return specs.terms(snapshot, query.get("q", ""), limit)

    def _generated(self) -> dict:
        """{path: sha256} of what the generating commands write."""
        paths = self.files.tree(self.root / "docs")
        schema = Path(self.profile.package_dir) / "extraction_schema.json"
        if schema.is_file():
            paths.append(schema)
        return {path.resolve(): self.files.digest(path) for path in paths}

    def _generate(self, query, body) -> dict:
        commands = [[sys.executable, "-m", "docpipe.extraction.schema",
                     self.profile.name, "--write"]]
        if (self.root / "scripts" / "build_docs.py").exists():
            commands.append([sys.executable, "scripts/build_docs.py",
                             "--out", "docs"])
        before = self._generated()
        environment = dict(os.environ, PYTHONUTF8="1")
        ok, printed = True, []
        for command in commands:
            try:
                done = subprocess.run(
                    command, cwd=self.root, env=environment,
                    capture_output=True, text=True, encoding="utf-8",
                    errors="replace", timeout=RUN_TIMEOUT)
            except (OSError, subprocess.SubprocessError) as exc:
                ok = False
                printed.append(f"{' '.join(command[1:])}: "
                               f"{type(exc).__name__}: {exc}")
                continue
            ok = ok and done.returncode == 0
            printed.append(done.stdout + done.stderr)
        after = self._generated()
        changed = sorted(self.shown(path) for path, digest in after.items()
                         if before.get(path) != digest)
        return {"ok": ok, "changed": changed,
                "output": "\n".join(text for text in printed if text)}

    # -- helpers of the prompts tab --

    @staticmethod
    def _text_of(source, key: str) -> str:
        value = source.get(key) if isinstance(source, dict) else None
        if not isinstance(value, str):
            raise _Refusal(400, f"\"{key}\" is needed, as text")
        return value

    def _prompt_id(self, source) -> str:
        value = self._text_of(source, "id")
        if not PROMPT_ID.fullmatch(value):
            raise _Refusal(404, f"no such prompt: {value!r}")
        return value

    def _disk(self, prompt_id: str) -> dict:
        """The file a run loads for the prompt, with its bytes."""
        try:
            return prompts.on_disk(self.profile, prompt_id, self.files.read)
        except FileNotFoundError:
            raise _Refusal(404, f"profile {self.profile.name!r} has no "
                                f"prompt {prompt_id!r}") from None

    def _module(self, source) -> str:
        value = self._text_of(source, "module")
        if value not in phrase_files.MODULES:
            raise _Refusal(404, f"no such module: {value!r}; one of "
                                f"{list(phrase_files.MODULES)}")
        return value

    def _trace(self, source):
        name = self._text_of(source, "trace")
        try:
            return self.traces.load(name)
        except KeyError:
            raise _Refusal(404, f"no such trace: {name!r}") from None

    @staticmethod
    def _edits(body) -> dict:
        edits = body.get("edits", {})
        if not isinstance(edits, dict) or not all(
                isinstance(text, str) for text in edits.values()):
            raise _Refusal(400, "\"edits\" is an object: prompt id -> its "
                                "text")
        return edits

    @staticmethod
    def _whole(query: dict, key: str, default: int, least: int) -> int:
        try:
            value = int(query.get(key) or default)
        except (TypeError, ValueError):
            raise _Refusal(400, f"{key} must be a whole number") from None
        if value < least:
            raise _Refusal(400, f"{key} must be at least {least}")
        return value

    def _report(self, report: dict) -> dict:
        """A report of the logic for the page: what a save writes is
        dropped, a path is shown."""
        out = {key: value for key, value in report.items() if key != "text"}
        if out.get("creates") is not None:
            out["creates"] = self.shown(out["creates"])
        return out

    @staticmethod
    def _moved(what: str) -> tuple:
        return 409, {"saved": False, "reason": "moved",
                     "message": f"{what} changed on disk since the page "
                                f"loaded it; reload it before saving"}

    # -- the prompts --

    def _no_trace(self, which: Optional[str] = None) -> Optional[str]:
        """Why the page has no recorded request to show, None where a
        request log is there: one of the harvest folder or of the folders
        of the documents (stages 4 and 5), for *which* "harvest" one of the
        harvest folder."""
        if self.traces.names(which):
            return None
        if which == "harvest" or not self.processed.is_dir():
            return ("No harvest folder was given to the page (--harvest), "
                    "so there is no request log to show."
                    if self.harvest is None
                    else "The harvest folder holds no request log "
                         "(*.trace.jsonl.gz), so there is no request to "
                         "show.")
        return ("Neither the harvest folder nor the folders of the "
                "documents hold a request log (*.trace.jsonl.gz), so there "
                "is no request to show."
                if self.harvest is not None
                else "No harvest folder was given to the page (--harvest), "
                     "and the folders of the documents hold no request log "
                     "of stage 4 or 5, so there is no request to show.")

    def _stats(self, query, body) -> dict:
        """The newest statistics file of the harvest folder, reduced to
        what the Spec tab shows (owner request 2026-11-27, point 6)."""
        return statsview.newest(self.harvest, self.files)

    def _prompts(self, query, body) -> dict:
        found = self.traces.names()
        note = self._no_trace()
        return {
            "profile": self.profile.name,
            "lineage": [one.name for one in self.profile.lineage()],
            "prompts": prompts.listing(self.profile),
            "steps": prompts.steps_asking(self.profile),
            # the stages whose requests are read from the documents'
            # folders: a prompt of one of them is shown with that stage's
            # request logs (owner request 2026-11-19, A3)
            "stages": list(prompts.STAGE_REQUESTS),
            "modules": list(phrase_files.MODULES),
            "try": {**{key: value for key, value
                       in trying.settings().items()
                       if key not in SECRET_SETTINGS},
                    "limit": trying.limit_of(self.profile)},
            # where a request of the visuals (stage 5) is tried
            "try_vision": {**{key: value for key, value
                              in trying.settings("vlm").items()
                              if key not in SECRET_SETTINGS},
                           "limit": trying.limit_of(self.profile)},
            "traces": found, "traces_note": note}

    def _prompt(self, query, body) -> dict:
        prompt_id = self._prompt_id(query)
        self._disk(prompt_id)                   # 404 where nobody has it
        shown = prompts.detail(self.profile, prompt_id, self.files.read)
        for key in ("path", "target"):
            shown[key] = self.shown(shown[key])
        return shown

    def _prompt_check(self, query, body) -> dict:
        prompt_id = self._prompt_id(body)
        raw = self._text_of(body, "raw")
        return self._report(prompts.judge(self.profile, prompt_id, raw,
                                          self._disk(prompt_id)))

    def _prompt_save(self, query, body):
        prompt_id = self._prompt_id(body)
        raw = self._text_of(body, "raw")
        disk = self._disk(prompt_id)
        if body.get("base") != sha256(disk["bytes"]):
            return self._moved("the prompt")
        report, data, target = prompts.save(self.profile, prompt_id, raw,
                                            disk)
        report = self._report(report)
        if data is not None:
            self.files.write(target, data)
            report["sha256"] = sha256(data)
            report["path"] = self.shown(target)
        return report

    def _review(self, query, body) -> dict:
        name = self.profile.name
        steps = [("profile check", [sys.executable, "-m", "docpipe",
                                    "preflight", "--profile", name]),
                 ("before and after",
                  [sys.executable, "scripts/render_prompts.py", "--profile",
                   name, "--before", "HEAD"])]
        environment = dict(os.environ, PYTHONUTF8="1")
        out = []
        for title, command in steps:
            step = {"name": title, "command": " ".join(command[1:])}
            try:
                done = subprocess.run(
                    command, cwd=self.root, env=environment,
                    capture_output=True, text=True, encoding="utf-8",
                    errors="replace", timeout=RUN_TIMEOUT)
            except (OSError, subprocess.SubprocessError) as exc:
                step.update(ok=False, stdout="",
                            output=f"{type(exc).__name__}: {exc}")
            else:
                step.update(ok=done.returncode == 0, stdout=done.stdout,
                            output=done.stdout + done.stderr)
            out.append(step)
        out[1]["summary"] = self._summary(out[1].get("stdout", ""))
        for step in out:
            step.pop("stdout", None)
        return {"ok": all(step["ok"] for step in out), "steps": out}

    def _summary(self, printed: str) -> Optional[str]:
        """The summary.md of the folder render_prompts.py names in its last
        line, None where it names none or the file cannot be read."""
        lines = [line for line in printed.splitlines() if line.strip()]
        if not lines or not lines[-1].startswith("written to "):
            return None
        folder = lines[-1][len("written to "):].strip()
        try:
            return self.files.read(Path(folder) / "summary.md").decode(
                "utf-8", errors="replace")
        except OSError:                 # PermissionError among them
            return None

    # -- the sentences --

    def _phrases(self, query, body) -> dict:
        module = self._module(query)
        shown = phrases.detail(self.profile, module, self.files.read)
        shown["path"] = self.shown(shown["path"])
        return shown

    @staticmethod
    def _table(body) -> dict:
        table = body.get("table")
        if not isinstance(table, dict):
            raise _Refusal(400, "\"table\" is an object: the name of a "
                                "sentence -> its words")
        return table

    def _phrases_check(self, query, body) -> dict:
        module = self._module(body)
        return self._report(phrases.judge(self.profile, module,
                                          self._table(body),
                                          self.files.read))

    def _phrases_save(self, query, body):
        module = self._module(body)
        table = self._table(body)
        own = phrase_files.path_of(self.profile, module)
        current = sha256(self.files.read(own)) if own.is_file() else None
        if body.get("base") != current:
            return self._moved("the sentence file")
        report, data, target = phrases.save(
            self.profile, module, table, self.files.read,
            confirm=bool(body.get("confirm")))
        report = self._report(report)
        if data is not None:
            self.files.write(target, data)
            report["sha256"] = sha256(data)
            report["path"] = self.shown(target)
        return report

    def _phrases_shown(self, query, body) -> dict:
        module = self._module(body)
        key = self._text_of(body, "key")
        new = self._text_of(body, "text")
        trace = self._trace(body)
        made = phrases.detail(self.profile, module, self.files.read)
        row = next((one for one in made["sentences"] if one["key"] == key),
                   None)
        if row is None:
            raise _Refusal(404, f"no sentence {key!r} in {module}")
        old = row["text"][0] if isinstance(row["text"], list) \
            else row["text"]
        return phrases.shown_in(trace.requests, old, new)

    # -- the flow --

    def _flow_file(self) -> tuple:
        """(the profile's own flow file, its bytes or None where it has
        none), every file of the flow's line checked by the guard before
        the run's loader reads it."""
        for _name, path in flow_files.line(self.profile):
            self.files.checked(path)
        own = flow_files.path_of(self.profile)
        return own, (self.files.read(own) if own.is_file() else None)

    def _computes(self) -> bool:
        return self.profile.component("compute", "questions") is not None

    def _flow(self, query, body) -> dict:
        own, raw = self._flow_file()
        data = specs.parse(self.files.read(self.spec_path)) \
            if self.spec_path else None
        return {**flow_view.view(self.profile, raw, data, self.shown,
                                 self._computes(), self._project_path()),
                "harvest": self.harvest is not None,
                "traces": self.traces.names("harvest")}

    def _flow_check(self, query, body) -> dict:
        own, raw = self._flow_file()
        report = flow_view.judge(self.profile, raw, body.get("numbers"),
                                 self.shown(own), body.get("tree"))
        report.pop("text", None)        # the page gets the diff
        return report

    def _flow_save(self, query, body) -> dict:
        own, raw = self._flow_file()
        report, written, remove = flow_view.save(
            self.profile, raw, body.get("numbers"), body.get("base"),
            self.shown(own), body.get("tree"))
        if written is not None:
            self.files.write(own, written)
        elif remove:
            self.files.remove(own)
        return report

    # -- the flows of the follow-up passes --

    def _pass_file(self, name) -> tuple:
        """(the profile's own file of the flow *name*, its bytes or None
        where it has none). The name is one of the flows of the profile
        before any path is made of it, so that it cannot name a file."""
        if not isinstance(name, str) or name not in passflow.names(
                self.profile) or name == passflow.MAIN:
            raise _Refusal(404, f"no flow of a follow-up pass named "
                           f"{name!r}")
        for _owner, path in passflow.line(self.profile, name):
            self.files.checked(path)
        own = passflow.path_of(self.profile, name)
        return own, (self.files.read(own) if own.is_file() else None)

    def _pass_list(self, query, body) -> dict:
        """The flows of the follow-up passes a run of the profile can
        start, each with where the profile writes its own file of it."""
        return {"passes": [
            {"name": one["name"], "file": self.shown(one["path"]),
             "own": one["own"], "starts_from": one["starts_from"]}
            for one in flow_view.pass_names(self.profile)]}

    def _pass(self, query, body) -> dict:
        name = query.get("name")
        own, raw = self._pass_file(name)
        return flow_view.pass_view(self.profile, raw, name, self.shown)

    def _pass_check(self, query, body) -> dict:
        name = body.get("name")
        own, raw = self._pass_file(name)
        report = flow_view.pass_judge(self.profile, raw, name,
                                      self.shown(own), body.get("tree"))
        report.pop("text", None)        # the page gets the diff
        return report

    def _pass_save(self, query, body) -> dict:
        name = body.get("name")
        own, raw = self._pass_file(name)
        report, written, remove = flow_view.pass_save(
            self.profile, raw, name, body.get("base"), self.shown(own),
            body.get("tree"))
        if written is not None:
            self.files.write(own, written)
        elif remove:
            self.files.remove(own)
        return report

    # -- the drawing of the chat --

    def _chat_file(self) -> tuple:
        """(the profile's own drawing of the chat, its bytes or None where
        it has none), every file of the drawing's line checked by the guard
        before the chat's loader reads it."""
        from ..inference import chatflow
        for _name, path in chatflow.line(self.profile):
            self.files.checked(path)
        own = chatflow.path_of(self.profile)
        return own, (self.files.read(own) if own.is_file() else None)

    def _chat_templates_file(self) -> tuple:
        """(the profile's own file of templates of the chat, its bytes or
        None where it has none), every file of the templates' line checked
        by the guard before it is read."""
        from ..inference import chatflow
        for _name, path in chatflow.templates_line(self.profile):
            self.files.checked(path)
        own = chatflow.templates_path(self.profile)
        return own, (self.files.read(own) if own.is_file() else None)

    def _chat(self, query, body) -> dict:
        own, raw = self._chat_file()
        _templates, templates_raw = self._chat_templates_file()
        db = self._corpus_db()
        return {**chatpage.view(self.profile, raw, self.shown, templates_raw),
                "db": str(db) if db else None}

    def _chat_template(self, query, body) -> dict:
        """Keeps a group of steps of the drawing as a template of the
        profile's own library (`chatpage.save_template`)."""
        own, raw = self._chat_templates_file()
        report, written = chatpage.save_template(
            self.profile, raw, body.get("base"), self.shown(own),
            body.get("template"))
        if written is not None:
            self.files.write(own, written)
        return report

    def _chat_check(self, query, body) -> dict:
        own, raw = self._chat_file()
        report = chatpage.judge(self.profile, raw, self.shown(own),
                                body.get("tree"))
        report.pop("text", None)        # the page gets the diff
        return report

    def _chat_save(self, query, body) -> dict:
        own, raw = self._chat_file()
        report, written, remove = chatpage.save(
            self.profile, raw, body.get("base"), self.shown(own),
            body.get("tree"))
        if written is not None:
            self.files.write(own, written)
        elif remove:
            self.files.remove(own)
        return report

    def _chat_try(self, query, body) -> dict:
        """One turn of the drawing on the page with made-up answers, on a
        document of the corpus database or a plan made up from the
        examples of the spec; nothing sent (`chatpage.try_turn`)."""
        own, raw = self._chat_file()
        tree = body.get("tree")
        if tree is None:
            tree = chatpage.drawn(self.profile, raw)
        document = body.get("document")
        if document is None:
            spec = None
            if self.spec_path:
                from ..extraction import runner as runner_map
                spec = runner_map.load_spec(specs.parse(
                    self.files.read(self.spec_path)))
            sources = chatpage.example_sources(spec)
            label = chatpage.EXAMPLE_LABEL
        else:
            db = self._corpus_db(body)
            if db is None:
                raise _Refusal(400, "no corpus database: try the example "
                                    "plan, or give \"db\"")
            try:
                sources = flowtry.sources_of(db, int(document),
                                             body.get("pages"))
            except flowtry.Refused as exc:
                raise _Refusal(400, str(exc))
            label = flowtry.title_of(db, int(document))
        try:
            return chatpage.try_turn(
                self.profile, tree, sources,
                question=body.get("question") or "",
                route=body.get("route") or "auto",
                as_json=bool(body.get("as_json")),
                scopes=body.get("scopes"), mode=body.get("mode") or "nothing",
                label=label)
        except chatpage.Refused as exc:
            raise _Refusal(400, str(exc))

    def _corpus_db(self, body: Optional[dict] = None) -> Optional[Path]:
        db = (body or {}).get("db") or getattr(self.profile, "db_path", None)
        return Path(db) if db and Path(db).is_file() else None

    def _flow_documents(self, query, body) -> dict:
        """The documents of the corpus database a try can read, None where
        the page knows no database."""
        db = self._corpus_db()
        found = flowtry.documents(db, str(query.get("q") or "")) if db else []
        return {"db": str(db) if db else None, "documents": found}

    def _flow_try(self, query, body) -> dict:
        """The drawing on the page tried on one document with made-up
        answers, nothing sent (`flowtry.run`)."""
        tree = body.get("tree")
        if tree is None:
            tree = flow_files.load(self.profile).tree
        numbers = flow_files.in_effect(self.profile)
        edited = body.get("numbers")
        if isinstance(edited, dict):
            good = {k: v for k, v in edited.items()
                    if flow_files.problem(k, v) is None}
            numbers = dataclasses.replace(numbers, **good)
        if not self.spec_path:
            raise _Refusal(400, "this profile has no extraction spec")
        from ..extraction import runner as runner_map
        spec = runner_map.load_spec(specs.parse(
            self.files.read(self.spec_path)))
        document = body.get("document")
        db = None
        try:
            if document is None:
                sources = flowtry.example_sources(spec)
            else:
                db = self._corpus_db(body)
                if db is None:
                    raise _Refusal(400, "no corpus database: try the "
                                        "example plan, or give \"db\"")
                sources = flowtry.sources_of(db, int(document),
                                             body.get("pages"))
            return flowtry.run(self.profile, spec, tree, numbers, sources,
                               body.get("mode") or "nothing", db_path=db)
        except flowtry.Refused as exc:
            raise _Refusal(400, str(exc))

    def _facts(self, name: str) -> dict:
        """What the requests of the trace *name* say (`measured.facts`),
        counted once per state of its file."""
        path = self.traces.path_of(name)
        if path is None:
            raise _Refusal(404, f"no such trace: {name!r}")
        stat = path.stat()
        key = (stat.st_mtime_ns, stat.st_size)
        with self._measuring.held(name):
            hit = self._measured.peek(name)
            if hit is None or hit[0] != key:
                hit = self._measured.put(name, (key, measured.facts(
                    measured.light(trace_files.lines(
                        self.files.checked(path))))))
        return hit[1]

    def _flow_measured(self, query, body) -> dict:
        numbers = body.get("numbers")
        numbers = numbers if isinstance(numbers, dict) else {}
        # the harvest's traces only: a request of stage 4 or 5 is asked in
        # no box of the flow
        names = [one["name"] for one in self.traces.names("harvest")]
        why = self._no_trace("harvest")
        if why:
            return {"harvest": self.harvest is not None, "why": why,
                    "traces": 0, "requests": 0, "says": {}, "steps": {},
                    "notes": []}
        wanted = body.get("trace")
        if wanted is not None and not isinstance(wanted, str):
            raise _Refusal(400, "trace must be the name of a trace or null")
        found = measured.joined([self._facts(name) for name
                                 in ([wanted] if wanted else names)])
        return {"harvest": True, "why": None,
                "traces": 1 if wanted else len(names),
                "requests": found["requests"],
                "says": measured.says(found, numbers),
                "steps": found["steps"], "notes": measured.notes(found)}

    # -- the rules --

    def _rules_file(self) -> tuple:
        """(the profile's own rules file, its bytes or None where it has
        none), every file of the rules' line checked by the guard before
        the run's loader reads it."""
        for _name, path in rule_files.line(self.profile):
            self.files.checked(path)
        own = rule_files.path_of(self.profile)
        return own, (self.files.read(own) if own.is_file() else None)

    def _rules(self, query, body) -> dict:
        tab = query.get("tab") or "spec"
        if tab not in rule_files.TABS:
            raise _Refusal(400, f"tab must be one of "
                                f"{', '.join(rule_files.TABS)}, not {tab!r}")
        own, raw = self._rules_file()
        tree = flow_files.load(self.profile).tree
        return rulespage.view(self.profile, tab, raw, self.shown,
                              flow_view.own_at(tree),
                              rulespage.steps_by_kind(tree))

    def _rules_measured(self, query, body) -> dict:
        """What the request logs of the harvest folder say about the rules
        that have a counter (`measured.rules_say`), at the values in
        `numbers` ({rule: value}) where a count is made against one; nothing
        where the page has no harvest folder or it holds no log."""
        numbers = body.get("numbers")
        numbers = numbers if isinstance(numbers, dict) else {}
        why = self._no_trace("harvest")
        if why:
            return {"harvest": self.harvest is not None, "why": why,
                    "requests": 0, "says": {}}
        found = measured.joined([self._facts(one["name"]) for one
                                 in self.traces.names("harvest")])
        return {"harvest": True, "why": None, "requests": found["requests"],
                "says": measured.rules_say(found, numbers)}

    def _rules_check(self, query, body) -> dict:
        own, raw = self._rules_file()
        report = rulespage.judge(self.profile, raw, body.get("values"),
                                 self.shown(own))
        report.pop("text", None)
        return report

    def _rules_save(self, query, body) -> dict:
        own, raw = self._rules_file()
        report, written, remove = rulespage.save(
            self.profile, raw, body.get("values"), body.get("base"),
            self.shown(own))
        if written is not None:
            self.files.write(own, written)
        elif remove:
            self.files.remove(own)
        if written is not None or remove:
            rule_files.reset()
        return report

    def _project_path(self) -> Path:
        """The project file the values of the machine are written to: the
        one that applies to this process, else a new one beside the
        repository's root."""
        return Path(settings.project_file()
                    or self.root / settings.PROJECT_FILE).resolve()

    def _machine_save(self, query, body) -> dict:
        """Values of the machine into the project file, never into a file
        of the repository (`rulespage.machine_save`)."""
        return rulespage.machine_save(self.profile, body.get("values"),
                                      self._project_path(), self.shown)

    # -- the sources --

    def _sources_file(self) -> tuple:
        own = source_files.path_of(self.profile)
        return own, (self.files.read(own) if own.is_file() else None)

    def _spec_raw(self) -> Optional[dict]:
        if self.spec_path is None or not Path(self.spec_path).is_file():
            return None
        return specs.parse(self.files.read(self.spec_path))

    def _sources(self, query, body) -> dict:
        own, raw = self._sources_file()
        return sourcespage.view(self.profile, raw, self.shown, self.cache,
                                self.snapshot(), self._spec_raw())

    def _sources_check(self, query, body) -> dict:
        own, raw = self._sources_file()
        report = sourcespage.judge(self.profile, raw, body.get("data"),
                                   self.shown(own))
        report.pop("text", None)
        return report

    def _sources_save(self, query, body) -> dict:
        own, raw = self._sources_file()
        report, written = sourcespage.save(self.profile, raw,
                                           body.get("data"),
                                           body.get("base"), self.shown(own))
        if written is not None:
            self.files.write(own, written)
        return report

    # -- the stages before the harvest (owner request 2026-11-19, A1) --

    def _stage_logs(self, stage: Optional[str]) -> list:
        return ([one["name"] for one in self.traces.names(stage)]
                if stage else [])

    def _stages(self, query, body) -> dict:
        return stagespage.view(self.profile, self._stage_logs)

    def _stage_facts(self, name: str) -> dict:
        """What the requests of the stage log *name* say
        (`measured.facts`), read with each reply checked as the stage
        checks it, counted once per state of its file."""
        path = self.traces.path_of(name)
        if path is None:
            raise _Refusal(404, f"no such trace: {name!r}")
        stat = path.stat()
        key = (stat.st_mtime_ns, stat.st_size)
        with self._measuring.held(name):
            hit = self._measured.peek(name)
            if hit is None or hit[0] != key:
                read = recorded.Trace(path, list(trace_files.lines(
                    self.files.checked(path))), self.profile)
                hit = self._measured.put(name, (key, measured.facts(
                    read.requests)))
        return hit[1]

    def _stages_measured(self, query, body) -> dict:
        stage = body.get("stage")
        known = {one["key"]: one for one in stagespage.STAGES}
        if stage not in known or not known[stage]["log"]:
            raise _Refusal(400, "stage is the key of a stage that writes a "
                                "request log")
        names = self._stage_logs(known[stage]["log"])
        return stagespage.says(self.profile, stage,
                               [self._stage_facts(name) for name in names])

    # -- the data files of the profile (owner request 2026-11-19, A2) --

    def _data(self, query, body) -> dict:
        return {"files": datafiles.listing(self.profile, self.files.read)}

    def _data_name(self, source) -> str:
        name = self._text_of(source, "name")
        try:
            datafiles.find(self.profile, name)
        except KeyError:
            raise _Refusal(404, f"no such data file: {name!r}") from None
        return name

    def _data_file(self, query, body) -> dict:
        shown = datafiles.detail(self.profile, self._data_name(query),
                                 self.files.read)
        shown["path"] = self.shown(shown["path"])
        if shown.get("view") == "schema":
            shown["fetched_at"] = sourcespage.fetched_at(self.profile,
                                                         self.cache)
        return shown

    def _data_check(self, query, body) -> dict:
        name = self._data_name(body)
        try:
            report = datafiles.judge(self.profile, name, body.get("entries"),
                                     self.files.read)
        except datafiles.Refused as exc:
            raise _Refusal(400, str(exc)) from None
        report.pop("text", None)
        return report

    def _data_save(self, query, body):
        name = self._data_name(body)
        try:
            datafiles.kept(self.profile, name)
        except datafiles.Refused as exc:
            raise _Refusal(400, str(exc)) from None
        if body.get("base") != datafiles.current(self.profile, name,
                                                 self.files.read):
            return self._moved(f"the data file {name}")
        try:
            report, data, target = datafiles.save(
                self.profile, name, body.get("entries"), self.files.read)
        except datafiles.Refused as exc:
            raise _Refusal(400, str(exc)) from None
        self.files.write(target, data)
        return {**report, "saved": True, "file": self.shown(target)}

    def _sources_fetch(self, query, body) -> dict:
        try:
            return sourcespage.fetch(self.profile, self.fetch_root,
                                     self.cache, self._spec_raw())
        except (upstream.UpstreamError, OSError) as exc:
            raise _Refusal(502, f"the fetch failed and wrote nothing outside "
                                f"{self.shown(self.fetch_root)}: {exc}")
        except ValueError as exc:
            raise _Refusal(400, str(exc))

    def _fetch_of(self, body) -> Optional[Path]:
        wanted = body.get("fetch")
        if wanted is None:
            return None
        try:
            return sourcespage.fetched(self.fetch_root, wanted)
        except ValueError as exc:
            raise _Refusal(404, str(exc))

    def _sources_apply(self, query, body) -> dict:
        where = self._fetch_of(body)
        if where is None:
            raise _Refusal(400, "the body needs \"fetch\": the id a fetch "
                                "answered with")
        done = sourcespage.apply(self.profile, where, self.files.write,
                                 self.cache_files.write, self.cache)
        forget = self.profile.component("vocabulary", "forget")
        if forget is not None:
            forget()
        self._snapshot_once.reset()
        done["lock"] = self.shown(done["lock"])
        done["profile_files"] = [self.shown(one)
                                 for one in done["profile_files"]]
        return done

    def _sources_take(self, query, body) -> dict:
        spec_raw = self._spec_raw()
        if spec_raw is None:
            raise _Refusal(404, f"profile {self.profile.name!r} has no "
                                f"extraction spec")
        where = self._fetch_of(body)
        if where is None:
            snapshot = self.snapshot()
            files = sourcespage.shape_files(self.profile, self.cache)
        else:
            snapshot = sourcespage._snapshot_of(
                where / "profile" / "vocabulary.json")
            files = sourcespage.shape_files(self.profile, where / "cache")
        chosen = body.get("chosen")
        if not isinstance(chosen, list):
            raise _Refusal(400, "the body needs \"chosen\": a list of "
                                "{id, action, into}")
        return sourcespage.take(spec_raw, chosen, snapshot, self.profile,
                                files)

    # -- the graph --

    def _graph_file(self) -> tuple:
        for _name, path in graphfile.line(self.profile):
            self.files.checked(path)
        own = graphfile.path_of(self.profile)
        return own, (self.files.read(own) if own.is_file() else None)

    def _spec_object(self):
        """The spec the page edits, as the run reads it; None where it has
        none or cannot be read (the Spec tab says why)."""
        raw = self._spec_raw()
        if raw is None:
            return None
        from ..extraction import runner as runner_map
        try:
            return runner_map.load_spec(raw)
        except Exception:
            return None

    def _graph(self, query, body) -> dict:
        own, raw = self._graph_file()
        return graphpage.view(
            self.profile, raw, self.shown, self._spec_raw(),
            sourcespage.shape_files(self.profile, self.cache),
            self.snapshot(), self._spec_object(), self.harvest)

    def _graph_check(self, query, body) -> dict:
        own, raw = self._graph_file()
        report = graphpage.judge(self.profile, raw, body.get("data"),
                                 self.shown(own), self._spec_object())
        report.pop("text", None)
        return report

    def _graph_preview(self, query, body) -> dict:
        """One document of the harvest written as the drawing on the page
        says, nothing saved and no model asked."""
        if self.harvest is None:
            raise _Refusal(400, "the page was started without a harvest "
                                "(docpipe edit --harvest DIR): there is "
                                "nothing to write a graph of")
        try:
            return graphpage.preview(
                self.profile, body.get("data"), self.harvest,
                body.get("document"), self._corpus_db(body),
                bool(body.get("strict")), self._spec_object())
        except graphpage.PreviewError as exc:
            raise _Refusal(400, str(exc))

    def _graph_try_block(self, query, body) -> dict:
        """What one block of the drawing on the page was given and gave
        while one document of the harvest was written, nothing saved and no
        model asked."""
        if self.harvest is None:
            raise _Refusal(400, "the page was started without a harvest "
                                "(docpipe edit --harvest DIR): there is "
                                "nothing to write a graph of")
        try:
            return graphpage.try_block(
                self.profile, body.get("data"), self.harvest,
                body.get("document"), body.get("where"),
                self._corpus_db(body), bool(body.get("strict")),
                self._spec_object())
        except graphpage.PreviewError as exc:
            raise _Refusal(400, str(exc))

    def _graph_python(self, query, body) -> dict:
        """A block of the drawing on the page as Python that does the same,
        nothing saved."""
        return graphpage.python_of_block(self.profile, body.get("ref"),
                                         body.get("kind"))

    def _graph_save(self, query, body) -> dict:
        own, raw = self._graph_file()
        report, written, remove = graphpage.save(
            self.profile, raw, body.get("data"), body.get("base"),
            self.shown(own), self._spec_object())
        if written is not None:
            self.files.write(own, written)
        elif remove:
            self.files.remove(own)
        if written is not None or remove:
            graphfile.reset()
        return report

    def _graph_probe_cancel(self, query, body) -> dict:
        """Ends the writing a "Test write" started, if one runs."""
        return {"cancelled": graphpage.cancel()}

    def _changes(self, query, body) -> dict:
        """The files of the profile that differ from the last commit, each
        with its diff (the head's badge opens this)."""
        top = self._git("rev-parse", "--show-toplevel")
        top = top.strip() if top else None
        return {"files": changes.listing(
            self._git, str(self.profile.package_dir), self._read_or_none,
            top)}

    def _read_or_none(self, path) -> Optional[bytes]:
        try:
            return self.files.read(path)
        except FileNotFoundError:
            return None

    def _changes_revert(self, query, body) -> tuple:
        """The committed bytes of one changed file put back, through the
        guarded write and only where the file is as the list showed it."""
        top = self._git("rev-parse", "--show-toplevel")
        if not top:
            raise _Refusal(400, "the folder is not in a git repository")
        done = changes.revert(
            self._git, self._git_bytes, self.files.write, self._read_or_none,
            top.strip(), str(self.profile.package_dir), body.get("file"),
            body.get("base"))
        if done[1].get("saved"):
            rule_files.reset()
            graphfile.reset()
        return done

    def _graph_probe(self, query, body) -> dict:
        if self.harvest is None:
            raise _Refusal(400, "the page was started without a harvest "
                                "(docpipe edit --harvest DIR): there is "
                                "nothing to write a graph of")
        db = body.get("db") or getattr(self.profile, "db_path", None)
        if not db or not Path(db).is_file():
            raise _Refusal(400, f"no corpus database at {db}: give \"db\"")
        try:
            return graphpage.probe(self.profile, body.get("data"),
                                   self.harvest, Path(db),
                                   stamp=time.strftime("%Y%m%d-%H%M%S"))
        except graphfile.GraphError as exc:
            raise _Refusal(400, str(exc))
        except graphpage.Cancelled:
            return {"cancelled": True}
        except (RuntimeError, subprocess.SubprocessError) as exc:
            raise _Refusal(502, str(exc))

    # -- the recorded requests --

    def _requests(self, query, body) -> dict:
        trace = self._trace(query)
        offset = self._whole(query, "offset", 0, 0)
        limit = min(self._whole(query, "limit", 100, 1), PAGE_LIMIT)
        every = trace.requests
        scope = list(range(len(every)))
        wanted = query.get("prompt")
        # the step that asked each request tells which prompt it belongs to
        asking = prompts.owners_of(self.profile)
        if wanted:
            if wanted not in {one["id"] for one
                              in prompts.listing(self.profile)}:
                raise _Refusal(404, f"no such prompt: {wanted!r}")
            scope = [i for i in scope
                     if prompts.concerns(wanted, every[i], asking)]
        kind, field = query.get("kind"), query.get("field")
        carries, text = query.get("carries"), query.get("text")
        step = query.get("step")
        matching = [i for i in scope
                    if recorded.keep(every[i],
                                     kinds=[kind] if kind else (),
                                     fields=[field] if field else (),
                                     contains=[text] if text else (),
                                     steps=[step] if step else (),
                                     asking=asking)
                    and (not carries or carries in trace.carried(i))]
        rows = []
        for i in matching[offset:offset + limit]:
            request = every[i]
            row = {key: request.get(key) for key in (
                "kind", "asked", "parameter", "coordinate", "owner",
                "value", "at", "attempt", "ms", "prompt_tokens",
                "completion_tokens", "check", "page", "heading", "item")}
            rows.append({"index": i, **row, "step": asking.step(request)})
        return {
            "trace": query.get("trace"),
            # which model Try sends these requests to (`trying.role_of`)
            "asks": trying.role_of(trace),
            "total": len(every), "matching": len(matching),
            "kinds": sorted({every[i]["kind"] for i in scope}),
            "steps": recorded.steps_of(every, scope, asking),
            "fields": sorted({every[i]["parameter"] for i in scope
                              if every[i].get("parameter") is not None}),
            "field_names": self._field_names(),
            # how many requests one click on Try sends at most (a rule)
            "try_limit": trying.limit_of(self.profile),
            "carried": sorted({name for i in scope
                               for name in trace.carried(i)}),
            "requests": rows}

    def _request_of(self, body) -> tuple:
        """(the trace, the number of the request) a body names."""
        trace = self._trace(body)
        index = body.get("index")
        if type(index) is not int:
            raise _Refusal(400, "\"index\" is a whole number")
        if not 0 <= index < len(trace.requests):
            raise _Refusal(404, f"the trace has no request {index}")
        return trace, index

    def _request_preview(self, query, body) -> dict:
        trace, index = self._request_of(body)
        edits = self._edits(body)
        request = trace.requests[index]
        asking = prompts.owners_of(self.profile)
        return {
            "index": index, "kind": request["kind"],
            "asked": request.get("asked"), "step": asking.step(request),
            "notes": {key: request[key] for key in PREVIEW_NOTES
                      if key in request},
            "recorded": {
                "system": request["system"], "messages": request["messages"],
                "answer": request["answer"],
                "answer_json": request["answer_json"],
                "finish": request["finish"], "error": request["error"],
                "check": request["check"], "spelled": request["spelled"]},
            "chain": recorded.chain_of(trace.requests, index),
            "preview": (staged.preview(self.profile, request,
                                       trace.sent(index) or {}, edits,
                                       self.files.read, trace.head)
                        if staged.is_staged(request) else
                        prompts.preview(self.profile, request,
                                        trace.sent(index) or {}, edits,
                                        self.files.read, asking))}

    def _request_try(self, query, body) -> dict:
        trace = self._trace(body)
        indexes = body.get("indexes")
        if not isinstance(indexes, list) \
                or any(type(one) is not int for one in indexes):
            raise _Refusal(400, "\"indexes\" is a list of whole numbers")
        edits = self._edits(body)
        # a try the page can stop between two requests: it names it
        name = body.get("run")
        flag = (trying.begin(name)
                if isinstance(name, str) and name else None)
        try:
            return trying.run(self.profile, trace, indexes, edits,
                              self.files.read, read_bytes=self.files.read,
                              stopped=flag)
        except trying.Refused as exc:
            raise _Refusal(400, str(exc)) from None
        finally:
            if flag is not None:
                trying.end(name)

    def _request_try_stop(self, query, body) -> dict:
        """Ask the try the page named to end after the request it is
        sending."""
        name = body.get("run") if isinstance(body, dict) else None
        if not isinstance(name, str) or not name:
            raise _Refusal(400, "\"run\" names the try to stop")
        return {"stopped": trying.stop(name)}

    def _field_names(self) -> dict:
        """{field uri: its name} of the profile's spec, {} where it has
        none the page can read."""
        path = next(filter(None, self._paths.copy()), None)
        try:
            data = specs.parse(self.files.read(path)) if path else None
        except (OSError, ValueError):
            return {}
        return recorded.field_names(data)


# -- HTTP ----------------------------------------------------------------------

class _Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second server take a port that is in
    # use, so a taken port would not be noticed. Elsewhere it only lets a
    # server take back its port from connections still closing there, which
    # the server started again after a switch of the profile needs.
    allow_reuse_address = os.name != "nt"
    daemon_threads = True
    app: App


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    body_read = False

    def log_message(self, format, *args):
        LOG.debug(format, *args)

    def finish(self) -> None:
        if not self._request_read():
            self._read_off()
        super().finish()

    def _request_read(self) -> bool:
        """Whether nothing the client sent for its request is unread: its
        headers were parsed, and its body was read or it has none."""
        headers = getattr(self, "headers", None)
        if headers is None:
            return False
        if self.body_read:
            return True
        return not headers.get("Transfer-Encoding") and (
            headers.get("Content-Length") or "0").strip() == "0"

    def _read_off(self) -> None:
        """Ends the answer and reads what the client still sends, for at
        most LINGER seconds. A socket closed with unread input is reset, and
        a reset takes the answer with it where the client has not read it
        yet (Windows drops what it had received)."""
        end = time.monotonic() + LINGER
        try:
            self.connection.shutdown(socket.SHUT_WR)
            while (left := end - time.monotonic()) > 0:
                self.connection.settimeout(left)
                if not self.connection.recv(65536):
                    break
        except OSError:
            pass

    def _send(self, status: int, payload: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, status: int, obj: dict) -> None:
        self._send(status, json.dumps(obj, ensure_ascii=False)
                   .encode("utf-8"), "application/json; charset=utf-8")

    def _host_ok(self) -> bool:
        port = self.server.server_address[1]
        return self.headers.get("Host") in (f"127.0.0.1:{port}",
                                            f"localhost:{port}")

    def do_GET(self) -> None:
        if not self._host_ok():
            return self._json(403, {"error": "unknown Host"})
        parts = urlsplit(self.path)
        if parts.path.startswith("/api/"):
            status, obj = self.server.app.call(
                "GET", parts.path, dict(parse_qsl(parts.query,
                                                  keep_blank_values=True)),
                None)
            return self._json(status, obj)
        page = page_file(parts.path)
        if page is None:
            return self._json(404, {"error": f"not found: {parts.path}"})
        name, kind = page
        try:
            payload = self.server.app.files.read(WEB / name)
        except (OSError, PermissionError) as exc:
            return self._json(500, {"error": f"{type(exc).__name__}: "
                                             f"{exc}"})
        self._send(200, payload, kind)

    def do_POST(self) -> None:
        if not self._host_ok():
            return self._json(403, {"error": "unknown Host"})
        kind = (self.headers.get("Content-Type") or "").split(";")[0]
        if kind.strip().lower() != "application/json" \
                or self.headers.get(EDIT_HEADER) != "1":
            return self._json(403, {"error": f"a POST needs Content-Type: "
                                             f"application/json and the "
                                             f"header {EDIT_HEADER}: 1"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0:
            return self._json(400, {"error": "bad Content-Length"})
        if length > MAX_BODY:
            self.close_connection = True
            return self._json(413, {"error": "the body is over 64 MB"})
        raw = self.rfile.read(length)
        self.body_read = True
        try:
            body = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            body = None                 # the app answers 400
        parts = urlsplit(self.path)
        status, obj = self.server.app.call("POST", parts.path, {}, body)
        self._json(status, obj)
        if self.server.app.switched is not None:
            # the answer is out: the server ends, and the command starts it
            # again with the profile switched to (start.py)
            threading.Thread(target=self.server.shutdown,
                             daemon=True).start()


def serve(app: App, port: int) -> ThreadingHTTPServer:
    """The server bound to 127.0.0.1 (port 0: a free one), not yet
    running."""
    httpd = _Server(("127.0.0.1", port), _Handler)
    httpd.app = app
    return httpd


# -- one server of the command -------------------------------------------------

def _say_switch(notes: Files, note: Path, port: int, name: str) -> None:
    """Write the note of a switch to profile *name*, which start.py reads."""
    notes.write(note, start.note_bytes(name, port))


def stop_when_closed(stream, stop: Callable[[], None]) -> None:
    """Call *stop* once *stream* ends. The standard input of a server that
    `docpipe edit` started is a pipe the command holds, so it ends with the
    command, also one that was killed; where there is no stream, or one
    that is no pipe, nothing ends.

    On Windows the pipe is looked at every WATCH seconds and read only where
    it holds bytes: a read that waits on it would hold up every process the
    server starts (git, the generating commands), which is handed the same
    standard input, until the read returns."""
    try:
        fileno = stream.fileno()
    except (AttributeError, OSError, ValueError):
        return
    if os.name == "nt":
        import _winapi
        import msvcrt
        try:
            handle = msvcrt.get_osfhandle(fileno)
        except OSError:
            return
        while True:
            try:
                waiting = _winapi.PeekNamedPipe(handle, 0)[0]
            except BrokenPipeError:
                break
            except OSError:
                return              # no pipe: nothing to watch
            if waiting:
                os.read(fileno, waiting)
            else:
                time.sleep(WATCH)
    else:
        if not S_ISFIFO(os.fstat(fileno).st_mode):
            return
        try:
            while os.read(fileno, 1 << 16):
                pass
        except OSError:
            pass
    stop()


def serve_one(args) -> int:
    """One server of `docpipe edit` (start.py) on the profile the
    environment names, until Ctrl+C. With a switch file the server can
    switch the profile: it then ends with `start.RESTART` after a switch,
    and by itself once the command that started it is gone."""
    from ..profile import ENV_VAR, active_profile
    harvest = None
    if args.harvest:
        harvest = Path(args.harvest).expanduser()
        if not harvest.is_dir():
            raise SystemExit(f"docpipe edit: --harvest {args.harvest}: "
                             f"no such folder")
    profile = active_profile()
    if profile is None:
        raise SystemExit(f"docpipe edit needs a profile: pass --profile "
                         f"NAME (or set ${ENV_VAR})")
    app = App(profile, harvest)
    try:
        httpd = serve(app, args.port)
    except OSError:
        httpd = serve(app, 0)
    port = httpd.server_address[1]
    if args.switch_file:
        note = Path(args.switch_file)
        app.switch = functools.partial(_say_switch, Files(note.parent, []),
                                       note, port)
        threading.Thread(target=stop_when_closed,
                         args=(sys.stdin, httpd.shutdown),
                         daemon=True).start()
    url = f"http://127.0.0.1:{port}/"
    print(f"docpipe edit: profile {profile.name} at {url} "
          f"(Ctrl+C to stop)", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return start.RESTART if app.switched is not None else 0
