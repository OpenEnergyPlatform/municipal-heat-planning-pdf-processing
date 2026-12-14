"""The request for the entry of a name answers with the number of an entry,
always, and the graph writes the scenarios of this publication only (owner
decision 2026-12-14, on the scenario harvest m9: read against a list that
held other names, 62 of 96 names of six publications were answered 0, which
the other list requests use for "no entry fits" and this one read as "names
no such thing"; 1,200 of the 2,185 scenarios of the graph were made by a
"new" for the words another value gave as its scenario, and 70 went by names
read as another work's alone).

Promises, one sentence each:
1. The list of a names request ends with an entry for a name not on the
   list yet AND one for words that name nothing of the list's kind, each
   under its number with what it means, AND the number of the first makes
   the name a new entry, AND the number of the second leaves it without an
   entry.
2. An answer that is no number of the list (0, the word "new", a number
   past its end) is asked again with its reason AND is taken for neither of
   the two entries.
3. The words a value gives for its scenario become no new entry: their list
   shows no entry for one, AND its entry for none is shown whatever the
   rule `name_may_be_none` says, AND with the rule
   `names_new_from_coordinates` on they may become one.
4. Words answered as a name are not asked again where a value gives the
   same words for its scenario.
5. The work of a value is answered by its number and the line that shows
   it: the form asks no words, AND the line is the quote and the wording of
   the work, AND an address that names no shown line is not taken.
6. The graph writes a scenario only where a name read as this publication's
   own names it: a name of another work is none, AND a name whose work
   stayed open is none, AND a row of another field goes to a scenario of
   this publication only, AND with the block's setting `own_work_only` off
   every named entry is one.
7. The questions asked once a publication is read speak of the scenarios of
   this publication only.
"""
import copy
from pathlib import Path
from types import SimpleNamespace

import pytest
from rdflib import Graph, URIRef

from docpipe import graphfile, rules
from docpipe.editor import flowtry
from docpipe.extraction import addressed, fields, forms
from docpipe.extraction import graph as program
from docpipe.profile import load_profile
from docpipe.extraction.addressed import Counts, Names, say
from docpipe.extraction.pipeline import Source
from profiles.scenarios import choices, kg

from test_addressed import (SCENARIOS, Model, coordinate_answers,
                            listed_names, named_new, new_entry, none_entry,
                            plan_of, read_works, reader_of, work_label)
from conftest import empty_db
from test_graph_from_shapes import make_serializer, own

PROFILE = load_profile("scenarios")
LABEL = URIRef("http://www.w3.org/2000/01/rdf-schema#label")
TEXT = Source("section", 4, "The Central scenario reaches net zero.",
              {"document_id": 7, "page": 2})


@pytest.fixture(autouse=True)
def fresh():
    rules.reset()
    with rules.overlaid(find_again_below=0):
        yield
    rules.reset()


def scenario_plan(*listed):
    plan = plan_of(TEXT)
    plan.names["scenario"] = Names("scenario")
    for name in listed:
        plan.names["scenario"].add(name)
    return plan


def name_of(reply, *listed, words="Central", **kw):
    """(what `name_of` gives for *words* against a list that holds
    *listed*, the model, the plan)."""
    model = Model(names=reply) if reply is not None else Model()
    plan = scenario_plan(*listed)
    got = reader_of(model, spec=SCENARIOS).name_of(
        plan, "scenario", words, None, Counts(), **kw)
    return got, model, plan


def entries(plan) -> list:
    return [entry.label for entry in plan.names["scenario"].entries]


# -- 1. the two fixed entries ---------------------------------------------------

