"""What a run used to hold fixed in code and now holds as settings (owner
request 2026-11-27, review of the editor, point 3: "Bau alles wie
vorgeschlagen"). Each default is today's value, so a run behaves as before
unless the setting is changed.

The promises, each part a test of its own with a case that breaks it by
construction:

1. The language of a document is the language of the rule `language_words`
   whose words its first texts have most of, AND "other" where two have as
   many or none has any, AND the condition about a document's language
   offers the languages of the table and "other", AND as many first texts
   are read as the rule `language_sample_texts` says.
2. Stage 3 reads the page layout from the rule `column_layout`, not from the
   profile, AND the profile has no such attribute and a copy of a profile
   writes none, AND each profile keeps the value it had.
3. A step that chooses among what was read reads the fields its setting
   `fields` names, its profile's own where it names none, AND asks its
   questions side by side or one after the other as its setting
   `questions_run` says, AND both settings default to what the steps did.
4. The conversations of the values are cleared only above the rule
   `conversation_kept_values` (0: never), AND a clearing is logged, traced
   and counted in the run's statistics.
5. The draft tool sends as many requests for one passage as the rule
   `ask_attempts` says.
"""
import copy
import json
import logging
import sys
from types import SimpleNamespace

import jsonschema
import pytest

from docpipe import newprofile, rules
from docpipe.extraction import (blocks, choices, conditions, flow as flow_map,
                                runner, schema, stats, trace)
from docpipe.extraction.engine import Engine, language_of
from docpipe.profile import Profile, load_profile
from profiles.scenarios import choices as asked

from test_addressed import SCENARIOS, Model, reader_of
from test_choices import PROFILE, REPORT, Stand

GERMAN = "Der Verbrauch der Stadt ist nicht mit dem Plan von 2019 zu " \
         "vergleichen und wird auch sinken."
ENGLISH = "The plan and the rest of this report is for the city and the " \
          "region."
DANISH = "Det er en plan og det er ikke en rapport for byen og for os."


@pytest.fixture(autouse=True)
def _scenario_rules(monkeypatch):
    monkeypatch.setenv("DOCPIPE_PROFILE", "scenarios")
    with rules.overlaid():
        rules.use(PROFILE)
        yield


# -- 1. the language of a document --------------------------------------------

def test_a_document_is_in_the_language_whose_words_it_has_most_of():
    assert language_of([GERMAN]) == "de"
    assert language_of([ENGLISH]) == "en"
    assert language_of(["1 2 3"]) == "other"
    # the failure by construction: a language the table does not know is
    # none of its languages
    assert language_of([DANISH]) in ("other", "en", "de")
    table = {**rules.get("language_words"),
             "da": ["det", "er", "en", "og", "ikke", "for", "byen", "os"]}
    with rules.overlaid(language_words=table):
        assert language_of([DANISH]) == "da"
        assert language_of([GERMAN]) == "de"
    assert language_of([DANISH]) != "da"


def test_two_languages_with_as_many_words_are_none():
    table = {"de": ["der", "plan"], "en": ["the", "city"]}
    with rules.overlaid(language_words=table):
        assert language_of(["der plan the city"]) == "other"      # 2 : 2
        assert language_of(["der plan the"]) == "de"              # 2 : 1
        assert language_of(["der the city"]) == "en"              # 1 : 2
        assert language_of(["nothing here"]) == "other"           # 0 : 0
    with rules.overlaid(language_words={"de": ["der"]}):
        assert language_of([GERMAN]) == "de"
        assert language_of([ENGLISH]) == "other"


def test_the_condition_offers_the_languages_of_the_table_and_other():
    language = conditions.SUBJECTS["document"].prop("language")
    assert conditions.choices_of(language) == ("de", "en", "other")
    row = {"all": [conditions.one("document", "language", "one_of", ["da"])]}
    assert conditions.problems(row, {"document"}) != []
    table = {**rules.get("language_words"), "da": ["og"]}
    with rules.overlaid(language_words=table):
        assert conditions.choices_of(language) == ("de", "en", "da", "other")
        assert conditions.problems(row, {"document"}) == []
        shown = next(p for s in conditions.catalogue()
                     if s["name"] == "document" for p in s["props"]
                     if p["name"] == "language")
        assert shown["choices"] == ["de", "en", "da", "other"]


