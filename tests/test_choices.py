"""The steps that choose among what a document's rows hold, once it is read
(`choices`, `runner.make_chooser`; owner decisions 2026-11-25).

1. A profile that asks no such question has no such step in its run, AND a
   flow whose steps of this kind are off has none, AND a flow with them
   runs them in its order.
2. Each question is asked as its step says: under the step's prompt, with
   the step's inputs, in the form of its answer, AND with the step's own
   answer room.
3. An answer marks the rows, AND one that is no answer to its question is
   asked again with the reason as often as the flow says, AND a question
   nobody answered leaves the rows as they were read.
4. The reading of a document does not run these steps, the run does them
   once the document is completed, AND they stand before the writing in
   the flow.
5. A preset may name the prompt its request is asked with, AND a step's own
   prompt goes before it.
6. The numbers of an answer are whole numbers its question showed, none
   twice.
"""
import copy
from types import SimpleNamespace

import pytest

from docpipe import rules
from docpipe.extraction import choices, flow as flow_map, general, runner
from docpipe.extraction.engine import Engine
from docpipe.profile import load_profile
from profiles.scenarios import choices as asked

from test_addressed import SCENARIOS, Model, reader_of

PROFILE = load_profile("scenarios")


@pytest.fixture(autouse=True)
def _scenario_rules(monkeypatch):
    monkeypatch.setenv("DOCPIPE_PROFILE", "scenarios")
    with rules.overlaid():
        rules.use(PROFILE)
        yield


class Stand:
    """A stand-in for the reader a document was read with: its requests
    answered in turn, each kept with what it was asked."""

    def __init__(self, *replies, follow_ups: int = 1):
        self.replies = list(replies)
        self.asked: list = []
        self.asks = SimpleNamespace(own=self.own)
        self.engine = SimpleNamespace(step=lambda node: rules.in_step(
            rules.stepped(node, Engine.own_values(node))))
        self._follow_ups = follow_ups

    def follow_ups(self) -> int:
        return self._follow_ups

    def own(self, prompt, payload, document_id, /, shape, example,
            follow=False, kind=None, **noted):
        self.asked.append(SimpleNamespace(
            prompt=prompt, payload=payload, shape=shape, example=example,
            follow=follow, kind=kind, noted=noted, document=document_id,
            room=rules.get("max_tokens")))
        if not self.replies:
            pytest.fail("one request more than the test answers")
        return self.replies.pop(0)


def one_question(monkeypatch, step: str = "name_forms", **shown) -> list:
    """The steps of the scenario flow ask one question, at *step*: which of
    two things; what its answer marked is the list this returns."""
    marked: list = []
    question = choices.Question(
        shown=shown or {"forms": [{"number": 1, "form": "A"},
                                  {"number": 2, "form": "B"}]},
        read=lambda reply: (choices.numbers(reply.get("name"), 2) or [None]
                            )[0] if len(choices.numbers(
                                reply.get("name"), 2) or []) == 1 else None,
        take=marked.append, options={"size": 2},
        why=lambda reply: choices.not_shown(reply, "forms"),
        noted={"value": "A"})
    for name in asked.QUESTIONS:
        monkeypatch.setitem(
            asked.QUESTIONS, name,
            (lambda report, spec: [question]) if name == step
            else (lambda report, spec: []))
    return marked


REPORT = SimpleNamespace(tuples=[], document_id=7)


# -- 1. where the steps run ---------------------------------------------------

def test_a_profile_that_asks_nothing_has_no_such_step():
    assert runner.make_chooser(PROFILE) is not None
    # the failure by construction: kwp asks no such question
    assert runner.make_chooser(load_profile("kwp")) is None
    assert runner.choose_steps(load_profile("kwp")) == []


def test_steps_that_are_off_are_not_run(monkeypatch):
    tree = copy.deepcopy(flow_map.tree_of(PROFILE))
    assert [node["id"] for node, _ in runner.choose_steps(PROFILE)] == [
        "name_forms", "description", "region_place", "same_names"]
    for node in tree:
        if isinstance(node, dict) and node.get("id") in (
                "name_forms", "region_place"):
            node["off"] = True
    monkeypatch.setattr(flow_map, "tree_of", lambda profile=None: tree)
    assert [node["id"] for node, _ in runner.choose_steps(PROFILE)] == [
        "description", "same_names"]
    for node in tree:
        if isinstance(node, dict) and rules.step_kind(node) == "choose":
            node["off"] = True
    assert runner.make_chooser(PROFILE) is None


# -- 2. a question is asked as its step says ----------------------------------

def test_a_question_is_asked_under_its_steps_prompt_inputs_form_and_room(
        monkeypatch):
    marked = one_question(monkeypatch)
    stand = Stand({"name": 2, "short": 1})
    came = runner.make_chooser(PROFILE)(REPORT, SCENARIOS, stand)
    (sent,) = stand.asked
    assert sent.prompt == "extraction/name_forms"
    assert sent.payload == {"forms": [{"number": 1, "form": "A"},
                                      {"number": 2, "form": "B"}]}
    assert sent.kind == "choose" and sent.document == 7
    assert sent.noted == {"step": "name_forms", "value": "A"}
    assert set(sent.shape["json_schema"]["schema"]["properties"]) == {
        "name", "short"}
    node = next(node for node, _ in runner.choose_steps(PROFILE)
                if node["id"] == "name_forms")
    assert sent.room == node["rules"]["max_tokens"] != rules.get("max_tokens")
    assert marked == [2]
    assert came["name_forms"] == {"asked": 1, "answered": 1}
    assert came["description"] == {"asked": 0, "answered": 0}


