"""
test_editor_prompt_requests.py: a recorded request belongs to the prompt of the
step that asked it, the request log filters by step, and Try sends what the
rule allows, what the person chose, and stops between requests (owner
decision 2026-11-27, "Bau alles wie vorgeschlagen", points 7 and 14 of the
review of the editor).

The promises, each in one sentence:

1. A recorded request belongs to the prompt of the step its trace names
   (`step`, else `box`), whatever its kind, so that every prompt a step of
   the drawings names has its requests, AND a request of a kind the run asks
   by a prompt of its own keeps that prompt although another step asked it.
2. The instruction of such a request is put together again from its
   prompt: the files on disk give the record character for character AND an
   edit of the prompt changes it, for the questions of a step's own, for
   the second reading, the check of a node and the calculation.
3. The request log filters by the step that asked: the step id keeps its
   requests only AND the steps listed carry the name the flow gives them and
   how many requests each asked AND a field has the name its spec gives.
4. One click on Try sends at most what the rule `try_requests_most` says
   (3 by the decision of 2026-11-10) AND a try stops between two requests
   once it is told to, and the requests not sent say so.

Each part has a case that breaks it by construction.

Author: Felix Vossel
"""
from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest

from docpipe import prompts as prompt_files
from docpipe import rules
from docpipe.editor import prompts, trying
from docpipe.editor import requests as recorded
from docpipe.extraction import addressed, blocks, forms, general, runner, thread
from docpipe.extraction import compute as computing
from docpipe.extraction import flow as flow_map
from docpipe.profile import load_profile

KWP = load_profile("kwp")
SCENARIOS = load_profile("scenarios")
CHOOSE_STEPS = ("name_forms", "same_names", "region_place", "description")


def read(path) -> bytes:
    with open(path, "rb") as handle:
        return handle.read()


def node_of(profile, ident: str) -> dict:
    return next(node for node, _ in flow_map.walk(flow_map.load(profile).tree)
                if node.get("id") == ident)


def event(kind: str, system: str, payload: dict, **noted) -> dict:
    """A request as a trace holds it."""
    return {"t": f"{kind}_ask", "doc": 7, "attempt": 1, **noted,
            "input": {"model": "m", "temperature": 0, "max_tokens": 256,
                      "response_format": None, "extra_body": None,
                      "messages": [
                          {"role": "system", "content": system},
                          {"role": "user", "content": json.dumps(
                              payload, ensure_ascii=False, indent=1)}]},
            "output": {"content": '{"name": 1, "short": 0}',
                       "finish": "stop"}}


def trace_of(*events) -> recorded.Trace:
    return recorded.Trace("doc7.trace.jsonl.gz", list(events))


def view(trace, index: int, edits=None, profile=SCENARIOS) -> dict:
    return prompts.preview(profile, trace.requests[index], trace.sent(index),
                           edits or {}, read)


def edited(prompt_id: str, profile, change) -> str:
    raw = prompts.on_disk(profile, prompt_id, read)["raw"]
    out = change(raw)
    assert out != raw
    return out


# -- 1. the prompt of the step that asked --------------------------------------

@pytest.mark.parametrize("profile", [KWP, SCENARIOS])
def test_every_prompt_a_step_names_has_the_requests_of_that_step(profile):
    owners = prompts.owners_of(profile)
    asking = prompts.steps_asking(profile)
    assert asking
    for prompt_id, steps in asking.items():
        for step in steps:
            if step["flow"]:                    # the main drawing
                continue
            # a kind nobody lists: the step alone says whose it is
            request = {"kind": "never_listed", "box": step["id"]}
            assert prompts.concerns(prompt_id, request, owners), (
                prompt_id, step["id"])
    # by construction: asked of nobody's step, or without the steps known,
    # the request belongs to no prompt
    some_prompt, (some_step, *_) = next(iter(asking.items()))
    request = {"kind": "never_listed", "box": some_step["id"]}
    assert not prompts.concerns(some_prompt, request)
    assert not prompts.concerns(some_prompt, {"kind": "never_listed",
                                              "box": "no_such_step"}, owners)


