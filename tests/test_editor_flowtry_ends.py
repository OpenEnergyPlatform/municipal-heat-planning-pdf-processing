"""
test_editor_flowtry_ends.py: what the dry run of the flow tab promises about
the steps after a document is read, its choice of a document and its pages
field (docpipe/editor/flowtry.py; the review of the editor of 2026-11-27,
points 7 and 14: COV-2 and USE-7).

The promises, each in one sentence, each with a case that breaks it by
construction:

1. Every step the run does after a document is read (the calculation, the
   catalogue, the choices) AND the writing is tried or named as not tried,
   with its reason; a step switched off is neither.
2. A choice is asked as the run asks it, kept at its own step with its
   count AND nothing is sent.
3. The calculation's request is built as the run builds it and kept at the
   compute step AND no code is run in a sandbox.
4. The catalogue's look-ups are kept at the catalogue step AND none is made;
   a catalogue whose look-up a dry run cannot hold back is not run.
5. A step that stops on an error is named and the others are still tried.
6. The choice of a document finds every document of the corpus database,
   by the start of its number or by words of its title, the exact number
   first, never capped.
7. The pages field takes a page, a range and a list of them AND refuses
   anything else, never reading it as the whole document.

Author: Felix Vossel
"""
from __future__ import annotations

import contextlib
import copy
import json
import sqlite3
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

from docpipe import rules
from docpipe.editor import flowtry, server, specs
from docpipe.extraction import flow, runner
from docpipe.inference import code_exec
from docpipe.profile import load_profile
from profiles.scenarios import choices as asked

from test_compute_step import SPEC as KWP_SPEC, amount, batch_of, share

REPO = Path(__file__).resolve().parent.parent
ENDS = ("compute", "catalogue", "choose", "write")


def nothing_is_sent(monkeypatch) -> None:
    """The way out of every kind of request raises."""
    def never(*args, **kwargs):
        raise AssertionError("a dry run sent something")
    monkeypatch.setattr(runner, "ask_in_grammar", never)
    monkeypatch.setattr(runner, "_client", never)
    monkeypatch.setattr(urllib.request, "urlopen", never)
    monkeypatch.setattr(code_exec, "run_code", never)


@pytest.fixture
def scenarios(monkeypatch):
    monkeypatch.setenv("DOCPIPE_PROFILE", "scenarios")
    profile = load_profile("scenarios")
    with open(profile.component("extraction", "SPEC_PATH"), "rb") as handle:
        spec = runner.load_spec(specs.parse(handle.read()))
    nothing_is_sent(monkeypatch)
    with rules.overlaid():
        rules.use(profile)
        yield profile, spec


def tried(scenarios, tree=None, mode: str = "first_line") -> dict:
    profile, spec = scenarios
    return flowtry.run(profile, spec,
                       flow.tree_of(profile) if tree is None else tree,
                       flow.in_effect(profile),
                       flowtry.example_sources(spec), mode)


def on_ends(tree) -> set:
    """The ids of the steps after the reading that are on in *tree*."""
    return {node["id"] for node in tree if isinstance(node, dict)
            and "box" in node and not node.get("off")
            and rules.step_kind(node) in ENDS}


def named(got: dict) -> set:
    """The ids the result names, tried or not."""
    ends = got["ends"]
    return set(ends["tried"]) | {one["id"] for one in ends["not_tried"]}


# -- 1. every step after the reading is tried or named ------------------------

def test_every_step_after_the_reading_is_tried_or_named(scenarios):
    profile, _ = scenarios
    tree = flow.tree_of(profile)
    got = tried(scenarios)
    assert named(got) == on_ends(tree) >= {"compute", "catalogue",
                                          "name_forms", "write"}
    assert not set(got["ends"]["tried"]) & {
        one["id"] for one in got["ends"]["not_tried"]}
    # each step tried shows its count, also where it asked nothing
    assert set(got["ends"]["tried"]) <= set(got["boxes"])
    # what cannot be tried is said with why: the profile has no calculation,
    # the writing writes files
    why = {one["id"]: one["why"] for one in got["ends"]["not_tried"]}
    assert why["compute"] == flowtry.NOTHING_TO_DO
    assert why["write"] == flowtry.WRITES
    # the failure by construction: a step switched off is neither tried nor
    # named, so the result no longer names every step of the whole drawing
    off = copy.deepcopy(tree)
    for node in off:
        if isinstance(node, dict) and node.get("id") == "name_forms":
            node["off"] = True
    again = tried(scenarios, off)
    assert named(again) == on_ends(off) != on_ends(tree)
    assert "name_forms" not in named(again) and "name_forms" not in \
        again["boxes"]


