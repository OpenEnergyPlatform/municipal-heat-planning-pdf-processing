"""
test_editor_spec_stats.py: the statistics of a run and the dictionary of the
Spec tab of `docpipe edit` (docpipe/editor/statsview.py, and the page's
spec/stats.ts, model.ts and folds.ts), owner request 2026-11-27, points 6, 9
and 13.

The promise, in one sentence: the page is given the newest statistics file of
the harvest folder, named, with exactly the states, the wordings read off a
list and the answers outside a list it holds, and nothing, with the reason,
where there is no file or it cannot be read; at a field the page shows only
that field's states, in the order of the states; a wording read off the list
is shown with its count AND the entry it was mapped to, marked where it
already is a word of that entry; taking it in adds exactly that spelling to
exactly that entry AND nothing else; a word an entry does not take says why
AND, where another entry of the list holds it, that entry is named AND moving
it here takes it from that entry and puts it here; the side columns' folds
come back as they were left AND a storage that fails leaves both open; every
built-in value type has its plain name. Each AND is a test with a case that
breaks it by construction.

The page's modules are its own TypeScript, run by node with its types
stripped; those tests are skipped where node cannot do that.

Author: Felix Vossel
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from docpipe.editor import server, statsview
from docpipe.extraction import spec as spec_module
from docpipe.profile import load_profile

ROOT = Path(__file__).resolve().parent.parent
DRIVER = ROOT / "tests" / "editor_spec_stats_driver.mjs"
NAMES = ROOT / "docpipe" / "editor" / "ui" / "src" / "spec" / "names.ts"
NODE = shutil.which("node")
OEO = "https://openenergyplatform.org/ontology/oeo/"
FOLDS_KEY = "docpipe-edit-spec-folds"


def _strips_types() -> bool:
    if NODE is None:
        return False
    done = subprocess.run([NODE, "-p", "process.features.typescript"],
                          capture_output=True, text=True, timeout=30)
    return done.returncode == 0 and done.stdout.strip() in ("strip",
                                                            "transform")


needs_node = pytest.mark.skipif(not _strips_types(),
                                reason="no node that strips TypeScript types")


def run_node(jobs: list) -> list:
    done = subprocess.run([NODE, str(DRIVER)], input=json.dumps(jobs),
                          capture_output=True, text=True, encoding="utf-8",
                          timeout=120)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def stats_object() -> dict:
    """A statistics object in the shape extraction/stats.py writes."""
    return {
        "documents": 3, "tuples": 40,
        "coordinates_by_parameter_axis_state": {
            "scenario_region": {
                "scenario": {"unbacked": 19, "read": 36},
                "parameter": {"derived": 55}},
            "scenario_year": {
                "scenario": {"read": 183, "out_of_slice": 9, "unstated": 2},
                "year_kind": {"read": 192, "exhausted": 1}}},
        "read_with_wording_off_the_list": {
            "year_kind": [
                {"value": OEO + "OEO_A", "wording": "by 2050",
                 "coordinates": 10},
                {"value": OEO + "OEO_B", "wording": "base", "coordinates": 4},
                {"value": OEO + "OEO_X", "wording": "ghost", "coordinates": 2},
                {"value": OEO + "OEO_A", "wording": "2050", "coordinates": 1}]},
        "answers_outside_the_list": {
            "region": [{"given": "out:other", "wording": "Mars",
                        "answers": 3}]},
        "requests_by_stage": {"coord": {"requests": 5}},
    }


def put(folder: Path, name: str, data, age: float) -> Path:
    path = folder / "stats" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data),
                    encoding="utf-8")
    stamp = 2_000_000_000 - age
    os.utime(path, (stamp, stamp))
    return path


def files(folder: Path) -> server.Files:
    return server.Files(folder, [folder])


# -- 1. the newest file, named, with exactly its three parts ----------------

def test_the_newest_file_of_the_harvest_is_read_and_named(tmp_path):
    older = stats_object()
    older["documents"] = 99
    put(tmp_path, "z-old.json", older, age=500)       # last by name, oldest
    put(tmp_path, "a-new.json", stats_object(), age=10)
    shown = statsview.newest(tmp_path, files(tmp_path))
    assert shown["file"] == "a-new.json"
    assert shown["stats"]["documents"] == 3
    assert shown["why"] is None and shown["written"]
    # the broken variant, the last by name, would have read the old one
    assert sorted(["z-old.json", "a-new.json"])[-1] == "z-old.json"


def test_the_page_gets_exactly_the_three_parts_the_file_holds(tmp_path):
    put(tmp_path, "s.json", stats_object(), age=1)
    got = statsview.newest(tmp_path, files(tmp_path))["stats"]
    raw = stats_object()
    assert got["states"] == raw["coordinates_by_parameter_axis_state"]
    assert got["foreign"] == raw["read_with_wording_off_the_list"]
    assert got["outside"] == raw["answers_outside_the_list"]
    assert set(got) == {"documents", "tuples", "states", "foreign", "outside"}
    # a part the file does not hold is empty, not made up
    bare = statsview.parts({"documents": 1})
    assert bare["states"] == {} and bare["foreign"] == {} \
        and bare["outside"] == {}
    # a malformed row is left out (the broken file)
    spoiled = stats_object()
    spoiled["read_with_wording_off_the_list"]["year_kind"].append(
        {"value": "x"})                              # no wording
    spoiled["coordinates_by_parameter_axis_state"]["scenario_region"][
        "scenario"]["read"] = "many"                 # no count
    got = statsview.parts(spoiled)
    assert len(got["foreign"]["year_kind"]) == 4
    assert "read" not in got["states"]["scenario_region"]["scenario"]


def test_no_file_says_why_and_shows_nothing(tmp_path):
    none = statsview.newest(None, files(tmp_path))
    assert none["harvest"] is False and none["file"] is None \
        and none["stats"] is None and none["why"]
    empty = statsview.newest(tmp_path, files(tmp_path))
    assert empty["harvest"] is True and empty["file"] is None \
        and empty["stats"] is None and empty["why"]
    put(tmp_path, "bad.json", "{ not json", age=1)      # cannot be read
    bad = statsview.newest(tmp_path, files(tmp_path))
    assert bad["file"] == "bad.json" and bad["stats"] is None and bad["why"]
    put(tmp_path, "list.json", "[1, 2]", age=0)         # not an object
    assert statsview.newest(tmp_path, files(tmp_path))["stats"] is None
    # a folder outside what the editor may read is refused, not read
    other = tmp_path / "other"
    put(other, "s.json", stats_object(), age=1)
    guarded = server.Files(tmp_path / "x", [tmp_path / "x"])
    refused = statsview.newest(other, guarded)
    assert refused["file"] is None and refused["stats"] is None         and refused["why"]


def test_the_server_gives_the_page_the_statistics_of_its_harvest(tmp_path):
    harvest = tmp_path / "harvest"
    put(harvest, "p-1.json", stats_object(), age=1)
    app = server.App(load_profile("scenarios"), harvest, tmp_path / "repo")
    status, shown = app.call("GET", "/api/stats", {}, None)
    assert status == 200 and shown["file"] == "p-1.json"
    assert shown["stats"]["states"]["scenario_year"]["year_kind"]["read"] == 192
    bare = server.App(load_profile("scenarios"), None, tmp_path / "repo")
    status, shown = bare.call("GET", "/api/stats", {}, None)
    assert status == 200 and shown["file"] is None and shown["why"]


@pytest.mark.skipif(not os.environ.get("DOCPIPE_REAL_STATS"),
                    reason="no real statistics file named")
def test_a_real_statistics_file_keeps_every_state_it_counts():
    path = Path(os.environ["DOCPIPE_REAL_STATS"])
    raw = json.loads(path.read_text(encoding="utf-8"))
    got = statsview.parts(raw)

    def total(states):
        return sum(n for axes in states.values() for one in axes.values()
                   for n in one.values())
    assert total(got["states"]) == total(
        raw["coordinates_by_parameter_axis_state"])


# -- 2. what a field and a dimension show ---------------------------------

@needs_node
def test_a_field_shows_only_its_own_states_in_the_order_of_the_states():
    stats = statsview.parts(stats_object())
    job = {"kind": "states", "stats": stats, "uri": "scenario_year",
           "axis": "scenario"}
    right, broken = run_node([job, dict(job, broken="ignore_field")])
    assert right == [["read", 183], ["unstated", 2], ["out_of_slice", 9]]
    assert broken != right                       # every field's added up
    # a dimension without a uri adds every field's states up
    summed = run_node([dict(job, uri=None)])[0]
    assert dict(summed) == {"read": 219, "unbacked": 19, "unstated": 2,
                            "out_of_slice": 9}
    # a field with no coordinates of the dimension has no states
    assert run_node([dict(job, uri="nothing")])[0] == []


LIST = {
    "out:other": {"label": "other", "spellings": []},
    OEO + "OEO_A": {"label": "target year", "spellings": ["2050"]},
    OEO + "OEO_B": ["base year", "base"],
}


@needs_node
def test_a_wording_shows_its_count_its_entry_and_whether_it_is_a_word_already():
    stats = statsview.parts(stats_object())
    job = {"kind": "wordings", "stats": stats, "axis": "year_kind",
           "list": LIST}
    right, never_held, no_entry = run_node(
        [job, dict(job, broken="never_held"), dict(job, broken="no_entry")])
    assert [(r["wording"], r["coordinates"], r["entry"], r["held"])
            for r in right] == [
        ("by 2050", 10, OEO + "OEO_A", False),
        ("base", 4, OEO + "OEO_B", True),       # a spelling of its entry
        ("ghost", 2, None, False),              # the list has no such entry
        ("2050", 1, OEO + "OEO_A", True)]
    assert right[0]["label"] == "target year" \
        and right[1]["label"] == "base year"
    assert never_held != right and no_entry != right
    # the entry is found by the last part of its IRI too
    short = {"OEO_A": {"label": "t", "spellings": []}}
    got = run_node([dict(job, list=short)])[0]
    assert got[0]["entry"] == "OEO_A"
    # a dimension the statistics have no wordings for shows none
    assert run_node([dict(job, axis="sector")])[0] == []


@needs_node
def test_taking_a_wording_adds_exactly_that_spelling_to_exactly_that_entry():
    stats = statsview.parts(stats_object())
    job = {"kind": "take", "stats": stats, "axis": "year_kind", "list": LIST,
           "row": 0}
    right, broken = run_node([job, dict(job, broken="first_entry")])
    after = copy.deepcopy(LIST)
    after[OEO + "OEO_A"]["spellings"].append("by 2050")
    assert right["done"] is True and right["list"] == after
    assert broken["list"] != after               # the wrong entry took it
    # a wording that already is a spelling is not taken again (row 1: base)
    held = run_node([dict(job, row=1)])[0]
    assert held["done"] is False and held["list"] == LIST
    # nor is one whose entry the list does not have (row 2: ghost)
    lost = run_node([dict(job, row=2)])[0]
    assert lost["done"] is False and lost["list"] == LIST


# -- 3. the dictionary: why a word is not taken, where else it stands -------

WORDS = {
    "a": {"label": "Fernwaerme", "spellings": ["district heat"]},
    "b": {"label": "Gas", "spellings": ["Erdgas", "natural gas"]},
    "c": ["Strom", "electricity"],
}


def ask(entry: str, word: str, **extra) -> dict:
    return {"kind": "refusal", "list": WORDS, "id": entry, "word": word,
            **extra}


@needs_node
def test_a_word_an_entry_does_not_take_says_why():
    named, held, free, blank = run_node([
        ask("a", "Fernwaerme"), ask("a", "district heat"), ask("a", "heat"),
        ask("a", "  ")])
    assert (named["why"], named["taken"]) == ("name", False)
    assert (held["why"], held["taken"]) == ("held", False)
    assert (free["why"], free["taken"]) == (None, True)
    assert blank["why"] == "empty" and blank["taken"] is False
    assert named["list"] == WORDS and held["list"] == WORDS    # untouched
    # the broken variant, a refusal that says nothing, tells the cases apart
    silent = run_node([ask("a", "Fernwaerme", broken="silent")])[0]
    assert silent["why"] != named["why"]
    # the refusal and addWord agree: refused exactly where nothing is added
    jobs = [ask(entry, word) for entry in ("a", "b", "c")
            for word in ("Gas", "Strom", "Erdgas", "electricity", "new", "")]
    for job, got in zip(jobs, run_node(jobs)):
        assert (got["why"] is None) == got["taken"], (job["id"], job["word"])
    # an entry the list does not have takes nothing
    assert run_node([ask("zz", "x")])[0]["why"] == "unknown"


@needs_node
def test_a_word_that_stands_under_another_entry_names_that_entry():
    on_b, on_c, nowhere, own = run_node([
        ask("a", "natural gas"), ask("a", "electricity"), ask("a", "x"),
        ask("b", "natural gas")])
    assert on_b["at"] == ["b"] and on_c["at"] == ["c"]
    assert nowhere["at"] == []
    assert own["at"] == [] and own["why"] == "held"     # not itself


@needs_node
def test_moving_it_here_takes_the_word_from_its_entry_and_puts_it_here():
    job = {"kind": "move", "list": WORDS, "from": "b", "to": "a",
           "word": "Erdgas"}
    right, broken = run_node([job, dict(job, broken="copy")])
    after = copy.deepcopy(WORDS)
    after["b"]["spellings"].remove("Erdgas")
    after["a"]["spellings"].append("Erdgas")
    assert right["done"] is True and right["list"] == after
    assert broken["list"] != after               # it stayed on the old entry
    # an array entry loses its word too, and the name stays first
    arr = run_node([{"kind": "move", "list": WORDS, "from": "c", "to": "a",
                     "word": "electricity"}])[0]
    assert arr["list"]["c"] == ["Strom"]
    # a target that holds the word already takes nothing
    twice = run_node([dict(job, list=dict(WORDS, a={
        "label": "Fernwaerme", "spellings": ["Erdgas"]}))])[0]
    assert twice["done"] is False


# -- 4. the side columns can be folded --------------------------------------

@needs_node
def test_the_folds_come_back_as_they_were_left_and_a_failing_storage_leaves_both_open():
    left = {"nav": True, "panel": False}
    open_both = {"nav": False, "panel": False}
    job = {"kind": "folds", "write": left}
    right, broken, blocked = run_node([
        job, dict(job, broken="ignore_stored"),
        {"kind": "folds", "storage": "throws", "write": left}])
    assert right["read"] == left
    assert json.loads(right["stored"][FOLDS_KEY]) == left
    assert broken["read"] != left                # the stored fold ignored
    assert blocked["read"] == open_both
    # nothing stored: both open; garbage stored: both open
    assert run_node([{"kind": "folds"}])[0]["read"] == open_both
    junk = run_node([{"kind": "folds", "initial": {FOLDS_KEY: "[1"}}])[0]
    assert junk["read"] == open_both


# -- 5. the value types by plain names --------------------------------------

def test_every_built_in_value_type_has_its_plain_name():
    source = NAMES.read_text(encoding="utf-8")
    body = source[source.index("export function typeName"):]
    named = set(re.findall(r"case '(\w+)':", body))
    assert set(spec_module.BUILTIN_TYPES) <= named
    # the broken source, a type without its case, is found
    spoiled = body.replace("case 'int':", "case 'integer':")
    assert not set(spec_module.BUILTIN_TYPES) <= set(
        re.findall(r"case '(\w+)':", spoiled))
