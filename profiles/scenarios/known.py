"""
known.py: What the OEKG already holds, so that the graph calls a node the
OEKG has by the OEKG's own IRI (owner decision 2026-11-24, on the OEKG's
review of 2026-11-23, point 4: "Aber immer alle Autoren Vergleiche etc.
genau durchführen, sodass wir uns sicher sein können, dass es dann wirklich
gleich ist").

The platform lists every bundle publicly, a GET (graph rule
`oekg_bundles_address`), each with its acronym, organisations, funders,
study reports and their authors, every node with its IRI and label. The list
is read once and kept in the upstream cache (`oekg/bundles.json`) for as many
hours as the rule `oekg_kept_hours` says. Where the platform cannot be
reached the copy kept last is read; without one nothing is matched, and the
log says so.

What counts as the same node:

  an organisation, a funder   exactly this name, runs of space aside, and no
                              other node of the OEKG of that kind under it
  a person                    the same family name and the same identity in
                              the catalogue (an ORCID or an OpenAlex author
                              id): a person of the OEKG has one where the
                              catalogue's record of a publication of theirs
                              with a DOI names them, an author of the
                              harvest where the record of their own
                              publication does (`completion.py`). A name
                              alone never is.

Bundles the harvest loaded before (their acronym ends in the rule
`oekg_own_mark`) are this graph's own earlier writing and are not compared
with. An acronym is taken over there where a bundle that is not about the
same publication has it (`acronym_taken`).

Author: Felix Vossel
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

from docpipe import graphfile, shared, upstream

log = logging.getLogger(__name__)

FOLDER = "oekg"
FILE = "bundles.json"
# A generic client name: the platform asks nothing more of a client.
CLIENT = "docpipe"
KINDS = ("organisation", "funder", "person")

# The table of the snapshot read last in this process, kept under the file
# and the time it was read from: (path, mtime). Built once per key, whole
# before any thread sees it.
_READ = shared.PerKey("the OEKG table", kept=1)
# The table `use` handed over: {"table": {...}} once one was given.
_GIVEN = shared.Shared({}, "the OEKG table given")


def setting(name: str):
    """A graph rule of this profile, as the graph file has it now."""
    return graphfile.get(name, "scenarios")


def cache_path() -> Path:
    """Where the list read last is kept."""
    return Path(upstream.CACHE) / FOLDER / FILE


def spaced(name) -> str:
    """A name as two writings of it compare equal here: NFC, runs of space
    one space, none at the ends. Case, accents and punctuation stay."""
    text = unicodedata.normalize("NFC", str(name or ""))
    return re.sub(r"\s+", " ", text).strip()


def own(bundle: dict) -> bool:
    """Whether *bundle* is one the harvest loaded before (rule
    `oekg_own_mark`)."""
    mark = setting("oekg_own_mark") or ""
    return bool(mark) and str(bundle.get("acronym") or "").endswith(mark)


# -- reading the platform -------------------------------------------------------

def _get(url: str) -> dict:
    request = urllib.request.Request(url, headers={
        "User-Agent": CLIENT, "Accept": "application/json"})
    with urllib.request.urlopen(request,
                                timeout=setting("oekg_timeout_s")) as answer:
        return json.loads(answer.read().decode("utf-8"))


def fetch(address: str, lookup=None) -> dict:
    """Every bundle the platform lists at *address*, each as its own page
    gives it, and the catalogue's record of every study report with a DOI
    of a bundle that is not the harvest's own (*lookup*: DOI -> record or
    None, `completion.by_doi` where none is given)."""
    listed: list = []
    url: Optional[str] = address
    while url:
        page = _get(url)
        listed.extend(page.get("results") or ())
        url = page.get("next")
    bundles = []
    for item in listed:
        uid = (item.get("_meta") or {}).get("uid")
        if uid:
            bundles.append(_get(urllib.parse.urljoin(address, f"{uid}/")))
    if lookup is None:
        from profiles.scenarios.completion import by_doi as lookup
    records: dict = {}
    for bundle in bundles:
        if own(bundle):
            continue
        for report in bundle.get("study_reports") or ():
            doi = bare_doi(report.get("doi"))
            if not doi or doi in records:
                continue
            try:
                record = lookup(doi)
            except (OSError, ValueError) as exc:
                log.warning("oekg: no record of %s in the catalogue (%s)",
                            doi, str(exc)[:120])
                record = None
            records[doi] = people_of(record) if record else []
    return {"address": address,
            "fetched": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "bundles": bundles, "records": records}


def bare_doi(text) -> Optional[str]:
    """A DOI alone, lower case, without the resolver before it."""
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)\s*", "",
                 str(text or "").strip(), flags=re.I)
    return doi.casefold() or None


def people_of(record: dict) -> list:
    """[{name, id, orcid}] of the authors a catalogue record names."""
    out = []
    for entry in record.get("authorships") or ():
        author = entry.get("author") or {}
        out.append({"name": author.get("display_name") or "",
                    "id": author.get("id"), "orcid": author.get("orcid")})
    return out


def snapshot() -> Optional[dict]:
    """The list as the platform gives it now, or as it was kept last where
    the copy is younger than the rule `oekg_kept_hours` or the platform
    cannot be reached; None where there is neither."""
    path = cache_path()
    kept = None
    if path.is_file():
        try:
            kept = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            kept = None
    hours = float(setting("oekg_kept_hours") or 0)
    if kept is not None and time.time() - path.stat().st_mtime \
            < hours * 3600:
        return kept
    address = setting("oekg_bundles_address")
    if not address:
        return kept
    try:
        found = fetch(address)
    except (OSError, ValueError) as exc:
        if kept is not None:
            log.warning("oekg: the platform cannot be read (%s); the list "
                        "kept on %s is used", str(exc)[:160],
                        kept.get("fetched"))
        else:
            log.warning("oekg: the platform cannot be read (%s) and no list "
                        "is kept: no node is named by the OEKG's IRI",
                        str(exc)[:160])
        return kept
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, ensure_ascii=False, indent=1),
                    encoding="utf-8", newline="\n")
    log.info("oekg: %d bundle(s) read from %s", len(found["bundles"]),
             address)
    return found


# -- what is the same -------------------------------------------------------------

def _plain(text) -> str:
    text = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def family(name) -> str:
    """The family name of a person, as two lists of names compare it: the
    last word of letters, without accents and case."""
    words = re.findall(r"[^\W\d_]+", _plain(name))
    return words[-1] if words else ""


def initial(name) -> str:
    """The first letter of a person's first name, compared the same way."""
    words = re.findall(r"[^\W\d_]+", _plain(name))
    return words[0][0] if len(words) > 1 else ""