def test_the_four_choose_steps_each_have_their_own_prompt():
    owners = prompts.owners_of(SCENARIOS)
    for step in CHOOSE_STEPS:
        request = {"kind": "choose", "step": step, "box": step}
        assert prompts.prompt_of(request, owners) == f"extraction/{step}"
        # asked again, it is the same step's
        again = {"kind": "follow", "asked": "choose", "step": step}
        assert prompts.prompt_of(again, owners) == f"extraction/{step}"
    # by construction: the kind "choose" alone names no prompt
    assert prompts.prompt_of({"kind": "choose"}, owners) is None
    assert prompts.prompt_of({"kind": "choose", "step": "name_forms"}) is None


def test_a_kind_the_run_asks_by_its_own_prompt_keeps_it():
    owners = prompts.owners_of(SCENARIOS)
    find_step = next(step["id"] for step in
                     prompts.steps_asking(SCENARIOS)["extraction/find"])
    # an entry of a list is asked from the step of a find: its box is that
    # step's, its prompt is the list's
    request = {"kind": "list", "box": find_step}
    assert prompts.prompt_of(request, owners) == "extraction/list"
    assert not prompts.concerns("extraction/find", request, owners)
    # by construction: mapped by the step alone it would be the find's
    assert owners.prompt(request) == "extraction/find"


@pytest.mark.parametrize("kind, prompt_id", [
    ("review", "extraction/review"), ("node_check", "extraction/node_check")])
def test_a_request_with_no_step_noted_goes_to_the_step_that_sends_its_kind(
        kind, prompt_id):
    owners = prompts.owners_of(SCENARIOS)
    assert prompts.prompt_of({"kind": kind}, owners) == prompt_id
    assert owners.step({"kind": kind}) in owners.labels
    # by construction: a kind no step of the drawings sends
    assert prompts.prompt_of({"kind": "no_step_sends_this"}, owners) is None


# -- 2. the instruction put together again -------------------------------------

def choose_record(monkeypatch, step: str = "name_forms") -> recorded.Trace:
    """A question of the step *step* as the run sends it, to a stand-in
    model, and the trace that holds it."""
    sent: list = []

    def create(**request):
        sent.append(request)
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(
            finish_reason="stop", message=SimpleNamespace(
                content='{"name": 1, "short": 2}'))])
    client = SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(runner, "_client", lambda: client)
    monkeypatch.setattr(runner.trace, "event", lambda *a, **k: None)
    asks = runner.make_asks(SCENARIOS)
    node = node_of(SCENARIOS, step)
    parts = general.parts_of(node)
    payload = {"forms": [
        {"number": 1, "form": "Reference scenario (REF)", "line": "3 REF"},
        {"number": 2, "form": "REF", "line": "5 In REF, demand falls."}]}
    shape, example = forms.of(parts["reply"], None, size=2)
    example = addressed.shown_example(example)
    asks.own(parts["prompt"], payload, 7, shape=shape, example=example,
             kind="choose", step=step)
    assert len(sent) == 1
    return trace_of({
        "t": "choose_ask", "doc": 7, "attempt": 1, "step": step,
        "input": sent[0], "output": {"content": '{"name": 1, "short": 2}',
                                     "finish": "stop"}})