def test_the_list_ends_with_an_entry_for_a_new_name_and_one_for_none():
    _got, model, _plan = name_of(None, "Delayed")
    ((payload, noted),) = model.of("names")
    assert payload["list"] == [
        "1 Delayed",
        f"2 {say('name_new')} (means: {say('name_new_means')})",
        f"3 {say('name_none')} (means: {say('name_none_means')})"]
    assert noted["names"] == 3
    assert addressed.fixed_numbers(payload["list"]) == {
        addressed.NEW: 2, addressed.NONE: 3}
    # the form asks a number and nothing else
    shape, example = forms.name(SimpleNamespace())
    schema = shape["json_schema"]["schema"]
    assert schema["properties"]["entry"] == {"type": "integer"}
    assert example == {"entry": 1}
    # without the meanings (rule `names_meanings`) the entries stand bare
    with rules.overlaid(names_meanings=False):
        _got, model, _plan = name_of(None, "Delayed")
    ((payload, _noted),) = model.of("names")
    assert payload["list"][1:] == [f"2 {say('name_new')}",
                                   f"3 {say('name_none')}"]


def test_the_number_of_the_new_entry_makes_the_name_an_entry():
    got, _model, plan = name_of(lambda p, n: {"entry": new_entry(p)},
                                "Delayed")
    assert got == [("Central", 2)]
    assert entries(plan) == ["Delayed", "Central"]
    # the failure by construction: the number of a name is that name
    got, _model, plan = name_of(lambda p, n: {"entry": 1}, "Delayed")
    assert got == [("Delayed", 1)] and entries(plan) == ["Delayed"]


def test_the_number_of_the_none_entry_leaves_the_name_without_an_entry():
    got, model, plan = name_of(lambda p, n: {"entry": none_entry(p)},
                               "Delayed", words="Source: JRC.")
    assert got == [] and entries(plan) == ["Delayed"]
    assert not model.of("follow")
    # among several, the entry of none adds nothing to the names beside it
    got, _model, _plan = name_of(
        lambda p, n: {"entry": [1, none_entry(p)]}, "Delayed", group=True)
    assert got == [("Delayed", 1)]


# -- 2. an answer that is no number of the list ---------------------------------

@pytest.mark.parametrize("given", [0, "new", 9, "none", None, True])
def test_an_answer_off_the_list_is_asked_again_and_is_neither_entry(given):
    got, model, plan = name_of(lambda p, n: {"entry": given}, "Delayed")
    assert got is None
    assert entries(plan) == ["Delayed"]
    payload, _noted = model.of("follow")[0]
    assert payload["what"] == [say("name_not_listed", given=given)]


def test_an_answer_asked_again_is_taken_where_it_names_an_entry_then():
    # the failure by construction: every answer is 0, and none is taken
    got, model, plan = name_of(lambda p, n: {"entry": 0}, "Delayed")
    assert got is None
    # asked again, an answer that names the entry of a new name is taken
    model = Model(names=lambda p, n: {"entry": 0},
                  follow=lambda p, n: {"entry": new_entry(p)})
    plan = scenario_plan("Delayed")
    got = reader_of(model, spec=SCENARIOS).name_of(
        plan, "scenario", "Central", None, Counts())
    assert got == [("Central", 2)] and len(model.of("follow")) == 1


# -- 3. the words a value gives for its scenario --------------------------------

def scenario_of_a_year(names_reply, **way):
    """(the year rows read, the model, the plan) of a year whose line names
    its scenario as "the Rapid case", against a list that holds
    "Delayed"."""
    year = SCENARIOS.by_uri["scenario_year"]
    text = Source("section", 4, "In the Rapid case emissions end in 2050.",
                  {"document_id": 7, "page": 2})
    model = Model(
        find=lambda p, n: {"found": [{"at": "1", "words": "2050"}]}
        if n.get("parameter") == year.uri else {"found": []},
        coord=coordinate_answers(
            year_kind={"at": "1", "words": "end in"},
            scenario={"at": "1", "words": "Rapid"}),
        list=lambda p, n: {"entry": next(
            i for i, line in enumerate(p["list"], start=1)
            if "scenario year" in line)},
        names=names_reply)
    plan = plan_of(text)
    reader = reader_of(model, spec=SCENARIOS)
    reader.lists_of(plan)
    plan.names["scenario"].add("Delayed")
    with rules.overlaid(**way):
        reads = reader(plan, [year])
    return [c for r in reads for c in r.claims], model, plan