def same_name(one, other) -> bool:
    """Whether two writings name one person of one publication's list of
    authors: the same family name and the same first letter."""
    return bool(family(one)) and family(one) == family(other) \
        and initial(one) == initial(other)


def table(found: Optional[dict]) -> dict:
    """What a snapshot holds, as the graph asks it: {kind: {name: {IRI}}}
    of organisations and funders, {"person": {IRI: {"label", "ids"}}},
    {"acronyms": {acronym folded: {publication}}}; the harvest's own bundles
    left out."""
    out: dict = {"organisation": {}, "funder": {}, "person": {},
                 "acronyms": {}}
    if not found:
        return out
    records = found.get("records") or {}
    for bundle in found.get("bundles") or ():
        if own(bundle):
            continue
        for kind, key in (("organisation", "organisations"),
                          ("funder", "funders")):
            for node in bundle.get(key) or ():
                if node.get("iri") and node.get("label"):
                    out[kind].setdefault(spaced(node["label"]),
                                         set()).add(node["iri"])
        publications = set()
        for report in bundle.get("study_reports") or ():
            doi = bare_doi(report.get("doi"))
            if doi:
                publications.add(doi)
            if report.get("label"):
                publications.add(spaced(report["label"]).casefold())
            people = records.get(doi) or [] if doi else []
            for author in report.get("authors") or ():
                if not (author.get("iri") and author.get("label")):
                    continue
                person = out["person"].setdefault(
                    author["iri"], {"label": author["label"], "ids": set()})
                for one in people:
                    if same_name(author["label"], one["name"]):
                        person["ids"] |= {one[key] for key in ("id", "orcid")
                                          if one.get(key)}
        acronym = str(bundle.get("acronym") or "").strip()
        if acronym:
            out["acronyms"].setdefault(acronym.casefold(),
                                       set()).update(publications)
    return out


def current() -> dict:
    """The table of the snapshot (`snapshot`), read once per file."""
    found = snapshot()
    path = cache_path()
    key = (str(path), path.stat().st_mtime if path.is_file() else None)
    return _READ.get(key, lambda: table(found))


def use(found: Optional[dict]) -> None:
    """Read *found* as the snapshot from now on in this process, as a test
    and a probe do, or forget it (None)."""
    built = table(found) if found is not None else None
    _READ.clear()
    with _GIVEN.changing() as given:
        given.clear()
        if found is not None:
            given["table"] = built


def given_table() -> Optional[dict]:
    """The table handed over by `use`, None where none was."""
    return _GIVEN.copy().get("table")


def ids_of(rows: list) -> set:
    """The identities of a person the catalogue gives on *rows*."""
    out: set = set()
    for row in rows or ():
        person = (row.get("catalogue") or {}).get("person") \
            if isinstance(row.get("catalogue"), dict) else None
        if isinstance(person, dict):
            out |= {person[key] for key in ("id", "orcid")
                    if person.get(key)}
    return out


def same_node(kind: str, name, rows: list, held: Optional[dict] = None
              ) -> tuple:
    """(IRI, why) of the node the OEKG holds that is surely the node *name*
    of *kind* with its readings *rows*, (None, why) where there is none or
    more than one. *held* is the table to look in, the current one where
    none is given."""
    held = held if held is not None else (given_table() or current())
    if kind in ("organisation", "funder"):
        found = sorted(held.get(kind, {}).get(spaced(name)) or ())
        if len(found) == 1:
            return found[0], "the same name"
        return None, ("several nodes of that name" if found
                      else "no node of that name")
    if kind == "person":
        ids = ids_of(rows)
        if not ids:
            return None, "no identity in the catalogue"
        found = sorted(iri for iri, person in held.get("person", {}).items()
                       if person["ids"] & ids
                       and family(person["label"]) == family(name))
        if len(found) == 1:
            return found[0], "the same identity in the catalogue"
        return None, ("several people of that identity" if found
                      else "no person of that identity")
    raise ValueError(f"no kind {kind!r}: one of {', '.join(KINDS)}")


def acronym_taken(acronym, publications: set,
                  held: Optional[dict] = None) -> bool:
    """Whether a bundle of the OEKG that is about none of *publications*
    (DOIs, lower case, and titles, folded) has *acronym*."""
    held = held if held is not None else (given_table() or current())
    there = held.get("acronyms", {}).get(str(acronym or "").casefold())
    return there is not None and not (there & set(publications))
