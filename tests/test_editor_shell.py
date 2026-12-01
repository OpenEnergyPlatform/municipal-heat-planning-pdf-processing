"""
test_editor_shell.py: the frame of `docpipe edit` after the review of
2026-11-27 (points 8, 11, 12, 14 and the shared parts of 15): what a save
says it means for a harvest, when a tab reads its data again, the files that
differ from the last commit and the way back, the test write that can be
ended, and the dialog of a new profile that says why it waits.

The promises, each in one sentence and each with a case that breaks it by
construction:

1. A save that wrote says what it means for a harvest that exists (the
   documents read from now on, how many harvested documents keep their
   reading, the stages whose next rebuild takes it) AND a rule of a stage
   names its stage AND a save that wrote nothing, was refused or is the
   Spec's own says nothing; the server adds it in one place for every save.
2. The page counts a save only where the server wrote AND a tab reads its
   data again only where it has no unsaved edit, else it shows the bar.
3. The files that differ from the last commit come with their diff AND going
   back puts the committed bytes, byte for byte, back only for a changed
   file of the profile that the last commit has AND only where the file is
   still as the list showed it.
4. A test write that is cancelled ends its process AND the writing behind
   it never starts; where none runs, a cancel does nothing and the next one
   runs as it did.
5. The dialog of a new profile names why it waits: the name against the
   pattern and the profiles that exist, a copy against the profiles, an
   address against http(s), the draft from the shapes against its address.
6. The database path of the test write is remembered per profile AND a
   storage that throws or is missing never breaks the page.

The page's modules are its own TypeScript, run by node with their types
stripped; those tests are skipped where node cannot do that.

Author: Felix Vossel
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from docpipe import rules as rule_files
from docpipe.editor import changes, graphpage, server
from docpipe.profile import load_profile

ROOT = Path(__file__).resolve().parent.parent
DRIVER = ROOT / "tests" / "editor_shell_driver.mjs"
NODE = shutil.which("node")
GIT = shutil.which("git")


def _strips_types() -> bool:
    if NODE is None:
        return False
    done = subprocess.run([NODE, "-p", "process.features.typescript"],
                          capture_output=True, text=True, timeout=30)
    return done.returncode == 0 and done.stdout.strip() in ("strip",
                                                            "transform")


needs_node = pytest.mark.skipif(not _strips_types(),
                                reason="no node that strips TypeScript types")
needs_git = pytest.mark.skipif(GIT is None, reason="no git")


def run_node(jobs: list) -> list:
    done = subprocess.run([NODE, str(DRIVER)], input=json.dumps(jobs),
                          capture_output=True, text=True, encoding="utf-8",
                          timeout=120)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# -- 1. what a save means for a harvest -------------------------------------

def read_by(rule):
    """A rule of a stage is read by its stage alone; a rule of another tab
    by the harvest and by the stages whose code reads it too."""
    return {"refine_max_attempts": (False, [4]),
            "vision_max_attempts": (False, [5]),
            "sentence_marks": (True, [3, 4])}.get(rule, (True, []))


def effect(path, answer, documents=165):
    return changes.effect_of(path, answer, lambda: documents, read_by)


def wrote(**more):
    return {"saved": True, "writes": "changed", "file": "x", **more}


def test_a_save_that_wrote_names_what_it_means_for_the_harvest():
    for path in ("/api/prompt/save", "/api/flow/save", "/api/graph/save",
                 "/api/chat/save", "/api/phrases/save", "/api/data/save",
                 "/api/sources/save"):
        assert effect(path, wrote()) == {
            "harvest": True, "documents": 165, "stages": []}, path
    # the lists of a fetch are written without a "saved" in the answer
    assert effect("/api/sources/apply", {"profile_files": []})["harvest"]
    # no harvest: the count is unknown, not zero
    assert effect("/api/flow/save", wrote(), documents=None)["documents"] \
        is None


def test_a_rule_of_a_stage_names_its_stage_and_a_mixed_save_names_both():
    rows = lambda *names: wrote(changed=[{"name": n} for n in names])  # noqa
    assert effect("/api/rules/save", rows("refine_max_attempts")) == {
        "harvest": False, "documents": None, "stages": [4]}
    assert effect("/api/rules/save", rows("vision_max_attempts",
                                          "refine_max_attempts")
                  )["stages"] == [4, 5]
    assert effect("/api/rules/save", rows("quote_min_chars")) == {
        "harvest": True, "documents": 165, "stages": []}
    mixed = effect("/api/rules/save", rows("quote_min_chars",
                                           "refine_max_attempts"))
    assert (mixed["harvest"], mixed["stages"]) == (True, [4])
    # a rule of another tab that stages read too names them beside the
    # harvest (owner request 2026-11-28)
    assert effect("/api/rules/save", rows("sentence_marks")) == {
        "harvest": True, "documents": 165, "stages": [3, 4]}
    assert effect("/api/rules/save", rows("sentence_marks",
                                          "vision_max_attempts")
                  )["stages"] == [3, 4, 5]
    # broken by construction: a variant that takes every rule for a harvest
    # rule gives no stage, so the promise above would fail for it
    flat = changes.effect_of("/api/rules/save", rows("refine_max_attempts"),
                             lambda: 165, lambda name: (True, []))
    assert flat["stages"] == [] and flat["harvest"] is True


def test_a_save_that_wrote_nothing_or_was_refused_says_nothing():
    for answer in (wrote(writes="unchanged"),
                   {"saved": False, "reason": "moved"},
                   {"saved": False, "reason": "invalid", "errors": []},
                   {"error": "no"}, None, ["saved"]):
        assert effect("/api/flow/save", answer) is None, answer
    # the Spec tab tells its own list of affected documents
    assert effect("/api/spec/save", wrote()) is None
    assert effect("/api/machine/save", wrote()) is None
    # an apply that was refused says nothing either
    assert effect("/api/sources/apply", {"error": "no fetch"}) is None
    # and the answer is not changed where there is nothing to say
    same = {"saved": False}
    assert changes.with_effect("/api/flow/save", same, lambda: 1,
                               read_by) is same


# the server adds it in one place, for the real rules of a real profile
@pytest.fixture
def served(tmp_path):
    home = tmp_path / "scenarios"
    home.mkdir()
    profile = dataclasses.replace(load_profile("scenarios"), home=home)
    harvest = tmp_path / "harvest"
    harvest.mkdir()
    for name in ("a", "b", "c"):
        (harvest / f"{name}.stamp.json").write_text("{}", encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    return server.App(profile, harvest, repo), profile


def rules_save(app, profile, **values):
    status, got = app.call("GET", "/api/rules", {"tab": "stages"}, None)
    assert status == 200, got
    return app.call("POST", "/api/rules/save",
                    {}, {"values": values, "base": got["base"]})


def test_the_server_adds_the_effect_to_a_real_save_in_one_place(served):
    app, profile = served
    values = rule_files.load(profile).values
    status, got = rules_save(
        app, profile, refine_max_attempts=values["refine_max_attempts"] + 1)
    assert (status, got["saved"]) == (200, True), got
    # stage 6 asks as often as stage 4 does (owner request 2026-11-28)
    assert got["effect"] == {"harvest": False, "documents": None,
                             "stages": [4, 6]}
    status, got = rules_save(
        app, profile, quote_min_chars=values["quote_min_chars"] + 1)
    assert got["saved"] and got["effect"] == {
        "harvest": True, "documents": 3, "stages": []}
    # the sentence marks of the flow are read by stages 3 and 4 too (owner
    # request 2026-11-28)
    status, got = rules_save(app, profile, sentence_marks=".!")
    assert got["saved"] and got["effect"] == {
        "harvest": True, "documents": 3, "stages": [3, 4]}
    # the harvest is named where its code reads the rule, not by the tab:
    # the context sentence is stage 6's alone, the picture size is read by
    # the search of the harvest too (owner request 2026-11-28)
    status, got = rules_save(
        app, profile, context_sentence=not values["context_sentence"])
    assert got["saved"] and got["effect"] == {
        "harvest": False, "documents": None, "stages": [6]}
    status, got = rules_save(
        app, profile,
        embed_picture_max_pixels=values["embed_picture_max_pixels"] + 1)
    assert got["saved"] and got["effect"] == {
        "harvest": True, "documents": 3, "stages": [6]}


def test_a_refused_real_save_carries_no_effect(served):
    app, profile = served
    status, got = rules_save(app, profile, no_such_rule=1)
    assert got["saved"] is False and "effect" not in got
    # a save of the values it already has writes nothing and says nothing
    values = rule_files.load(profile).values
    status, got = rules_save(app, profile,
                             quote_min_chars=values["quote_min_chars"])
    assert "effect" not in got


# -- 2. the page's own logic ----------------------------------------------------

@needs_node
def test_the_page_counts_a_save_only_where_the_server_wrote():
    saved = {"saved": True}
    cases = [
        (("POST", "/api/flow/save", saved), True),
        (("POST", "/api/changes/revert", saved), True),
        (("POST", "/api/sources/apply", {"profile_files": []}), True),
        (("POST", "/api/flow/save", {"saved": False}), False),
        (("POST", "/api/flow/save", {"error": "x"}), False),
        (("POST", "/api/sources/apply", {"error": "x"}), False),
        (("POST", "/api/flow/check", saved), False),
        (("GET", "/api/flow/save", saved), False),
        (("POST", "/api/flow/save", None), False),
    ]
    jobs = [{"op": "isSave", "method": m, "url": u, "answer": a}
            for (m, u, a), _ in cases]
    assert run_node(jobs) == [want for _, want in cases]
    # broken by construction: counting any answer that has a "saved" key
    # counts a refused save, and counting a GET counts a read
    spoiled = run_node([{**jobs[3], "broken": "any_saved"},
                        {**jobs[7], "broken": "get"}])
    assert spoiled == [True, True]


@needs_node
def test_the_page_reads_the_effect_it_is_sent_and_nothing_malformed():
    good = {"effect": {"harvest": True, "documents": 7, "stages": [4, "x"]}}
    bad = [{"effect": {"harvest": "yes", "stages": []}},
           {"effect": {"harvest": True}}, {}, None, {"effect": 3}]
    got = run_node([{"op": "effectOf", "answer": a} for a in [good] + bad])
    assert got[0] == {"harvest": True, "documents": 7, "stages": [4]}
    assert got[1:] == [None] * len(bad)


@needs_node
def test_a_tab_reads_again_without_edits_and_shows_the_bar_with_them():
    cases = [(5, 5, False, "none"), (5, 5, True, "none"),
             (6, 5, False, "reload"), (6, 5, True, "bar")]
    jobs = [{"op": "syncOf", "revision": r, "seen": s, "edits": e}
            for r, s, e, _ in cases]
    assert run_node(jobs) == [want for *_, want in cases]
    # broken by construction: a tab that ignores its edits reloads over them,
    # one that never looks keeps its old data
    assert run_node([{**jobs[3], "broken": "ignore_edits"},
                     {**jobs[2], "broken": "never"}]) == ["reload", "none"]


# -- 3. the files that differ from the last commit ---------------------------

class Stand:
    """The part of a profile the editor uses."""

    name = "scenarios"

    def __init__(self, folder: Path):
        self.package_dir = folder
        self.processed_dir = folder / "processed"

    def lineage(self) -> list:
        return [self]

    def component(self, module: str, attr: str):
        return None


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True)


@pytest.fixture
def committed(tmp_path):
    """A repository with a profile folder whose files are committed, then
    one changed, one deleted and one new; plus a file outside the profile
    that changed too."""
    repo = tmp_path / "repo"
    folder = repo / "profiles" / "p"
    folder.mkdir(parents=True)
    git(repo, "init", "-q")
    git(repo, "config", "core.autocrlf", "false")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "user.email", "t@example.org")
    (folder / "flow.json").write_bytes(b'{"a": 1}\r\n{"b": 2}\n')
    (folder / "gone.json").write_bytes(b"{}\n")
    (repo / "outside.txt").write_bytes(b"one\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "first")
    (folder / "flow.json").write_bytes(b'{"a": 9}\r\n{"b": 2}\n')
    (folder / "gone.json").unlink()
    (folder / "fresh.json").write_bytes(b"{}\n")
    (repo / "outside.txt").write_bytes(b"two\n")
    app = server.App(Stand(folder), None, repo)
    return app, folder, repo


def listed(app) -> dict:
    status, got = app.call("GET", "/api/changes", {}, None)
    assert status == 200, got
    return {one["name"]: one for one in got["files"]}


@needs_git
def test_the_changed_files_come_with_their_diff(committed):
    app, folder, repo = committed
    files = listed(app)
    assert set(files) == {"profiles/p/flow.json", "profiles/p/gone.json",
                          "profiles/p/fresh.json"}      # not outside.txt
    flow = files["profiles/p/flow.json"]
    assert flow["kind"] == "changed" and flow["can_revert"]
    assert '-{"a": 1}' in flow["diff"] and '+{"a": 9}' in flow["diff"]
    assert flow["base"] == sha((folder / "flow.json").read_bytes())
    assert files["profiles/p/gone.json"]["kind"] == "deleted"
    assert files["profiles/p/gone.json"]["base"] is None
    fresh = files["profiles/p/fresh.json"]
    # a file the last commit does not have: no diff, no way back
    assert (fresh["kind"], fresh["diff"], fresh["can_revert"]) == (
        "new", "", False)


def revert(app, name, base):
    return app.call("POST", "/api/changes/revert", {},
                    {"file": name, "base": base})


@needs_git
def test_going_back_puts_the_committed_bytes_back_byte_for_byte(committed):
    app, folder, repo = committed
    files = listed(app)
    one = files["profiles/p/flow.json"]
    status, got = revert(app, one["name"], one["base"])
    assert (status, got["saved"]) == (200, True), got
    assert (folder / "flow.json").read_bytes() == b'{"a": 1}\r\n{"b": 2}\n'
    # a deleted file comes back
    gone = files["profiles/p/gone.json"]
    assert revert(app, gone["name"], gone["base"])[1]["saved"]
    assert (folder / "gone.json").read_bytes() == b"{}\n"
    assert "profiles/p/flow.json" not in listed(app)


@needs_git
def test_going_back_refuses_a_file_that_moved_or_that_it_may_not_touch(
        committed):
    app, folder, repo = committed
    files = listed(app)
    one = files["profiles/p/flow.json"]
    # the file changed again after the list was loaded: nothing is written
    (folder / "flow.json").write_bytes(b"edited meanwhile\n")
    status, got = revert(app, one["name"], one["base"])
    assert got["saved"] is False and got["reason"] == "moved"
    assert (folder / "flow.json").read_bytes() == b"edited meanwhile\n"
    # a file the last commit does not have
    fresh = files["profiles/p/fresh.json"]
    status, got = revert(app, fresh["name"], fresh["base"])
    assert status == 400 and "error" in got
    assert (folder / "fresh.json").exists()
    # a file outside the profile, one that is not changed, and a path that
    # leads out: none is a changed file of the profile
    for name in ("outside.txt", "profiles/p/nothing.json",
                 "profiles/p/../../outside.txt", None, 3):
        status, got = revert(app, name, sha(b"two\n"))
        assert status == 404, (name, got)
    assert (repo / "outside.txt").read_bytes() == b"two\n"


@needs_git
def test_a_revert_that_the_guard_would_refuse_writes_nothing(committed):
    # broken by construction: a write guard whose root is another folder
    app, folder, repo = committed
    files = listed(app)
    one = files["profiles/p/flow.json"]
    app.files = server.Files(repo / "elsewhere", [repo])
    status, got = revert(app, one["name"], one["base"])
    assert status == 403
    assert (folder / "flow.json").read_bytes() == b'{"a": 9}\r\n{"b": 2}\n'


def test_the_status_of_git_is_read_with_renames_and_odd_names():
    raw = "R  new name.json\0old.json\0 M a b.json\0?? c.json\0"
    assert changes.parse_status(raw) == [
        ("R ", "new name.json"), (" M", "a b.json"), ("??", "c.json")]
    assert changes.parse_status("") == [] == changes.parse_status(None)
    # broken by construction: reading a rename as two entries would list the
    # old name as a file that changed
    assert ("  ", "old.json") not in changes.parse_status(raw)
    assert [name for _s, name in changes.parse_status(raw)].count(
        "old.json") == 0


# -- 4. the test write that can be ended -----------------------------------

class Named:
    name = "p"


@pytest.fixture
def sleeper(monkeypatch):
    """The test write's process replaced by one that waits; counts how many
    were started."""
    started = []

    def command(profile, harvest, db, out):
        started.append(out)
        return [sys.executable, "-c", "import time; time.sleep(60)"]

    monkeypatch.setattr(graphpage, "_command", command)
    return started


def run_in_thread(out: Path, errors: list):
    def work():
        try:
            graphpage._run(Named(), out, out, out, None)
        except BaseException as exc:    # noqa: BLE001 - the test reads it
            errors.append(exc)
    thread = threading.Thread(target=work)
    thread.start()
    return thread


def wait_for(condition, seconds=20.0):
    until = time.time() + seconds
    while time.time() < until:
        if condition():
            return True
        time.sleep(0.05)
    return False


def test_a_cancel_ends_the_process_and_the_next_writing_never_starts(
        sleeper, tmp_path):
    errors: list = []
    with graphpage._session():
        thread = run_in_thread(tmp_path, errors)
        assert wait_for(lambda: graphpage._PROBING.copy()["process"] is not None)
        # control: nothing but a cancel ends it
        time.sleep(0.5)
        assert thread.is_alive() and errors == []
        assert graphpage.cancel() is True
        thread.join(20)
        assert not thread.is_alive()
        assert [type(e) for e in errors] == [graphpage.Cancelled]
        # the writing behind it: refused before a process starts
        with pytest.raises(graphpage.Cancelled):
            graphpage._run(Named(), tmp_path, tmp_path, tmp_path, None)
    assert len(sleeper) == 1


def test_a_cancel_where_nothing_runs_does_nothing(sleeper, tmp_path,
                                                  monkeypatch):
    assert graphpage.cancel() is False
    # the next writing runs as it did, a cancel before it left nothing behind
    monkeypatch.setattr(graphpage, "_command", lambda *a: [
        sys.executable, "-c", "import sys; sys.exit(0)"])
    out = tmp_path / "out"
    out.mkdir()
    (out / "probe.json").write_text('{"ok": 1}', encoding="utf-8")
    with graphpage._session():
        assert graphpage._run(Named(), out, out, out, None) == {"ok": 1}
    assert graphpage._PROBING.copy() == {"active": False, "cancel": False,
                                  "process": None}


def test_the_route_answers_a_cancelled_write_without_an_error(
        tmp_path, monkeypatch):
    folder = tmp_path / "p"
    folder.mkdir()
    harvest = tmp_path / "harvest"
    harvest.mkdir()
    db = tmp_path / "corpus.db"
    db.write_bytes(b"")
    app = server.App(Stand(folder), harvest, tmp_path)

    def cancelled(*args, **kwargs):
        raise graphpage.Cancelled("cancelled")

    monkeypatch.setattr(graphpage, "probe", cancelled)
    status, got = app.call("POST", "/api/graph/probe", {},
                           {"data": {}, "db": str(db)})
    assert (status, got) == (200, {"cancelled": True})
    # broken by construction: any other failure of the write is an error
    monkeypatch.setattr(graphpage, "probe", lambda *a, **k: (_ for _ in ()
                        ).throw(RuntimeError("the probe did not write")))
    status, got = app.call("POST", "/api/graph/probe", {},
                           {"data": {}, "db": str(db)})
    assert status == 502 and "error" in got
    assert app.call("POST", "/api/graph/probe/cancel", {}, {}) == (
        200, {"cancelled": False})


# -- 5. the dialog of a new profile -----------------------------------------

def form(**more):
    base = {"name": "mine", "names": ["scenarios", "kwp"], "start": "empty",
            "from": "kwp", "draft": "bundled",
            "addresses": {"ontology": "", "shapes": "", "graph": ""}}
    return {**base, **more}


@needs_node
def test_the_dialog_names_why_it_waits():
    shapes = {"ontology": "", "shapes": "", "graph": ""}
    cases = [
        (form(), None),
        (form(name="  "), "name_empty"),
        (form(name="Mine"), "name_pattern"),
        (form(name="1abc"), "name_pattern"),
        (form(name="my-profile"), "name_pattern"),
        (form(name="kwp"), "name_taken"),
        (form(start="copy", **{"from": None}), "copy_unknown"),
        (form(start="copy", **{"from": "nobody"}), "copy_unknown"),
        (form(start="copy", **{"from": "kwp"}), None),
        (form(addresses={**shapes, "graph": "ftp://x"}), "address_form"),
        (form(addresses={**shapes, "graph": "https://x/y.ttl"}), None),
        (form(draft="shapes"), "shapes_address"),
        (form(draft="shapes", addresses={**shapes, "shapes": " "}),
         "shapes_address"),
        (form(draft="shapes",
              addresses={**shapes, "shapes": "https://x/s.ttl"}), None),
        # a copy takes no draft, so no address is asked for it
        (form(start="copy", draft="shapes"), None),
    ]
    got = run_node([{"op": "reasonOf", "form": f} for f, _ in cases])
    assert got == [want for _, want in cases]
    # broken by construction: the old button waited only for an empty name
    old = run_node([{"op": "reasonOf", "form": cases[11][0],
                     "broken": "only_empty"}])
    assert old == [None] != [cases[11][1]]


# -- 6. what the page remembers per profile ---------------------------------

@needs_node
def test_the_database_path_is_remembered_per_profile_and_never_breaks():
    mine, other = run_node([
        {"op": "kept", "profile": "kwp", "write": "/db/k.db", "other": "x",
         "stored": {"docpipe-edit-graph-db:x": "/db/x.db"}},
        {"op": "kept", "profile": "kwp", "other": "scenarios",
         "stored": {"docpipe-edit-graph-db:scenarios": "/db/s.db"}}])
    assert mine["read"] == "/db/k.db" and mine["other"] == "/db/x.db"
    assert mine["stored"]["docpipe-edit-graph-db:kwp"] == "/db/k.db"
    # another profile's path is not this profile's
    assert other["read"] == "" and other["other"] == "/db/s.db"
    # a storage that throws and no storage at all: empty, no exception
    for storage in ("throws", "none"):
        got = run_node([{"op": "kept", "profile": "kwp", "write": "/x",
                         "storage": storage}])[0]
        assert got["threw"] is False and got["read"] == ""