# -- 2. a choice is asked as the run asks it ----------------------------------

def one_question(monkeypatch, step: str = "name_forms", count: int = 1):
    """The steps of the scenario flow ask *count* questions at *step*."""
    from docpipe.extraction import choices

    def question(report, spec):
        return [choices.Question(
            shown={"forms": [{"number": 1, "form": "A"},
                             {"number": 2, "form": "B"}]},
            read=lambda reply: None, take=lambda answer: None,
            options={"size": 2}, why=lambda reply: "not shown",
            noted={"value": f"S{i}"}) for i in range(count)]
    for name in asked.QUESTIONS:
        monkeypatch.setitem(asked.QUESTIONS, name,
                            question if name == step
                            else (lambda report, spec: []))


def test_a_choice_is_kept_at_its_own_step_with_its_count(scenarios,
                                                        monkeypatch):
    one_question(monkeypatch, "name_forms", count=3)
    got = tried(scenarios)
    here = got["boxes"]["name_forms"]
    # three questions; each unreadable answer is asked again as often as
    # the flow says (`follow_ups`)
    assert here["kinds"]["choose"] == 3 and here["requests"] >= 3
    first = here["first"]
    assert first["kind"] == "choose" and first["system"] \
        and json.loads(first["message"])["forms"][0]["form"] == "A"
    # the other steps of its kind asked nothing
    assert got["boxes"]["description"]["requests"] == 0
    assert "name_forms" in got["ends"]["tried"]
    # the failure by construction: where the profile asks no question at the
    # step, its count is none and no request is kept
    one_question(monkeypatch, "name_forms", count=0)
    none = tried(scenarios)["boxes"]["name_forms"]
    assert none["requests"] == 0 and none["first"] is None


# -- 3. the calculation's request ---------------------------------------------

class FakeReader:
    """The part of a reader the steps after the reading use."""

    def __init__(self, recorder):
        self.asks = SimpleNamespace(own=recorder.own)
        self.engine = SimpleNamespace(step_of=lambda kind:
                                      contextlib.nullcontext(),
                                      step=lambda node:
                                      contextlib.nullcontext())

    def follow_ups(self) -> int:
        return 1


def calculation(monkeypatch, *rows) -> tuple:
    """(the result of the steps after the reading, the recorder) of kwp's
    flow tried on made-up rows *rows*, which open (or not) a question of
    the calculation."""
    monkeypatch.setenv("DOCPIPE_PROFILE", "kwp")
    profile = load_profile("kwp")
    nothing_is_sent(monkeypatch)
    monkeypatch.setattr(flowtry.surveyed, "taken_of", lambda *a: SimpleNamespace(
        answered=[(batch_of(*rows), {})]) if rows else SimpleNamespace(
        answered=[]))
    monkeypatch.setattr(runner, "fold_answers", lambda answered, report, **k:
                        report.tuples.extend(rows))
    recorder = flowtry.Recorder(profile, "nothing")
    with rules.overlaid():
        rules.use(profile)
        got = flowtry.end_steps(profile, KWP_SPEC, flow.tree_of(profile),
                                FakeReader(recorder), recorder, [], [], 7)
    return got, recorder