def test_a_question_of_a_steps_own_is_put_together_from_its_prompt(
        monkeypatch):
    record = choose_record(monkeypatch)
    got = view(record, 0)
    assert got["prompt"] == "extraction/name_forms" and got["why"] is None
    assert got["same_as_recorded"] is True and got["changed"] is False
    assert got["edit"]["system"] == record.requests[0]["system"]
    # an edit changes it
    edits = {"extraction/name_forms": edited(
        "extraction/name_forms", SCENARIOS,
        lambda raw: raw.replace("Say which", "Tell which", 1))}
    changed = view(record, 0, edits)
    assert changed["changed"] is True
    assert "Tell which" in changed["edit"]["system"]
    assert "Say which" in changed["file"]["system"]
    # by construction: a record sent with other words is not what the files
    # give, and the preview says so
    other = json.loads(json.dumps(record.sent(0)))
    other["messages"][0]["content"] = other["messages"][0]["content"].replace(
        "Say which", "Name which", 1)
    shown = prompts.preview(SCENARIOS, record.requests[0], other, {}, read)
    assert shown["same_as_recorded"] is False


def test_the_places_of_a_step_own_prompt_are_taken_from_the_record():
    """A place of the prompt the run fills with an input of the message
    (`general.in_prompt`) is read back as what the record shows there."""
    two_lines = "A" + chr(10) + "B"
    record = "Take " + two_lines + ' and {"a":1}'
    how, filled = prompts._places("Take {{forms.first}} and {{example}}",
                                  record, general=True)
    assert how == "record"
    assert filled == {"forms.first": two_lines, "example": '{"a":1}'}
    # by construction: without `general` a place holds one line only and a
    # dotted name is no place, so the same record is not read
    assert prompts._places("Take {{forms}} and {{example}}", record)[0] is None


def test_the_second_reading_and_the_node_check_are_previewed_as_loaded():
    for kind in ("review", "node_check"):
        prompt_id = f"extraction/{kind}"
        loaded = prompt_files.load(prompt_id, SCENARIOS)
        payload = {"row": {"value": "World"}}
        record = trace_of(event(kind, loaded.text, payload))
        got = view(record, 0)
        assert got["prompt"] == prompt_id and got["why"] is None, got["why"]
        assert got["same_as_recorded"] is True and got["changed"] is False
        edits = {prompt_id: edited(
            prompt_id, SCENARIOS,
            lambda raw: raw.replace("You read", "You study", 1))}
        changed = view(record, 0, edits)
        assert changed["changed"] is True
        assert changed["edit"]["system"].startswith("You study")
        # by construction: a record of another wording is not the files'
        old = trace_of(event(kind, loaded.text.replace("You read", "You see",
                                                       1), payload))
        assert view(old, 0)["same_as_recorded"] is False


def test_the_calculation_is_previewed_with_the_words_of_its_follow_ups():
    prompt_id = "extraction/compute"
    loaded = prompt_files.load(prompt_id, KWP)
    payload = {"question": {"label": "share"}, "more": []}
    system = thread.cut(loaded, follows=computing.FOLLOWS).system(
        payload).text
    record = trace_of(event("compute", system, payload, box="compute"))
    got = view(record, 0, profile=KWP)
    assert got["prompt"] == prompt_id and got["why"] is None, got["why"]
    assert got["same_as_recorded"] is True
    # an edit that takes the words of a follow-up away is refused as the run
    # refuses it: the preview says why and shows nothing made up
    cut = prompts.segments(prompts.on_disk(KWP, prompt_id, read)["raw"])
    cut["parts"] = [p for p in cut["parts"] if p["kind"] != "follow-up"]
    broken = view(record, 0, {prompt_id: prompts.joined(cut)}, profile=KWP)
    assert broken["why"] and broken["edit"] is None


# -- 3. the request log by step ------------------------------------------------

def test_the_request_log_filters_by_the_step_that_asked(monkeypatch):
    owners = prompts.owners_of(SCENARIOS)
    record = choose_record(monkeypatch)
    other = event("choose", "x", {"forms": []}, step="same_names")
    log = trace_of(record.events[0], other, event("review", "x", {}))
    every = log.requests
    scope = list(range(len(every)))

    def kept(step):
        return [i for i in scope if recorded.keep(
            every[i], steps=[step], asking=owners)]
    assert kept("name_forms") == [0] and kept("same_names") == [1]
    assert kept(owners.step({"kind": "review"})) == [2]
    assert kept("no_such_step") == []
    # by construction: the filter without the steps known keeps nothing
    assert [i for i in scope if recorded.keep(
        every[i], steps=["name_forms"])] == []
    assert len([i for i in scope if recorded.keep(every[i])]) == 3