def asked_for_the_scenario(model) -> list:
    year = SCENARIOS.by_uri["scenario_year"].uri
    return [(p, n) for p, n in model.of("names")
            if n.get("kind") == "scenario" and n.get("parameter") == year]


def test_the_words_of_a_value_s_scenario_become_no_new_entry():
    rows, model, plan = scenario_of_a_year(named_new)
    ((payload, _noted),) = asked_for_the_scenario(model)
    fixed = addressed.fixed_numbers(payload["list"])
    assert addressed.NEW not in fixed
    # its entry for none says that the words name none of the entries
    assert payload["list"][fixed[addressed.NONE] - 1].endswith(
        f"{say('name_none_closed')} "
        f"(means: {say('name_none_means_closed')})")
    assert entries(plan) == ["Delayed"]
    (row,) = rows
    assert row["scenario_state"] == fields.READ
    assert row["scenario_raw"] == "Rapid" and row["scenario_means"] == []
    assert kg.scenario_names({"parameter": "scenario_year", **row}) == []


def test_the_entry_for_none_is_shown_there_whatever_the_rule_says():
    _rows, model, _plan = scenario_of_a_year(named_new,
                                             name_may_be_none=False)
    ((payload, noted),) = asked_for_the_scenario(model)
    assert set(addressed.fixed_numbers(payload["list"])) == {addressed.NONE}
    # the rule's second way is a list without that entry, which this is not
    assert "second_way" not in noted


def test_with_the_rule_on_the_words_of_a_value_s_scenario_may_be_new():
    # the failure by construction
    rows, model, plan = scenario_of_a_year(
        named_new, names_new_from_coordinates=True)
    ((payload, _noted),) = asked_for_the_scenario(model)
    assert addressed.NEW in addressed.fixed_numbers(payload["list"])
    assert entries(plan) == ["Delayed", "Rapid"]
    (row,) = rows
    assert row["scenario_means"] == ["Rapid"]


def test_a_value_s_scenario_takes_an_entry_the_list_holds():
    rows, _model, plan = scenario_of_a_year(
        lambda p, n: {"entry": [next(
            i for i, line in enumerate(p["list"], start=1)
            if line.split(" ", 1)[1].startswith("this publication: Delayed")
            or line.split(" ", 1)[1].startswith("Delayed"))]})
    (row,) = rows
    assert row["scenario_means"] == ["Delayed"]
    assert entries(plan) == ["Delayed"]


# -- 4. the same words, asked once ---------------------------------------------

def test_words_answered_as_a_name_are_not_asked_again_for_a_value():
    model = Model()
    plan = scenario_plan("Delayed")
    reader = reader_of(model, spec=SCENARIOS)
    first = reader.name_of(plan, "scenario", "Central", None, Counts())
    again = reader.name_of(plan, "scenario", "Central", None, Counts(),
                           new=False)
    assert first == again == [("Central", 2)]
    assert len(model.of("names")) == 1
    # the failure by construction: asked first where they may become no new
    # entry, the words are asked again as a name, and become one then
    model = Model()
    plan = scenario_plan("Delayed")
    reader = reader_of(model, spec=SCENARIOS)
    assert reader.name_of(plan, "scenario", "Central", None, Counts(),
                          new=False) == []
    assert reader.name_of(plan, "scenario", "Central", None,
                          Counts()) == [("Central", 2)]
    assert len(model.of("names")) == 2


# -- 5. the work of a value ----------------------------------------------------

