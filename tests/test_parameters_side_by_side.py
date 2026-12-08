"""
test_parameters_side_by_side.py: a pass over a stored harvest asks the
dimensions of different parameters of a document side by side (owner
decision 2026-12-08, "Ja, wie die Ernte": a rehearsal asked its
four documents' dimensions one after the other, 28 requests a second
against the 130 of its harvest; `passboxes.by_parameter_beside`, the frame
"each dimension" of `passflow.run_node`, `passboxes.box_reopen_closed`).

The promise in one sentence: where the rows of a dimension go side by side,
the dimensions of different parameters go side by side, AND each
parameter's dimensions one after the other in their order, AND the document
ends as one dimension after the other leaves it (the same requests, the
same rows, the refusals in the same order, the same counts), AND a frame's
values hold on every thread, AND a dimension that fails stops the others and
is raised, AND without the run's threads or the drawing's word nothing goes
side by side.

Broken by construction: a parameter that ends last while its refusal comes
first, each dimension a chain of its own (a request then shows its row
before the dimension before it was read again), a frame without its values,
a failure one after the other, a run without threads.

Author: Felix Vossel
"""
from __future__ import annotations

import copy
import json
import threading
import time
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace

import pytest

from docpipe import rules
from docpipe.extraction import fields, passboxes, passflow, runner, topup
from docpipe.extraction.spec import load as load_spec
from docpipe.extraction.surveyed import SurveyedHarvest
from docpipe.extraction.verify import Refusal

REPO = Path(__file__).resolve().parent.parent
SPEC = load_spec(json.loads(
    (REPO / "profiles" / "kwp" / "extraction_spec.json").read_text(
        encoding="utf-8")))
# Two parameters of the spec, each with two dimensions asked again.
FIRST, SECOND = (next(p for p in SPEC.parameters if p.uri == uri)
                 for uri in ("energy_consumption", "emission"))
SLOTS = {p.uri: fields.asked_slots(p)[:2] for p in (FIRST, SECOND)}
FRAME = next(node for node in passflow.load("node_check") if "each" in node)
# The first row of each parameter is refused when its first dimension is
# read again: (value, index of the dimension).
REFUSED = {(1, 0), (3, 0)}
WAIT = 10           # seconds a dimension waits for another at most


def rows_of() -> list:
    """Two rows of each parameter, each with both its dimensions open."""
    out = []
    for parameter, values in ((FIRST, (1, 2)), (SECOND, (3, 4))):
        for value in values:
            row = {"kind": "tuple", "parameter": parameter.uri,
                   "value": value, "quote": f"Erdgas {value} GWh",
                   "provenance": {"owner_kind": "section", "owner_id": value,
                                  "document_id": 1}}
            for slot in SLOTS[parameter.uri]:
                row[f"{slot.name}_state"] = fields.EXHAUSTED
            out.append(row)
    return out


class Asked:
    """The harvest's sweep stood in for: each request as the value, its
    parameter, the dimension asked and the states the row shows of its two
    dimensions; how many sweeps were open at once; the refusals in the order
    they were made. With *hold* = ((parameter, index), (parameter, index)),
    the first dimension named waits until the second is asked."""

    def __init__(self, hold=None):
        self.hold = hold
        self.requests: list = []
        self.refused: list = []
        self.lock = threading.Lock()
        self.open = self.most = 0
        self.came = threading.Event()
        self.waited = None

    def __call__(self, jobs, slots):
        with self.lock:
            self.open += 1
            self.most = max(self.most, self.open)
        try:
            for _batch, entries in jobs:
                for entry in entries:
                    self.ask(entry.claim, slots[0])
        finally:
            with self.lock:
                self.open -= 1

    def ask(self, claim: dict, slot) -> None:
        names = [one.name for one in SLOTS[claim["parameter"]]]
        index = names.index(slot.name)
        with self.lock:
            self.requests.append((claim["parameter"], claim["value"],
                                  slot.name, tuple(claim.get(f"{n}_state")
                                                   for n in names)))
        here = (claim["parameter"], index)
        if self.hold is not None and here == self.hold[1]:
            self.came.set()
        if self.hold is not None and here == self.hold[0]:
            self.waited = self.came.wait(WAIT)
        claim[slot.name] = f"{claim['value']}/{slot.name}"
        claim[f"{slot.name}_state"] = fields.READ
        if (claim["value"], index) in REFUSED:
            claim["refuse_me"] = True

    def reverify(self, row, claim, parameter, source, locate):
        if claim.get("refuse_me"):
            with self.lock:
                self.refused.append(claim["value"])
            return Refusal(dict(claim), "a unit no list holds")
        return {**claim, "kind": "tuple",
                "provenance": dict(row.get("provenance") or {})}