def test_the_calculation_is_built_as_the_run_builds_it_and_kept(monkeypatch):
    got, recorder = calculation(monkeypatch, share(21), amount(185200))
    assert "compute" in got["tried"]
    here = recorder.by_box["compute"]
    assert here["requests"] == 1 and here["kinds"]["compute"] == 1
    first = here["first"]
    # the instruction of the step and the numbers the question shows
    assert first["system"] and "185200" in first["message"] \
        and "21" in first["message"]
    # the failure by construction: rows that leave nothing open ask nothing
    none, recorder = calculation(monkeypatch, amount(185200))
    assert "compute" in none["tried"]
    assert recorder.by_box["compute"]["requests"] == 0


# -- 4. the catalogue ---------------------------------------------------------

def test_the_catalogue_lookups_are_kept_and_none_is_made(scenarios):
    got = tried(scenarios)
    here = got["boxes"]["catalogue"]
    assert "catalogue" in got["ends"]["tried"]
    assert here["requests"] >= 1 and here["kinds"]["catalogue"] >= 1
    assert json.loads(here["first"]["message"])["look_up_by"] in (
        "doi", "title")
    # nothing was fetched: the way out of urlopen raises in this fixture


def test_a_catalogue_that_cannot_be_held_back_is_not_run(scenarios):
    profile, spec = scenarios
    called = []

    def complete(report, spec, db=None):
        called.append(1)
        raise AssertionError("it would look up on its own")

    class Bare:
        """The profile with a catalogue that has no hook for its look-ups."""

        def component(self, module, attr):
            if (module, attr) == ("completion", "complete"):
                return complete
            return profile.component(module, attr)

    recorder = flowtry.Recorder(profile, "nothing")
    got = flowtry.end_steps(Bare(), spec, flow.tree_of(profile),
                            FakeReader(recorder), recorder, [], [], 7)
    why = {one["id"]: one["why"] for one in got["not_tried"]}
    assert why["catalogue"] == flowtry.LOOKS_UP and not called
    assert "catalogue" not in got["tried"]
    # the failure by construction: a catalogue with the hooks is run
    def hooked(report, spec, db=None, fetch=None, fetch_doi=None):
        called.append(1)

    class Hooked(Bare):
        def component(self, module, attr):
            if (module, attr) == ("completion", "complete"):
                return hooked
            return super().component(module, attr)
    recorder = flowtry.Recorder(profile, "nothing")
    got = flowtry.end_steps(Hooked(), spec, flow.tree_of(profile),
                            FakeReader(recorder), recorder, [], [], 7)
    assert "catalogue" in got["tried"] and called


# -- 5. a step that stops --------------------------------------------------------

def test_a_step_that_stops_is_named_and_the_others_are_still_tried(
        scenarios, monkeypatch):
    real = dict(asked.QUESTIONS)

    def stops(report, spec):
        raise ValueError("a question that cannot be built")
    for name in asked.QUESTIONS:
        monkeypatch.setitem(asked.QUESTIONS, name, stops)
    got = tried(scenarios)
    failed = {one["id"]: one for one in got["ends"]["not_tried"]
              if one["why"] == flowtry.FAILED}
    assert {"name_forms", "same_names"} <= set(failed)
    assert "question that cannot be built" in failed["name_forms"]["detail"]
    # the others were still tried
    assert "catalogue" in got["ends"]["tried"]
    # the failure by construction: without the error nothing is named failed
    for name, ask in real.items():
        monkeypatch.setitem(asked.QUESTIONS, name, ask)
    assert not [one for one in tried(scenarios)["ends"]["not_tried"]
                if one["why"] == flowtry.FAILED]


# -- 6. the choice of a document ----------------------------------------------

@pytest.fixture
def corpus(tmp_path):
    path = tmp_path / "corpus.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE documents (id INTEGER PRIMARY KEY, "
                   "title TEXT, filename TEXT)")
        db.executemany("INSERT INTO documents VALUES (?, ?, ?)", [
            (i, f"Wärmeplan Stadt {i}" if i % 2 else None,
             f"plan_{i}.pdf") for i in range(1, 301)])
        db.execute("INSERT INTO documents VALUES (1200, 'Kassel Wärmeplan', "
                   "'k.pdf')")
    return path