def test_the_steps_listed_carry_the_flows_name_and_their_counts(monkeypatch):
    owners = prompts.owners_of(SCENARIOS)
    record = choose_record(monkeypatch)
    again = event("choose", "x", {"forms": []}, step="name_forms")
    log = trace_of(record.events[0], again, event("review", "x", {}))
    rows = recorded.steps_of(log.requests, range(3), owners)
    by_id = {row["id"]: row for row in rows}
    assert by_id["name_forms"]["n"] == 2
    assert by_id["name_forms"]["kinds"] == ["choose"]
    assert by_id["name_forms"]["label"] == blocks.box_of(
        node_of(SCENARIOS, "name_forms")).label
    assert sum(row["n"] for row in rows) == 3
    # by construction: a request no step is known to have asked is no row
    assert recorded.steps_of(log.requests, range(3), prompts.Owners(
        {}, {}, {})) == []


def test_a_field_has_the_name_its_spec_gives_it():
    spec = {"parameters": [{"uri": "a", "label": "Energy use"},
                           {"uri": "b"}, {"uri": "c", "label": ""}]}
    assert recorded.field_names(spec) == {"a": "Energy use"}
    assert recorded.field_names(None) == {}


# -- 4. what Try sends ----------------------------------------------------------

READY = {"configured": True, "why": None, "base_url": "http://m.invalid/v1",
         "api_key": "k", "model": "stand-in", "host": "m.invalid"}


def stand_in(calls: list, after=None):
    def create(**request):
        calls.append(request)
        if after is not None:
            after(len(calls))
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(
            finish_reason="stop", message=SimpleNamespace(
                content='{"name": 1, "short": 2}'))])
    return SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=create)))


def four_requests(monkeypatch) -> recorded.Trace:
    record = choose_record(monkeypatch)
    return trace_of(*(record.events * 4))


def test_one_click_sends_at_most_what_the_rule_allows(monkeypatch):
    log = four_requests(monkeypatch)
    assert rules.load(KWP)["try_requests_most"] == 3
    assert trying.limit_of(SCENARIOS) == 3
    assert rules.BY_NAME["try_requests_most"].decided == "2026-11-10"
    calls: list = []

    def run(indexes):
        return trying.run(SCENARIOS, log, indexes, {}, read, config=READY,
                          make_client=lambda config: stand_in(calls))
    with pytest.raises(trying.Refused, match="3 requests at most"):
        run([0, 1, 2, 3])
    assert calls == []
    # the rule raised: four are sent; invalid, the default holds
    monkeypatch.setattr(trying.rules, "load",
                        lambda profile=None: {"try_requests_most": 4})
    assert trying.limit_of(SCENARIOS) == 4
    assert run([0, 1, 2, 3])["counts"]["sent"] == 4
    with pytest.raises(trying.Refused, match="4 requests at most"):
        run([0, 1, 2, 3, 0])
    monkeypatch.setattr(trying.rules, "load",
                        lambda profile=None: {"try_requests_most": "many"})
    assert trying.limit_of(SCENARIOS) == trying.LIMIT == 3


def test_a_step_own_question_is_tried_and_sent_as_recorded(monkeypatch):
    log = four_requests(monkeypatch)
    calls: list = []
    got = trying.run(SCENARIOS, log, [0], {}, read, config=READY,
                     make_client=lambda config: stand_in(calls))
    (row,) = got["results"]
    assert row["sent"] is True and row["why"] is None
    assert calls[0]["messages"] == log.sent(0)["messages"]
    assert got["counts"]["sent"] == 1 and got["counts"]["stopped"] == 0
    # its answer room and temperature are those of the step that asked it
    values = trying.values_of(SCENARIOS, log.requests[0], "choose")
    assert calls[0]["temperature"] == values["temperature"]
    # by construction: a request no step names is not put together, so it is
    # not sent
    nobody = {"kind": "never_listed", "answer": None}
    assert prompts.preview(SCENARIOS, nobody, {}, {}, read)["why"]