def test_the_work_of_a_value_is_its_number_and_the_line_that_shows_it():
    shape, example = forms.work_choice(SimpleNamespace(
        shown=addressed.Shown()))
    schema = shape["json_schema"]["schema"]
    assert sorted(schema["properties"]) == ["at", "entry"]
    assert sorted(example) == ["at", "entry"]
    names, _model, _reads = read_works({"entry": 3, "at": "1"})
    delayed = names["Delayed"]
    assert delayed["work_state"] == fields.READ
    assert delayed["work"] == work_label(addressed.ANOTHER_WORK)
    assert delayed["work_means"] == ["IEA 2020"]
    line = "The Delayed case reaches net zero in 2060."
    assert delayed["work_quote"] == line and delayed["work_raw"] == line


def test_a_work_whose_address_names_no_shown_line_is_not_taken():
    # the failure by construction
    names, model, _reads = read_works({"entry": 3, "at": "99"})
    assert names["Delayed"].get("work_state") != fields.READ
    assert not names["Delayed"].get("work_means")
    assert [n for _, n in model.of("follow")
            if n.get("coordinate") == "work"]


# -- 6. the scenarios the graph writes -------------------------------------------

THIS = {"work": addressed.THIS_PUBLICATION, "work_state": fields.READ}
OTHER = {"work": addressed.ANOTHER_WORK, "work_state": fields.READ}
OPEN = {"work_state": fields.SAID_UNSTATED}
TITLE = {"parameter": "publication_title", "value": "A Study",
         "quote": "A Study"}


def name(value, work, means=None) -> dict:
    return {"parameter": "scenario_label", "value": value,
            "quote": f"the {value} scenario",
            "value_means": [means or value], **work}


def year(value, scenario) -> dict:
    return {"parameter": "scenario_year", "value": value,
            "quote": f"{scenario} runs to {value}", "scenario": scenario,
            "scenario_state": fields.READ, "scenario_raw": scenario,
            "scenario_means": [scenario]}


def scenarios_written(rows, **settings) -> dict:
    """{label: the node} of the scenarios the graph writes for *rows*, with
    *settings* laid over those of the block that names the scenarios."""
    rows = own([dict(TITLE)] + [dict(row) for row in rows])
    if settings:
        drawn = copy.deepcopy(graphfile.load(PROFILE).map)
        box = next(b for b in drawn["boxes"] if b["id"] == "scenario")
        box["names"]["settings"].update(settings)
        text = program.make_serializer(
            PROFILE, empty_db(), drawing=program.Drawing(drawn))("doc", rows)
    else:
        text = make_serializer(Path("no-such.db"))("doc", rows)
    if text is None:
        return {}
    graph = Graph().parse(data=text, format="turtle")
    return {str(label): node for node, label in graph.subject_objects(LABEL)
            if "/scenario/" in str(node)}


def test_a_name_read_as_this_publication_s_own_is_a_scenario():
    rows = [name("Symphony", THIS), name("Modern Jazz", OTHER),
            name("Hard Rock", OPEN)]
    assert kg.own_scenarios(rows, SCENARIOS) == {"symphony"}
    assert sorted(scenarios_written(rows)) == ["Symphony"]


def test_a_name_of_another_work_or_of_an_open_work_is_no_scenario():
    assert scenarios_written([name("Modern Jazz", OTHER)]) == {}
    assert scenarios_written([name("Hard Rock", OPEN)]) == {}
    unbacked = {"work": addressed.THIS_PUBLICATION,
                "work_state": fields.UNBACKED}
    assert scenarios_written([name("Hard Rock", unbacked)]) == {}
    # the failure by construction: read as this publication's, it is one
    assert sorted(scenarios_written([name("Hard Rock", THIS)])) == [
        "Hard Rock"]


def test_an_entry_two_works_name_is_a_scenario_by_this_publication_s_name():
    rows = [name("Symphony", OTHER), name("Symphony 1.5C", THIS,
                                          means="Symphony")]
    assert kg.own_scenarios(rows, SCENARIOS) == {"symphony"}
    assert len(scenarios_written(rows)) == 1