def test_every_document_is_found_by_number_or_title_and_none_is_capped(
        corpus):
    everything = flowtry.documents(corpus)
    assert len(everything) == 301 and everything[-1]["id"] == 1200
    # a number that starts an id; the exact one first
    got = [one["id"] for one in flowtry.documents(corpus, "12")]
    assert got[0] == 12 and {12, 120, 121, 1200} <= set(got) \
        and 13 not in got
    # a document far beyond the 200th is found by its number and by words
    assert [one["id"] for one in flowtry.documents(corpus, "299")] == [299]
    assert [one["id"] for one in flowtry.documents(corpus, "wärmeplan kassel")
            ] == [1200]
    assert flowtry.documents(corpus, "STADT 7")[0]["id"] == 7
    # a title that is missing shows the file name
    assert flowtry.documents(corpus, "plan_2.pdf")[0]["title"] \
        == "plan_2.pdf"
    assert flowtry.title_of(corpus, 250) == "plan_250.pdf"
    assert flowtry.title_of(corpus, 999999) == "999999"
    # the failure by construction: the cap of 200 the page had before hides
    # the documents after it
    capped = flowtry.documents(corpus, limit=200)
    assert len(capped) == 200 and 299 not in [one["id"] for one in capped]


def test_the_server_answers_the_search_of_the_document_choice(
        corpus, monkeypatch):
    profile = load_profile("scenarios")
    app = server.App(profile, None, REPO)
    monkeypatch.setattr(app, "_corpus_db", lambda body=None: corpus)
    status, shown = app.call("GET", "/api/flow/documents", {"q": "299"}, None)
    assert status == 200 and [d["id"] for d in shown["documents"]] == [299]
    status, shown = app.call("GET", "/api/flow/documents", {}, None)
    assert len(shown["documents"]) == 301


# -- 7. the pages field -------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("12", [(12, 12)]), ("3-9", [(3, 9)]), ("3-5, 8", [(3, 5), (8, 8)]),
    (" 3 – 9 ;11", [(3, 9), (11, 11)]), ("", None), ("  ", None),
    (None, None), ([3, 9], [(3, 9)]), ([[1, 2], [5, 5]], [(1, 2), (5, 5)])])
def test_the_pages_field_takes_a_page_a_range_and_a_list(text, expected):
    assert flowtry.pages_of(text) == expected


@pytest.mark.parametrize("text", [
    "abc", "9-3", "0", "3-", "-3", "1,,2", "3-5 8", "1-2-3", "page 4",
    [3], ["a", "b"], [[1, 2], [3]], 12, [True, 3]])
def test_the_pages_field_refuses_what_it_does_not_understand(text):
    with pytest.raises(flowtry.Refused) as said:
        flowtry.pages_of(text)
    assert str(said.value) == flowtry.PAGES_NOT_UNDERSTOOD


def test_pages_choose_the_passages_and_a_bad_input_is_not_the_whole_document(
        monkeypatch):
    sources = [SimpleNamespace(provenance={"page": page}) for page in range(
        1, 11)]
    monkeypatch.setattr(runner, "make_rest_of_document",
                        lambda db: lambda document, taken: list(sources))

    def pages(given) -> list:
        return [s.provenance["page"] for s in flowtry.sources_of(
            "x.db", 1, given)]
    assert pages("3-5, 8") == [3, 4, 5, 8]
    assert pages("7") == [7]
    assert pages("12") == []             # a page the document does not have
    assert pages("") == list(range(1, 11))
    # the failure by construction: an input not understood is refused before
    # anything is read, where the page used to run every page
    with pytest.raises(flowtry.Refused):
        pages("seven")


def test_the_server_refuses_pages_it_does_not_understand(corpus, monkeypatch):
    profile = load_profile("scenarios")
    app = server.App(profile, None, REPO)
    app.spec_path = Path(profile.package_dir) / "extraction_spec.json"
    monkeypatch.setattr(app, "_corpus_db", lambda body=None: corpus)
    status, shown = app.call("POST", "/api/flow/try", {}, {
        "document": 5, "pages": "seven", "mode": "nothing"})
    assert status == 400 and shown["error"] == flowtry.PAGES_NOT_UNDERSTOOD