def test_each_step_asks_under_its_own_prompt(monkeypatch):
    for step, prompt in (("description", "extraction/description"),
                         ("region_place", "extraction/region_place"),
                         ("same_names", "extraction/same_names")):
        one_question(monkeypatch, step)
        stand = Stand({"name": 1})
        runner.make_chooser(PROFILE)(REPORT, SCENARIOS, stand)
        assert [sent.prompt for sent in stand.asked] == [prompt]


# -- 3. answers, asked again, unanswered --------------------------------------

def test_an_answer_that_is_none_is_asked_again_with_the_reason(monkeypatch):
    marked = one_question(monkeypatch)
    stand = Stand({"name": 5}, {"name": 1})
    came = runner.make_chooser(PROFILE)(REPORT, SCENARIOS, stand)
    first, again = stand.asked
    assert not first.follow and again.follow
    assert again.payload["answer"] == {"name": 5}
    assert "forms" in again.payload["what"][0] \
        and "5" in again.payload["what"][0]
    assert again.payload["forms"] == first.payload["forms"]
    assert marked == [1] and came["name_forms"]["answered"] == 1


def test_it_is_asked_again_as_often_as_the_flow_says_and_then_left(
        monkeypatch):
    marked = one_question(monkeypatch)
    stand = Stand({"name": 5}, {"name": 6}, {"name": 7}, follow_ups=2)
    came = runner.make_chooser(PROFILE)(REPORT, SCENARIOS, stand)
    assert len(stand.asked) == 3 and marked == []
    assert came["name_forms"] == {"asked": 1, "answered": 0}
    # no follow-up at all: one request, nothing marked
    marked = one_question(monkeypatch)
    stand = Stand({"name": 5}, follow_ups=0)
    runner.make_chooser(PROFILE)(REPORT, SCENARIOS, stand)
    assert len(stand.asked) == 1 and marked == []


def test_a_question_nobody_answered_marks_nothing(monkeypatch):
    for reply in (None, "cut_off"):
        marked = one_question(monkeypatch)
        stand = Stand(reply)
        came = runner.make_chooser(PROFILE)(REPORT, SCENARIOS, stand)
        # no reply is not asked again: its request already was, as often
        # as the run asks one
        assert len(stand.asked) == 1 and marked == []
        assert came["name_forms"] == {"asked": 1, "answered": 0}


# -- 4. where the steps stand -------------------------------------------------

def test_the_reading_leaves_these_steps_to_the_run():
    reader = reader_of(Model(), spec=SCENARIOS)
    kinds = [rules.step_kind(node) for node in reader.engine.tree
             if isinstance(node, dict) and "box" in node]
    assert kinds.count("choose") == 4
    assert not [node for node in reader.engine.reading
                if "box" in node and rules.step_kind(node) == "choose"]


def test_the_steps_stand_after_the_catalogue_and_before_the_writing():
    tree = copy.deepcopy(flow_map.tree_of(PROFILE))
    assert flow_map.problems(tree, profile=PROFILE) == []
    top = [node.get("id") for node in tree if isinstance(node, dict)]
    assert top.index("catalogue") < top.index("name_forms") \
        < top.index("same_names") < top.index("write")
    # the failures by construction: one of them after the writing, and one
    # before the catalogue
    late = [node for node in tree if node.get("id") != "name_forms"] + [
        node for node in tree if node.get("id") == "name_forms"]
    assert any("write stands at the end" in one["message"]
               or "stand before write" in one["message"]
               for one in flow_map.problems(late, profile=PROFILE))
    early = copy.deepcopy(tree)
    step = early.pop(top.index("name_forms"))
    early.insert(top.index("compute"), step)
    assert any("stand in this order" in one["message"]
               for one in flow_map.problems(early, profile=PROFILE))


# -- 5. the prompt of a preset ------------------------------------------------

def test_a_preset_names_its_prompt_and_a_steps_own_goes_before_it():
    step = {"id": "x", "box": "ask", "preset": "name_forms"}
    assert general.parts_of(step)["prompt"] == "extraction/name_forms"
    assert general.parts_of({**step, "set": {"prompt": "extraction/other"}}
                            )["prompt"] == "extraction/other"
    # a preset that names none asks with the prompt of its kind of request
    assert general.parts_of({"id": "y", "box": "ask", "preset": "names"}
                            )["prompt"] == "extraction/names"


# -- 6. the numbers of an answer ----------------------------------------------

def test_the_numbers_of_an_answer_are_numbers_its_question_showed():
    assert choices.numbers(2, 3) == [2]
    assert choices.numbers([3, 1], 3) == [3, 1]
    assert choices.numbers("2", 3) == [2]
    assert choices.numbers(0, 3, least=0) == [0]
    # the failures by construction
    assert choices.numbers(4, 3) is None
    assert choices.numbers(0, 3) is None
    assert choices.numbers([1, 1], 3) is None
    assert choices.numbers(True, 3) is None
    assert choices.numbers("two", 3) is None
    assert choices.numbers(None, 3) is None
    assert choices.numbers(2.5, 3) is None