def test_as_many_first_texts_are_read_as_the_rule_says():
    texts = [ENGLISH] + [GERMAN] * 3
    plan = SimpleNamespace(
        document_id=1, sources=[SimpleNamespace(text=text, provenance=None)
                                for text in texts])
    engine = SimpleNamespace(reader=SimpleNamespace(context=lambda _id: {}))
    assert rules.get("language_sample_texts") == 200
    assert Engine.about_document(engine, None, plan)["language"] == "de"
    with rules.overlaid(language_sample_texts=1):
        # only the first text counts now
        assert Engine.about_document(engine, None, plan)["language"] == "en"
    # the failure by construction: the first text alone is not the whole
    assert Engine.about_document(engine, None, plan)["language"] != "en"


# -- 2. the page layout of stage 3 --------------------------------------------

def test_stage_3_reads_the_layout_from_the_rule(monkeypatch, tmp_path):
    from docpipe.preprocessing import pipeline
    seen: list = []
    monkeypatch.setattr(pipeline, "run",
                        lambda **kwargs: seen.append(kwargs["column_layout"]))
    for layout in ("single", "double", "auto"):
        monkeypatch.setattr(sys, "argv", [
            "stage3", "--profile", "scenarios", "--rebuild-stage3",
            str(tmp_path)])
        with rules.overlaid(column_layout=layout):
            with pytest.raises(SystemExit):
                pipeline.main()
    assert seen == ["single", "double", "auto"]


def test_the_layout_is_a_rule_with_three_choices_and_the_profile_has_none():
    one = rules.BY_NAME["column_layout"]
    assert one.tab == "stages" and one.choices == ("auto", "single", "double")
    assert "rebuilt" in one.help
    assert rules.problem("column_layout", "triple") is not None
    assert rules.problem("column_layout", "single") is None
    # each profile keeps the value it had, "auto"
    for name in ("default", "kwp", "scenarios"):
        assert rules.load(load_profile(name))["column_layout"] == "auto", name
    # no attribute of the profile, none written for a copy
    assert not hasattr(Profile(name="x"), "column_layout")
    with pytest.raises(TypeError):
        Profile(name="x", column_layout="single")
    assert "column_layout" not in newprofile.COPY_PY
    assert "column_layout" not in newprofile._copy_py(
        "mine", load_profile("kwp"))


# -- 3. the steps that choose -------------------------------------------------

def tree_with(**values) -> list:
    """The flow of the profile with *values* set at the step of each name:
    {step: {key: value}}."""
    tree = copy.deepcopy(flow_map.tree_of(PROFILE))
    for node in tree:
        if isinstance(node, dict) and node.get("id") in values:
            node["set"] = dict(values[node["id"]])
    return tree


def nodes() -> dict:
    return {node["id"]: node for node, _ in runner.choose_steps(PROFILE)}


def test_the_steps_default_to_the_fields_and_the_order_they_had():
    got = nodes()
    assert {name: choices.fields_of(node) for name, node in got.items()} == {
        "name_forms": ("scenario_label",),
        "description": ("scenario_abstract",),
        "region_place": ("scenario_region",),
        "same_names": ("study_organisation", "study_funder")}
    for node in got.values():
        assert choices.setting_of(node, choices.ORDER, None) \
            == choices.SIDE_BY_SIDE
    # a step whose preset declares neither has the default given
    assert choices.setting_of({"box": "ask"}, choices.ORDER, "x") == "x"
    assert choices.fields_of({"box": "ask"}) is None