def test_a_try_stops_between_two_requests_when_told_to(monkeypatch):
    log = four_requests(monkeypatch)
    calls: list = []
    stopped = threading.Event()
    got = trying.run(
        SCENARIOS, log, [0, 1, 2], {}, read, config=READY,
        make_client=lambda config: stand_in(
            calls, after=lambda n: stopped.set() if n == 1 else None),
        stopped=stopped)
    assert len(calls) == 1 and got["counts"]["sent"] == 1
    assert got["counts"]["stopped"] == 2 and got["counts"]["named"] == 3
    left = got["results"][1:]
    assert all(row["sent"] is False and row["stopped"] is True
               and row["why"] == trying.STOPPED for row in left)
    # by construction: nobody told it to stop, and all three are sent
    calls.clear()
    full = trying.run(SCENARIOS, log, [0, 1, 2], {}, read, config=READY,
                      make_client=lambda config: stand_in(calls),
                      stopped=threading.Event())
    assert len(calls) == 3 and full["counts"]["stopped"] == 0


def test_the_page_stops_the_try_it_named():
    flag = trying.begin("one")
    assert trying.stop("two") is False and not flag.is_set()
    assert trying.stop("one") is True and flag.is_set()
    trying.end("one")
    assert trying.stop("one") is False


# -- the server's part ----------------------------------------------------------

def test_the_server_lists_the_steps_filters_by_step_and_stops_a_try(
        tmp_path, monkeypatch):
    import gzip
    from docpipe.editor import server
    record = choose_record(monkeypatch)
    other = event("choose", "x", {"forms": []}, step="same_names")
    folder = tmp_path / "harvest"
    folder.mkdir()
    with gzip.open(folder / "doc7.trace.jsonl.gz", "wt",
                   encoding="utf-8") as handle:
        handle.write("\n".join(json.dumps(one)
                               for one in (record.events[0], other)) + "\n")
    root = tmp_path / "repo"
    root.mkdir()
    app = server.App(SCENARIOS, folder, root)

    def get(**query):
        status, answer = app.call("GET", "/api/requests", query, None)
        assert status == 200, answer
        return answer
    mine = get(trace="doc7", prompt="extraction/name_forms")
    assert [row["index"] for row in mine["requests"]] == [0]
    assert mine["requests"][0]["step"] == "name_forms"
    assert [(row["id"], row["n"], row["kinds"]) for row in mine["steps"]] \
        == [("name_forms", 1, ["choose"])]
    assert mine["try_limit"] == 3 and mine["field_names"]
    assert get(trace="doc7", prompt="extraction/name_forms",
               step="name_forms")["matching"] == 1
    # by construction: the step of another prompt keeps none of these
    assert get(trace="doc7", prompt="extraction/name_forms",
               step="same_names")["matching"] == 0
    assert [row["id"] for row in get(
        trace="doc7", prompt="extraction/same_names")["steps"]] == [
        "same_names"]
    status, shown = app.call("POST", "/api/request/preview", {},
                             {"trace": "doc7", "index": 0, "edits": {}})
    assert status == 200 and shown["step"] == "name_forms"
    assert shown["preview"]["same_as_recorded"] is True
    # the page names a try and stops it
    flag = trying.begin("page-try")
    assert app.call("POST", "/api/request/try/stop", {},
                    {"run": "page-try"}) == (200, {"stopped": True})
    assert flag.is_set()
    trying.end("page-try")
    assert app.call("POST", "/api/request/try/stop", {},
                    {"run": "page-try"}) == (200, {"stopped": False})
    assert app.call("POST", "/api/request/try/stop", {}, {})[0] == 400