def asked(monkeypatch, folder: Path, stand_in: Asked, *, beside: bool,
          how: str = "frame"):
    """A document's four dimensions asked again by the frame of the node
    check (*how* "frame") or by the step that opens closed rows ("reopen"),
    side by side where *beside*: the document."""
    monkeypatch.setattr(topup, "_reverify", stand_in.reverify)
    sources = {("section", n): SimpleNamespace(
        owner_kind="section", owner_id=n, text=f"Erdgas {n} GWh",
        provenance={"document_id": 1}) for n in (1, 2, 3, 4)}
    run = passflow.Run(deps={"sweep": stand_in,
                             "owner_sources": lambda owners: sources,
                             "beside": lambda document_id: beside})
    folder.mkdir(parents=True, exist_ok=True)
    doc = passboxes.Doc(run, folder / "a.jsonl", 1)
    rows = rows_of()
    doc.stored = SimpleNamespace(tuples=rows, refusals=[])
    doc.doc_spec = SPEC
    units = topup.open_coordinates(rows, SPEC)
    assert [(p.uri, len(r)) for p, _s, r in units] == [
        (FIRST.uri, 2), (FIRST.uri, 2), (SECOND.uri, 2), (SECOND.uri, 2)]
    if how == "frame":
        doc.units = [passboxes.Unit(None, p, s, r) for p, s, r in units]
        passflow.run_node(run, doc, FRAME)
    else:
        monkeypatch.setattr(passboxes, "reopened_by_gate",
                            lambda *args: units)
        passboxes.box_reopen_closed(run, doc, {})
    return doc


def ended(doc, stand_in: Asked) -> dict:
    """What the document ends with: its rows, its refusals in order, its
    counts, and each parameter's requests in their order."""
    return {"rows": json.dumps(doc.tuples, sort_keys=True),
            "demoted": json.dumps(doc.demoted, sort_keys=True),
            "stats": dict(doc.stats),
            "requests": {uri: [one for one in stand_in.requests
                               if one[0] == uri]
                         for uri in (FIRST.uri, SECOND.uri)}}


@pytest.mark.parametrize("how", ["frame", "reopen"])
def test_the_parameters_go_side_by_side_and_end_as_one_after_the_other(
        monkeypatch, tmp_path, how):
    alone = Asked()
    alone_doc = asked(monkeypatch, tmp_path / "alone", alone, beside=False,
                      how=how)
    # The first parameter's first dimension waits until the second
    # parameter's last is asked: only side by side does that come.
    beside = Asked(hold=((FIRST.uri, 0), (SECOND.uri, 1)))
    doc = asked(monkeypatch, tmp_path / "beside", beside, beside=True,
                how=how)
    assert beside.waited is True and beside.most == 2
    assert alone.most == 1
    # Broken by construction: the second parameter ended first, so its
    # refusal was made first ...
    assert beside.refused == [3, 1] and alone.refused == [1, 3]
    # ... and the document ends as one after the other leaves it.
    assert ended(doc, beside) == ended(alone_doc, alone)
    assert [row["claim"]["value"] for row in doc.demoted] == [1, 3]
    assert doc.stats["refused after re-reading"] == 2
    # Each parameter's second dimension shows its first read again.
    second = SLOTS[FIRST.uri][1].name
    assert [states for uri, _v, name, states in beside.requests
            if uri == FIRST.uri and name == second] == [
                (fields.READ, None)]


def test_each_dimension_a_chain_of_its_own_shows_a_row_unread(monkeypatch,
                                                               tmp_path):
    # Broken by construction: every dimension on a thread of its own. The
    # first parameter's second dimension is asked while its first still
    # waits, so its request shows the first dimension as it was before.
    monkeypatch.setattr(passboxes, "by_parameter",
                        lambda items, parameter_of: [[one] for one in items])
    broken = Asked(hold=((FIRST.uri, 0), (FIRST.uri, 1)))
    try:
        asked(monkeypatch, tmp_path, broken, beside=True)
    except Exception:           # two dimensions of one row at once
        pass
    assert broken.waited is True
    second = SLOTS[FIRST.uri][1].name
    assert (fields.EXHAUSTED, None) in [
        states for uri, _v, name, states in broken.requests
        if uri == FIRST.uri and name == second]