def test_a_step_reads_the_fields_its_setting_names(monkeypatch):
    seen: list = []

    def questions(report, spec, fields=None):
        seen.append(fields)
        return []
    monkeypatch.setitem(asked.QUESTIONS, "name_forms", questions)
    tree = tree_with(name_forms={"fields": "scenario_label, my_label,"})
    monkeypatch.setattr(flow_map, "tree_of", lambda profile=None: tree)
    runner.make_chooser(PROFILE)(REPORT, SCENARIOS, Stand())
    assert seen == [("scenario_label", "my_label")]
    # none named: the function is not told, it reads its own field
    seen.clear()
    tree = tree_with(name_forms={"fields": " , "})
    monkeypatch.setattr(flow_map, "tree_of", lambda profile=None: tree)
    runner.make_chooser(PROFILE)(REPORT, SCENARIOS, Stand())
    assert seen == [None]
    # a function that takes no fields is called as before
    monkeypatch.setitem(asked.QUESTIONS, "name_forms",
                        lambda report, spec: seen.append("old") or [])
    runner.make_chooser(PROFILE)(REPORT, SCENARIOS, Stand())
    assert seen[-1] == "old"


def named(field, value, means="Reference") -> dict:
    row = {"parameter": field, "value": value, "quote": value,
           "value_means": [means]}
    if field == "scenario_label":
        # a name read as this publication's own
        row.update(work="work:this_publication", work_state="read")
    if field != "scenario_label":
        # a value of another field belongs to a scenario by its coordinate
        row.update(scenario=means, scenario_quote=means,
                   scenario_means=[means])
    return row


def test_the_questions_are_made_from_the_fields_the_step_reads():
    held = SimpleNamespace(document_id=7, tuples=[
        named("scenario_label", "REF"),
        named("scenario_label", "Reference scenario (REF)"),
        named("my_label", "Ref"), named("my_label", "The reference")])
    own = asked.name_forms(held, SCENARIOS)
    assert [[f["form"] for f in q.shown["forms"]] for q in own] == [
        ["REF", "Reference scenario (REF)"]]
    other = asked.name_forms(held, SCENARIOS, fields=("my_label",))
    assert [[f["form"] for f in q.shown["forms"]] for q in other] == [
        ["Ref", "The reference"]]
    both = asked.name_forms(held, SCENARIOS,
                            fields=("scenario_label", "my_label"))
    assert [len(q.shown["forms"]) for q in both] == [4]
    # the failure by construction: a field no row has asks nothing
    assert asked.name_forms(held, SCENARIOS, fields=("nothing",)) == []


def test_a_step_asks_side_by_side_or_one_after_the_other(monkeypatch):
    marked: list = []
    questions = [choices.Question(
        shown={"forms": [{"number": 1, "form": "A"}]},
        read=lambda reply: reply.get("name"), take=marked.append,
        options={"size": 2}, noted={"value": str(n)}) for n in range(3)]
    monkeypatch.setitem(asked.QUESTIONS, "name_forms",
                        lambda report, spec: list(questions))
    seen: list = []
    real = runner.run_each

    def run_each(jobs, run):
        jobs = list(jobs)
        if jobs:
            seen.append(len(jobs))
        return real(jobs, run)
    monkeypatch.setattr(runner, "run_each", run_each)
    runner.make_chooser(PROFILE)(REPORT, SCENARIOS, Stand(
        {"name": 1}, {"name": 2}, {"name": 1}))
    assert seen == [3]                       # today: side by side
    seen.clear()
    marked.clear()
    tree = tree_with(name_forms={"questions_run": choices.IN_ORDER})
    monkeypatch.setattr(flow_map, "tree_of", lambda profile=None: tree)
    stand = Stand({"name": 1}, {"name": 2}, {"name": 1})
    came = runner.make_chooser(PROFILE)(REPORT, SCENARIOS, stand)
    assert seen == []                        # not through run_each at all
    assert [sent.noted["value"] for sent in stand.asked] == ["0", "1", "2"]
    assert marked == [1, 2, 1]
    assert came["name_forms"] == {"asked": 3, "answered": 3}


def test_the_settings_are_declared_and_refuse_what_is_no_value():
    for name, node in nodes().items():
        box = blocks.box_of(node)
        keys = {setting.key: setting for setting in box.settings}
        assert {"fields", "questions_run"} <= set(keys), name
        fields, order = keys["fields"], keys["questions_run"]
        assert fields.default == asked.FIELDS[name]
        assert order.default == choices.SIDE_BY_SIDE
        assert flow_map._value_problem(box, order, "in_order", set()) is None
        assert flow_map._value_problem(box, order, "sideways", set())
        assert flow_map._value_problem(box, fields, "a, b", set()) is None
        assert flow_map._value_problem(box, fields, "  ", set())


