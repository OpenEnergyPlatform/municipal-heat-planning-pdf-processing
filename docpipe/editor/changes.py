"""
changes.py: What a save means for a harvest that exists, and the files of the
profile that differ from the last commit.

Owner request 2026-11-27, points 8 and 12 of the review of that day ("Bau
alles wie vorgeschlagen"). Two small pieces of plain logic, neither of which
checks a value of the pipeline:

* `effect_of` says, for the answer of a save, what the save does to a harvest
  that already exists: a rule, prompt, flow, graph or chat is read by the
  documents that are read from now on, the harvested ones keep their reading
  (a stamp rests on the spec alone); a rule takes effect in a stage that
  reads it when that stage is rebuilt, a rule of another tab too (owner
  request 2026-11-28). The Spec tab tells its own affected list and is
  left out. The page turns the answer into a sentence.
* `listing`, `diff_of` and `revert` read git through the callables the server
  hands in (its own helper, so nothing here starts a process of its own) and
  put the committed bytes of one file back through the editor's guarded
  write, only where the file is still as the page showed it.

Author: Felix Vossel
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Callable, Optional

# the saves that change what a document read from now on is read with
HARVEST_SAVES = frozenset({
    "/api/prompt/save", "/api/phrases/save", "/api/flow/save",
    "/api/flow/pass/save", "/api/chat/save", "/api/graph/save",
    "/api/rules/save", "/api/sources/save", "/api/data/save"})
# answered without a "saved" key: the lists of a fetch written into the profile
APPLIES = frozenset({"/api/sources/apply"})
RULES_SAVE = "/api/rules/save"
DIFF_LIMIT = 200_000          # characters of one diff the page is sent, at most


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# -- 8. what a save means for a harvest --------------------------------------

def _written(path: str, answer) -> bool:
    """Whether the answer says the save wrote something."""
    if not isinstance(answer, dict) or "error" in answer:
        return False
    if path in APPLIES:
        return True
    return answer.get("saved") is True and answer.get("writes") != "unchanged"


def effect_of(path: str, answer, documents: Callable[[], Optional[int]],
              read_by: Callable[[str], tuple]) -> Optional[dict]:
    """What the save at *path* that was answered with *answer* does to a
    harvest that exists, or None where it says nothing: {"harvest": whether
    documents read from now on are read with it, "documents": how many
    harvested documents keep their reading (None where there is no harvest),
    "stages": the stages whose next rebuild takes it}. *read_by(rule)* is
    (whether the documents read from now on read the rule, the stages that
    read it): a rule of a stage is read by its stage, a rule of another
    tab by the harvest, and each by whatever else its code reads it in
    (`Rule.stages`, `Rule.harvest`)."""
    if path not in HARVEST_SAVES and path not in APPLIES:
        return None
    if not _written(path, answer):
        return None
    stages: list = []
    harvest = True
    if path == RULES_SAVE:
        rows = answer.get("changed") or []
        names = [row.get("name") for row in rows if isinstance(row, dict)]
        if not names:                   # no rule differs: nothing to say
            return None
        read = [read_by(name) for name in names]
        stages = sorted({stage for _harvest, of in read for stage in of})
        harvest = any(harvest for harvest, _of in read)
    return {"harvest": harvest,
            "documents": documents() if harvest else None,
            "stages": stages}


def with_effect(path: str, answer, documents: Callable[[], Optional[int]],
                read_by: Callable[[str], tuple]):
    """*answer* with its "effect" where the save has one."""
    found = effect_of(path, answer, documents, read_by)
    return answer if found is None else {**answer, "effect": found}


# -- 12. the files that differ from the last commit ---------------------------

def parse_status(raw: Optional[str]) -> list:
    """[(status, name)] of `git status --porcelain -z`: the two letters of
    the status and the path as the working tree has it (the new one of a
    rename)."""
    parts = (raw or "").split("\0")
    out, i = [], 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        status, name = entry[:2], entry[3:]
        if "R" in status or "C" in status:
            i += 1                      # the old name follows
        out.append((status, name))
    return out


def _top(name: str) -> str:
    return f":(top,literal){name}"


def kind_of(status: str) -> str:
    """The kind of change as one word: new, deleted or changed."""
    if status == "??" or status.strip() == "A":
        return "new"
    if "D" in status:
        return "deleted"
    return "changed"


def in_head(git: Callable, name: str) -> bool:
    """Whether the last commit has the file (git answers a listing of it)."""
    return bool((git("ls-tree", "HEAD", "--", _top(name)) or "").strip())


def diff_of(git: Callable, name: str, status: str) -> tuple:
    """(the diff against the last commit, whether it was cut short); empty
    for a file the last commit does not have."""
    if status == "??" or not in_head(git, name):
        return "", False
    text = git("diff", "HEAD", "--", _top(name)) or ""
    return text[:DIFF_LIMIT], len(text) > DIFF_LIMIT


def listing(git: Callable, folder: str, read: Callable[[Path], Optional[bytes]],
            top: Optional[str]) -> list:
    """The files of the profile's folder that differ from the last commit,
    each with its diff and the digest of the bytes it has now (the base a
    revert is checked against; None for a deleted file)."""
    raw = git("status", "--porcelain", "-z", "--untracked-files=all", "--",
              folder)
    out = []
    for status, name in parse_status(raw):
        diff, cut = diff_of(git, name, status)
        data = read(Path(top) / name) if top else None
        out.append({"name": name, "status": status.strip() or status,
                    "kind": kind_of(status), "diff": diff, "cut": cut,
                    "base": None if data is None else sha256(data),
                    "can_revert": in_head(git, name)})
    return out


def revert(git: Callable, git_bytes: Callable, write: Callable,
           read: Callable[[Path], Optional[bytes]], top: str, folder: str,
           name: str, base) -> tuple:
    """Put the committed bytes of *name* back. (status, answer): 404 for a
    file that is not among the changed ones, 400 for one the last commit does
    not have, saved False ("moved") where the file is no longer as the page
    showed it (*base*), else saved True. The bytes go through *write*, the
    editor's guarded write; nothing in git changes."""
    names = {one for _status, one in parse_status(git(
        "status", "--porcelain", "-z", "--untracked-files=all", "--", folder))}
    if not isinstance(name, str) or name not in names:
        return 404, {"error": f"{name!r} is not a file of this profile that "
                              f"differs from the last commit"}
    if not in_head(git, name):
        return 400, {"error": f"the last commit has no version of {name}"}
    target = Path(top) / name
    now = read(target)
    if base != (None if now is None else sha256(now)):
        return 200, {"saved": False, "reason": "moved",
                     "message": "the file changed on disk since the list "
                                "was loaded; load the list again"}
    data = git_bytes("show", f"HEAD:{name}")
    if data is None:
        return 400, {"error": f"the committed version of {name} cannot be "
                              f"read"}
    write(target, data)
    return 200, {"saved": True, "file": name, "writes": "reverted"}