def bare_doc(folder: Path, beside: bool):
    run = passflow.Run(deps={"beside": lambda document_id: beside})
    doc = passboxes.Doc(run, folder / "a.jsonl", 1)
    doc.stored = SimpleNamespace(tuples=[], refusals=[])
    doc.units = [passboxes.Unit(None, parameter, slot)
                 for parameter in (FIRST, SECOND)
                 for slot in SLOTS[parameter.uri]]
    return run, doc


def test_a_frame_lays_its_values_over_its_dimensions_on_every_thread(
        monkeypatch, tmp_path):
    held: list = []

    def noting(run, doc, node):
        held.append((rules.get("reread_refused_becomes_refusal"),
                     threading.current_thread() is threading.main_thread()))
    monkeypatch.setitem(passboxes.ACTS, "take_back", noting)
    for kind in ("better", "derive"):
        monkeypatch.setitem(passboxes.ACTS, kind, lambda *args: None)
    frame = {**copy.deepcopy(FRAME),
             "rules": {"reread_refused_becomes_refusal": "keep_old"}}
    run, doc = bare_doc(tmp_path, beside=True)
    passflow.run_node(run, doc, frame)
    assert held == [("keep_old", False)] * 4
    # Broken by construction: the frame without its values reads the run's.
    held.clear()
    passflow.run_node(run, doc, copy.deepcopy(FRAME))
    assert held == [("refusal", False)] * 4
    # One after the other the dimensions stay on the caller's thread.
    held.clear()
    run, doc = bare_doc(tmp_path, beside=False)
    passflow.run_node(run, doc, frame)
    assert held == [("keep_old", True)] * 4


def test_a_dimension_that_fails_stops_the_others_and_is_raised(monkeypatch,
                                                               tmp_path):
    ran: list = []
    started, gone = threading.Event(), threading.Event()

    def take_back(run, doc, node):
        ran.append(doc.unit.parameter.uri)
        if doc.unit.parameter is FIRST:
            started.wait(WAIT)  # the second parameter's first is under way
            gone.set()
            raise RuntimeError("the first parameter fails")
        started.set()
        gone.wait(WAIT)
        time.sleep(0.3)         # the failure is noted before this one ends
    monkeypatch.setitem(passboxes.ACTS, "take_back", take_back)
    for kind in ("better", "derive"):
        monkeypatch.setitem(passboxes.ACTS, kind, lambda *args: None)
    run, doc = bare_doc(tmp_path, beside=True)
    with pytest.raises(RuntimeError, match="first parameter"):
        passflow.run_node(run, doc, FRAME)
    assert ran.count(SECOND.uri) == 1       # of its two dimensions
    # One after the other the second parameter is never asked.
    ran.clear()
    run, doc = bare_doc(tmp_path, beside=False)
    with pytest.raises(RuntimeError, match="first parameter"):
        passflow.run_node(run, doc, FRAME)
    assert ran == [FIRST.uri]


def test_without_the_drawings_word_or_the_runs_threads_nothing_goes_beside(
        monkeypatch, tmp_path):
    asked_: list = []
    doc = SimpleNamespace(document_id=1)
    for deps in ({}, {"beside": lambda document_id: False}):
        assert passboxes.by_parameter_beside(
            SimpleNamespace(deps=deps), doc, [1, 2], None,
            lambda on, item: asked_.append(item)) is False
    assert asked_ == []
    # The harvest hands rows over together where the run gave it a way to
    # and the drawing's frame of values asks together.
    reader = SimpleNamespace(engine=SimpleNamespace(
        sweeps_together=lambda: True))
    whole = SurveyedHarvest(SPEC, lambda spec: reader,
                            lambda document_id: [],
                            each=lambda jobs, run: None)
    assert whole.sweeps_together(1) is True
    assert SurveyedHarvest(SPEC, lambda spec: reader,
                           lambda document_id: []).sweeps_together(1) is False
    # The run: the drawing's word and its threads (`runner.AHEAD`).
    told = {"together": True}
    whole = SimpleNamespace(
        sweeps_together=lambda document_id: told["together"])
    made = runner.follow_up_run(
        Namespace(db=tmp_path / "x.db", out=tmp_path, top_up_key=None),
        SPEC, {}, [], {}, whole, None, None, None, [], {}, None, None, 1,
        None, None, None, None)
    monkeypatch.setattr(runner, "AHEAD", object())
    assert made.deps["beside"](1) is True
    monkeypatch.setattr(runner, "AHEAD", None)
    assert made.deps["beside"](1) is False
    monkeypatch.setattr(runner, "AHEAD", object())
    told["together"] = False
    assert made.deps["beside"](1) is False