def test_a_row_of_another_field_goes_to_a_scenario_of_this_publication():
    rows = [name("Symphony", THIS), name("Modern Jazz", OTHER),
            year(2060, "Symphony"), year(2040, "Modern Jazz"),
            year(2030, "all scenarios of the study")]
    own = kg.own_scenarios(rows, SCENARIOS)
    assert [kg.scenario_names(row, own=own) for row in rows[2:]] == [
        ["Symphony"], [], []]
    assert sorted(scenarios_written(rows)) == ["Symphony"]


def test_with_the_setting_off_every_named_entry_is_a_scenario():
    # the failure by construction
    rows = [name("Symphony", THIS), name("Modern Jazz", OTHER),
            year(2030, "all scenarios of the study")]
    assert sorted(scenarios_written(rows, own_work_only=False)) == [
        "Modern Jazz", "Symphony", "all scenarios of the study"]


def test_a_name_counts_by_its_key_or_by_its_label_in_the_run():
    label = work_label(addressed.THIS_PUBLICATION)
    assert label != addressed.THIS_PUBLICATION
    row = {**name("Symphony", {}), "work": label, "work_state": fields.READ}
    assert kg.own_scenarios([row], SCENARIOS) == {"symphony"}
    # the failure by construction: the label of the other entry is none
    row["work"] = work_label(addressed.ANOTHER_WORK)
    assert kg.own_scenarios([row], SCENARIOS) == set()


# -- 7. the questions asked once a publication is read ---------------------------

def report(*rows) -> SimpleNamespace:
    return SimpleNamespace(tuples=[dict(row) for row in rows], document_id=7)


def test_a_question_about_the_forms_of_a_name_is_asked_for_own_scenarios():
    def forms_of(work) -> list:
        held = report(name("REF", work, means="Reference"),
                      name("Reference scenario (REF)", work,
                           means="Reference"))
        return [one.noted["value"]
                for one in choices.name_forms(held, SCENARIOS)]
    assert forms_of(THIS) == ["Reference"]
    # the failure by construction: the forms of another work's scenario
    assert forms_of(OTHER) == []


def test_a_question_about_the_description_is_asked_for_own_scenarios():
    def described(scenario) -> list:
        def sentence(text):
            return {"parameter": "scenario_abstract", "value": text,
                    "quote": text, "scenario": scenario,
                    "scenario_quote": f"the {scenario} scenario",
                    "scenario_state": fields.READ,
                    "scenario_means": [scenario]}
        held = report(name("Symphony", THIS), name("Modern Jazz", OTHER),
                      sentence("It assumes strong policy."),
                      sentence("It assumes weak markets."))
        return [one.shown["scenario"]
                for one in choices.description(held, SCENARIOS)]
    assert described("Symphony") == ["Symphony"]
    # the failure by construction: the sentences of another work's scenario
    assert described("Modern Jazz") == []


# -- the dry run answers by the list -------------------------------------------

def test_the_dry_run_answers_a_name_by_the_fixed_entries_of_its_list():
    listed = ["1 Delayed", f"2 {say('name_new')} (means: x)",
              f"3 {say('name_none')} (means: y)"]
    shape, _example = forms.name(SimpleNamespace())
    assert flowtry.answer("names", {"list": listed}, shape,
                          "first") == {"entry": 2}
    assert flowtry.answer("names", {"list": listed}, shape,
                          "nothing") == {"entry": 3}
    several, _example = forms.name(SimpleNamespace(), several=True)
    assert flowtry.answer("names", {"list": listed}, several,
                          "first") == {"entry": [2]}
    # a list without the entry of a new name: its entry for none
    assert flowtry.answer("names", {"list": listed[:1] + [
        f"2 {say('name_none_closed')} (means: y)"]}, shape,
        "first") == {"entry": 2}
    # the failure by construction: every such answer is a number of its list
    assert addressed.Reader._name_picks(
        {"entry": 0}, 3, addressed.fixed_numbers(listed)) is None