# -- 4. the conversations of the values ---------------------------------------

def talker(events: list):
    return reader_of(Model(), spec=SCENARIOS, trace=lambda event, doc, **more:
                     events.append((event, doc, more)))


def talk(reader, value: str, document: int = 1):
    return reader._talk("coord", {"value": value, "coordinate": "year",
                                  "parameter": "p"}, document)


def test_the_conversations_are_cleared_only_above_the_rule(caplog):
    events: list = []
    reader = talker(events)
    with rules.overlaid(conversation="per_value",
                        conversation_kept_values=2):
        first, second = talk(reader, "a"), talk(reader, "b")
        assert talk(reader, "a") is first and talk(reader, "b") is second
        talk(reader, "c")
        assert events == []                 # three held: one more than kept
        with caplog.at_level(logging.WARNING):
            fourth = talk(reader, "d")      # one more asked: all cleared
        assert fourth == [] and list(reader._talks.copy()) == [(1, "p", "d")]
        assert talk(reader, "a") is not first
        (cleared,) = [e for e in events if e[0] == "conversations_cleared"]
        assert cleared[2] == {"values": 3}
        assert [r for r in caplog.records
                if "conversation_kept_values" in r.getMessage()]


def test_zero_keeps_every_conversation_and_the_standard_is_20000():
    assert rules.get("conversation_kept_values") == 20000
    events: list = []
    reader = talker(events)
    with rules.overlaid(conversation="per_value",
                        conversation_kept_values=0):
        kept = [talk(reader, str(n)) for n in range(30)]
        assert all(talk(reader, str(n)) is kept[n] for n in range(30))
        assert events == []
    # the failure by construction: a limit of 5 would have cleared them
    with rules.overlaid(conversation="per_value", conversation_kept_values=5):
        for n in range(30):
            talk(reader, str(n))
        assert events


def test_a_clearing_is_counted_in_the_run_statistics(tmp_path):
    event = {"t": "conversations_cleared", "doc": 3, "values": 20001}
    jsonschema.validate(event, schema.trace_schema())
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**event, "guessed": 1}, schema.trace_schema())
    for name, values in (("a", 20001), ("b", 20002)):
        (tmp_path / f"{name}{trace.PLAIN}").write_text(
            json.dumps({"t": "conversations_cleared", "values": values})
            + "\n", encoding="utf-8")
    got = stats.from_traces([tmp_path])["conversations_cleared"]
    assert got == {"clearings": 2, "values": 40003}
    empty = tmp_path / "none"
    empty.mkdir()
    assert stats.from_traces([empty])["conversations_cleared"] == {
        "clearings": 0, "values": 0}


# -- 5. the draft tool --------------------------------------------------------

def test_the_draft_tool_sends_as_many_requests_as_the_rule_says():
    from docpipe import prompts
    from docpipe.compile import cli
    parameter = {"uri": "p", "value_type": "float", "name": "p",
                 "description": "d"}

    def sent(**values) -> int:
        calls: list = []

        # A reply that is no object is asked again as the rule says; a
        # server that fails is asked again until it answers (owner decision
        # 2026-12-14), which `tests/test_patience.py` holds.
        def create(**request):
            calls.append(request)
            return SimpleNamespace(choices=[SimpleNamespace(
                message=SimpleNamespace(content="no object"),
                finish_reason="stop")], usage=None)
        client = SimpleNamespace(chat=SimpleNamespace(
            completions=SimpleNamespace(create=create)))
        with rules.overlaid(**values):
            cli.ask_for_example(client, prompts.load("extraction/example"),
                                parameter, "Der Wert 5 MWh.")
        return len(calls)
    assert rules.get("ask_attempts") == 2
    assert sent() == 2                            # today's two
    assert sent(ask_attempts=1) == 1
    assert sent(ask_attempts=4) == 4
