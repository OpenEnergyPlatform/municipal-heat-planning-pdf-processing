"""What a scenario paper is asked once it is read, and what the graph makes
of the answers (owner decisions 2026-11-25, on the OEKG's review of a bundle).

1. A scenario printed under several forms is asked once which form is its
   name and which its short name, AND one printed under one form is not
   asked, AND the graph writes the chosen forms as label and acronym, AND
   an answer that names a form the request did not show is none.
2. A scenario several sentences were read for is asked once which of them
   describes it, AND the graph writes the chosen sentence where the rule
   `pick_one_order` names `chosen`, AND a sentence chosen for one scenario
   is not chosen for another that shares it.
3. A wording read as a region outside the list is asked once whether it
   names a place, whatever rows carry it, AND it is a study region of its
   own only where the answer was yes, AND with the rule
   `region_outside_list` at `always` wherever it was read.
4. The names read for the organisations of a publication are asked once
   which of them are one organisation, the catalogue's first, AND the rows
   of one organisation go by one name, the catalogue's where it has one,
   AND the graph writes one node for them with every line, AND an answer
   that puts a name in two groups, or alone in one, is none.
5. The link of a publication is the address its DOI resolves at, a node of
   the class reference the report points at, AND a publication without a
   DOI has none, AND the request body for the platform carries it.
6. Each of the four questions reaches the model through the requests the
   run itself builds, with the prompt and the answer room of its step of
   the profile's flow, AND its answer marks the rows, AND however short the
   answer its step asks for (owner decision 2026-11-25: every request is
   sent); where the window leaves no room for an answer nothing is sent,
   AND the rows stay as they were read.
7. A region the OEKG holds under the address the graph forms from its own
   label is this graph's earlier writing and no entry of the list of
   regions, AND a region of the OEKG's own stays one, AND a region whose
   label is another than the one its address was formed from stays one.
"""
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from rdflib import RDF, Graph, URIRef

from docpipe import graphfile, rules
from docpipe.extraction import flow as flow_map
from docpipe.extraction import readings, runner
from docpipe.extraction.spec import load as load_spec
from docpipe.profile import load_profile
from profiles.scenarios import choices, kg, oekg_api

from conftest import empty_db
from test_graph_from_shapes import OEO, make_serializer, own

PROFILE = load_profile("scenarios")
SPEC = load_spec(json.loads(
    Path(PROFILE.component("extraction", "SPEC_PATH")).read_text(
        encoding="utf-8")))
LABEL = URIRef("http://www.w3.org/2000/01/rdf-schema#label")
ACRONYM = URIRef("http://purl.org/dc/terms/acronym")
ABSTRACT = URIRef("http://purl.org/dc/terms/abstract")
TITLE = {"parameter": "publication_title", "value": "A Study",
         "quote": "A Study"}


def report(*rows) -> SimpleNamespace:
    return SimpleNamespace(tuples=[dict(row) for row in rows],
                           document_id=7)


def graph_of(rows: list) -> Graph:
    serializer = make_serializer(Path("no-such.db"))
    return Graph().parse(data=serializer("doc", rows), format="turtle")


@pytest.fixture
def graph_rules(tmp_path, monkeypatch):
    """Values of the graph file's rules laid over the profile's while a
    test runs."""
    def lay(**values):
        file = tmp_path / "graph.json"
        file.write_text(json.dumps({"rules": values}), encoding="utf-8")
        monkeypatch.setenv(graphfile.ENV, str(file))
        graphfile.reset()
    yield lay
    monkeypatch.delenv(graphfile.ENV, raising=False)
    graphfile.reset()


# -- 1. the name and the short name of a scenario -----------------------------

def named(value, means="Reference", **more) -> dict:
    """A name read as this publication's own."""
    return {"parameter": "scenario_label", "value": value, "quote": value,
            "value_means": [means], "work": kg.THIS_PUBLICATION,
            "work_state": "read", **more}


def test_a_scenario_of_several_forms_is_asked_its_name_and_short_name_once():
    held = report(named("REF"), named("Reference scenario (REF)"),
                  named("REF"), named("Delayed", means="Delayed"))
    asked = choices.name_forms(held, SPEC)
    assert [one.shown["forms"] for one in asked] == [[
        {"number": 1, "form": "REF", "line": "REF"},
        {"number": 2, "form": "Reference scenario (REF)",
         "line": "Reference scenario (REF)"}]]
    # the failure by construction: one form, nothing to choose
    assert choices.name_forms(report(named("REF"), named("REF")), SPEC) == []


def test_the_answer_marks_the_rows_of_the_name_and_of_the_short_name():
    held = report(named("REF"), named("Reference scenario (REF)"),
                  named("REF"))
    question = choices.name_forms(held, SPEC)[0]
    question.take(question.read({"name": 2, "short": 1}))
    assert [(row["value"], row.get("value_long"), row.get("value_short"))
            for row in held.tuples] == [
        ("REF", None, True), ("Reference scenario (REF)", True, None),
        ("REF", None, True)]
    # 0: the forms hold no short name, and nothing is marked short
    held = report(named("REF"), named("Reference scenario (REF)"))
    question = choices.name_forms(held, SPEC)[0]
    question.take(question.read({"name": 2, "short": 0}))
    assert not any(row.get("value_short") for row in held.tuples)


def test_an_answer_that_names_a_form_not_shown_is_none():
    question = choices.name_forms(
        report(named("REF"), named("Reference scenario (REF)")), SPEC)[0]
    assert question.read({"name": 2, "short": 1}) == (2, 1)
    # the failures by construction
    assert question.read({"name": 3, "short": 1}) is None
    assert question.read({"name": 0, "short": 1}) is None
    assert question.read({"name": 1, "short": 5}) is None
    assert question.read({"name": "the long one", "short": 1}) is None
    assert question.read({"short": 1}) is None
    assert "forms" in question.why({"name": 3, "short": 1})


def test_the_graph_writes_the_chosen_forms_as_label_and_acronym():
    rows = [TITLE, named("REF", value_short=True),
            named("Reference scenario (REF)", value_long=True)]
    graph = graph_of(rows)
    assert [str(o) for o in graph.objects(predicate=ACRONYM)
            if str(o) == "REF"] == ["REF"]
    assert "Reference scenario (REF)" in {
        str(o) for o in graph.objects(predicate=LABEL)}
    # the failure by construction: nobody chose, the entry's name is both
    plain = graph_of([TITLE, named("REF"), named("Reference scenario (REF)")])
    assert "Reference scenario (REF)" not in {
        str(o) for o in plain.objects(predicate=LABEL)}
    assert "Reference" in {str(o) for o in plain.objects(predicate=ACRONYM)}


# -- 2. the description of a scenario -----------------------------------------

LONG = ("In the reference scenario emissions reach 40 Gt in 2050, which is "
        "more than in any other scenario of this study.")
SAYS = "The reference scenario assumes that current policies stay."


def described(value, scenario="Reference", **more) -> dict:
    return {"parameter": "scenario_abstract", "value": value, "quote": value,
            "scenario": scenario, "scenario_raw": scenario,
            "scenario_quote": f"In the {scenario} scenario: {value}",
            "scenario_means": [scenario], "scenario_state": "read", **more}


def test_a_scenario_of_several_sentences_is_asked_once_which_describes_it():
    held = report(named("Reference"), described(LONG), described(SAYS),
                  described(SAYS), described("Other.", scenario="Delayed"),
                  named("Delayed", means="Delayed"))
    asked = choices.description(held, SPEC)
    assert [(one.shown["scenario"], one.shown["sentences"])
            for one in asked] == [("Reference", [
                {"number": 1, "sentence": LONG},
                {"number": 2, "sentence": SAYS}])]
    question = asked[0]
    assert question.read({"sentence": 3}) is None
    assert question.read({"sentence": 0}) is None
    question.take(question.read({"sentence": 2}))
    assert [row.get("value_chosen") for row in held.tuples
            if row["parameter"] == "scenario_abstract"] == [
        None, ["Reference"], ["Reference"], None]


def abstract_of(rows: list) -> list:
    graph = graph_of([TITLE, named("Reference")] + rows)
    return [str(o) for o in graph.objects(predicate=ABSTRACT)]


def test_the_graph_writes_the_sentence_chosen_for_the_scenario(graph_rules):
    assert abstract_of([described(LONG), described(
        SAYS, value_chosen=["Reference"])]) == [SAYS]
    # the failures by construction: nobody chose, and the longer text wins;
    # the rule does not name the check, and the mark decides nothing
    assert abstract_of([described(LONG), described(SAYS)]) == [LONG]
    graph_rules(pick_one_order=["not_contained", "most_sources", "located",
                                "longer"])
    assert abstract_of([described(LONG), described(
        SAYS, value_chosen=["Reference"])]) == [LONG]


def test_a_sentence_chosen_for_one_scenario_is_not_chosen_for_another():
    rows = [named("Delayed", means="Delayed"),
            described(SAYS, value_chosen=["Delayed"]), described(LONG),
            described(SAYS, scenario="Delayed", value_chosen=["Delayed"]),
            described(LONG, scenario="Delayed")]
    graph = graph_of([TITLE, named("Reference")] + rows)
    by_name = {str(graph.value(node, LABEL)): str(graph.value(node, ABSTRACT))
               for node in graph.subjects(predicate=ABSTRACT)}
    assert by_name == {"Delayed": SAYS, "Reference": LONG}


def test_the_chosen_reading_goes_before_every_other_check():
    rows = [{"value": "long text"}, {"value": "long text"},
            {"value": "short"}]
    pick = readings.pick_one(rows, ["chosen", "most_sources", "longer"],
                             chosen=lambda row: row["value"] == "short")
    assert pick[0] == "short"
    # the failures by construction: no row is chosen, no check is named
    assert readings.pick_one(rows, ["chosen", "most_sources", "longer"],
                             chosen=lambda row: False)[0] == "long text"
    assert readings.pick_one(rows, ["most_sources", "longer"],
                             chosen=lambda row: row["value"] == "short"
                             )[0] == "long text"


# -- 3. a region outside the list ---------------------------------------------

def region(raw, uri="out:multiregion", **more) -> dict:
    return {"parameter": "scenario_region", "value": "several regions",
            "value_uri": uri, "value_raw": raw, "scenario": "NDC",
            "scenario_raw": "NDC", "quote": f"NDC for {raw}", **more}


def test_a_wording_outside_the_list_is_asked_once_whether_it_names_a_place():
    held = report(region("OECD Europe"), region("OECD Europe"),
                  region("rich countries", uri="out:other"),
                  region("Germany", uri=OEO + "OEO_1"), region(""))
    asked = choices.region_place(held, SPEC)
    assert [one.shown for one in asked] == [
        {"words": "OECD Europe", "line": "NDC for OECD Europe"},
        {"words": "rich countries", "line": "NDC for rich countries"}]
    asked[0].take(asked[0].read({"place": "yes"}))
    asked[1].take(asked[1].read({"place": "no"}))
    assert [row.get("value_place") for row in held.tuples] == [
        True, True, False, None, None]
    # the failure by construction: neither yes nor no is no answer
    assert asked[0].read({"place": "maybe"}) is None
    assert asked[0].read({}) is None


def regions_of(row: dict) -> list:
    rows = [TITLE,
            {"parameter": "scenario_label", "value": "NDC", "value_uri": "NDC",
             "value_raw": "NDC", "quote": "the NDC scenario"}, row]
    graph = graph_of(rows)
    return [str(graph.value(node, LABEL)) for node in
            graph.objects(predicate=URIRef(OEO + "OEO_00020220"))]


def test_a_region_outside_the_list_is_a_node_only_where_it_names_a_place():
    assert regions_of(region("OECD Europe", value_place=True)) == [
        "OECD Europe"]
    # the failures by construction: the model said no, or was never asked
    assert regions_of(region("rich countries", value_place=False)) == []
    assert regions_of(region("OECD Europe")) == []


def test_with_the_rule_at_always_it_is_a_node_wherever_it_was_read(
        graph_rules):
    graph_rules(region_outside_list="always")
    assert regions_of(region("OECD Europe")) == ["OECD Europe"]
    assert regions_of(region("rich countries", value_place=False)) == [
        "rich countries"]


# -- 7. what the graph wrote itself is no entry of the list -------------------

def node_of(raw: str) -> str:
    """The address the graph itself gives the study region *raw* names."""
    graph = graph_of([TITLE, {
        "parameter": "scenario_label", "value": "NDC", "value_uri": "NDC",
        "value_raw": "NDC", "quote": "the NDC scenario"},
        region(raw, value_place=True)])
    return str(next(graph.objects(predicate=URIRef(OEO + "OEO_00020220"))))


def test_a_region_the_graph_wrote_itself_is_no_entry_of_the_list():
    from profiles.scenarios import vocabulary
    base = vocabulary.REGION_BASE
    wording, place = node_of("these regions"), node_of("OECD Europe")
    assert wording != place and wording.startswith(base)
    # the address is the one the graph writes, not one this test forms
    assert kg.own_region_addresses("these regions") == {wording}
    rows = [{"region": base + "Germany", "label": "Germany "},
            {"region": wording, "label": "these regions"},
            # another writing of the name folds to the same address
            {"region": place, "label": "OECD  Europe."}]
    assert vocabulary.merge_regions(rows, {}, own=vocabulary.own_region) \
        == {base + "Germany": ["Germany"]}
    # the failures by construction: without the rule each is a region ...
    assert set(vocabulary.merge_regions(rows, {})) == {
        base + "Germany", wording, place}
    # ... a region under a label its address was not formed from stays ...
    renamed = [{"region": wording, "label": "Rest of the world"}]
    assert vocabulary.merge_regions(
        renamed, {}, own=vocabulary.own_region) == {
            wording: ["Rest of the world"]}
    # ... and a region of the OEKG's own never is the graph's, whatever
    # it is called
    assert not vocabulary.own_region(base + "Germany",
                                     ["Germany", "these regions"])


# -- 4. the names of one organisation -----------------------------------------

def organisation(value, line=None, **more) -> dict:
    return {"parameter": "study_organisation", "value": value,
            "quote": line or f"written at {value}", **more}


CATALOGUED = organisation(
    "International Institute for Applied Systems Analysis", line="A Study",
    catalogue={"source": "OpenAlex",
               "institution": {"id": "https://openalex.org/I1",
                               "ror": "https://ror.org/02wfhk785"}})


def test_the_names_of_the_organisations_are_asked_once_the_catalogues_first():
    held = report(organisation("IIASA"), organisation("ETH Zurich"),
                  CATALOGUED, organisation("IIASA"))
    asked = choices.same_names(held, SPEC)
    assert len(asked) == 1 and asked[0].shown["names"] == [
        {"number": 1, "from": "catalogue",
         "name": "International Institute for Applied Systems Analysis"},
        {"number": 2, "name": "IIASA", "line": "written at IIASA"},
        {"number": 3, "name": "ETH Zurich", "line": "written at ETH Zurich"}]
    assert asked[0].shown["field"]["name"] \
        == SPEC.by_uri["study_organisation"].label
    # the failure by construction: one name, nothing to join
    assert choices.same_names(report(organisation("IIASA"),
                                     organisation("IIASA")), SPEC) == []


def test_the_rows_of_one_organisation_go_by_the_catalogues_name():
    held = report(organisation("IIASA"), organisation("ETH Zurich"),
                  CATALOGUED, organisation("IIASA (Laxenburg)"))
    question = choices.same_names(held, SPEC)[0]
    question.take(question.read({"same": [[4, 1, 2]]}))
    name = "International Institute for Applied Systems Analysis"
    assert [row.get("value_same") for row in held.tuples] == [
        name, None, name, name]
    # without the catalogue's name the first name read is the group's
    held = report(organisation("IIASA"), organisation("IIASA (Laxenburg)"),
                  organisation("ETH Zurich"))
    question = choices.same_names(held, SPEC)[0]
    question.take(question.read({"same": [[2, 1]]}))
    assert [row.get("value_same") for row in held.tuples] == [
        "IIASA", "IIASA", None]


def test_a_name_in_two_groups_or_alone_in_one_is_no_answer():
    question = choices.same_names(report(
        organisation("A"), organisation("B"), organisation("C"),
        organisation("D")), SPEC)[0]
    assert question.read({"same": [[1, 2], [3, 4]]}) == [[1, 2], [3, 4]]
    assert question.read({"same": []}) == []
    # the failures by construction
    assert question.read({"same": [[1, 2], [2, 3]]}) is None
    assert question.read({"same": [[1]]}) is None
    assert question.read({"same": [[1, 5]]}) is None
    assert question.read({"same": [1, 2]}) is None
    assert question.read({}) is None


def organisations_in(rows: list) -> list:
    graph = graph_of([TITLE, named("Reference")] + rows)
    return sorted(str(graph.value(node, LABEL)) for node in graph.subjects(
        RDF.type, URIRef(OEO + "OEO_00030022")))


def test_the_graph_writes_one_node_for_the_names_of_one_organisation():
    name = "International Institute for Applied Systems Analysis"
    rows = [organisation("IIASA", value_same=name),
            organisation(f"{name} (IIASA)", value_same=name),
            organisation("ETH Zurich")]
    assert organisations_in(rows) == ["ETH Zurich", name]
    serializer = make_serializer(Path("no-such.db"))
    text = serializer("doc", [TITLE, named("Reference")] + rows)
    assert "written at IIASA" in text \
        and f"written at {name} (IIASA)" in text
    # the failure by construction: nobody joined them, three nodes
    assert organisations_in([
        organisation("IIASA"), organisation(f"{name} (IIASA)"),
        organisation("ETH Zurich")]) == ["ETH Zurich", "IIASA",
                                         f"{name} (IIASA)"]


# -- 5. the link of a publication ---------------------------------------------

REFERENCE = URIRef(OEO + "OEO_00390078")


def with_doi(doi) -> list:
    # a publication is written only with a scenario
    return [TITLE, named("Reference")] + (
        [{"parameter": "publication_doi", "value": doi,
          "quote": f"doi: {doi}"}] if doi else [])


def test_the_link_of_a_publication_is_the_address_its_doi_resolves_at():
    graph = graph_of(with_doi("10.1000/ABC.1"))
    link = URIRef("https://doi.org/10.1000/abc.1")
    report_ = next(graph.subjects(RDF.type, URIRef(OEO + "OEO_00020012")))
    assert list(graph.objects(report_, REFERENCE)) == [link]
    assert (link, RDF.type, URIRef(OEO + "OEO_00000353")) in graph
    # the failure by construction: no DOI, no link and no node of that class
    bare = graph_of(with_doi(None))
    assert not list(bare.objects(predicate=REFERENCE))
    assert not list(bare.subjects(RDF.type, URIRef(OEO + "OEO_00000353")))


def test_the_body_for_the_platform_carries_the_link():
    reader = kg.make_study_reader(empty_db())
    study = reader("doc", own(with_doi("10.1000/abc.1")))
    assert study["report"]["reference"] == "https://doi.org/10.1000/abc.1"
    # the failure by construction: no DOI, no link in the body
    assert reader("doc2", own(with_doi(None)))["report"]["reference"] is None
    merged = oekg_api.merge([study])[0]
    body = oekg_api.body(merged, {})
    assert body["study_reports"][0]["reference"] \
        == "https://doi.org/10.1000/abc.1"
    modelled = oekg_api.graph(body, {})
    assert (URIRef("https://doi.org/10.1000/abc.1"), RDF.type,
            URIRef(OEO + "OEO_00000353")) in modelled


# -- 6. through the requests of the run itself --------------------------------

# What a server answers a request by what it shows, and the step that asks.
REPLIES = {"forms": {"name": 2, "short": 1}, "sentences": {"sentence": 2},
           "words": {"place": "yes"}, "names": {"same": [[1, 2]]}}
STEPS = {"forms": "name_forms", "sentences": "description",
         "words": "region_place", "names": "same_names"}
MARKS = ("value_long", "value_short", "value_chosen", "value_place",
         "value_same")


def read_whole() -> SimpleNamespace:
    """A publication whose rows ask each of the four questions once."""
    return report(
        named("REF"), named("Reference scenario (REF)"),
        described(LONG), described(SAYS), region("OECD Europe"),
        organisation("IIASA"), organisation("IIASA (Laxenburg)"))


@pytest.fixture
def as_a_run(monkeypatch):
    """The reader a run builds for a document (`runner.make_reader`), its
    requests answered by a server in place of the model (`REPLIES`) and
    kept: `as_a_run(tree)` -> (reader, the requests the server got), with
    *tree* the flow the run takes in place of the profile's."""
    monkeypatch.setenv("DOCPIPE_PROFILE", "scenarios")
    for name in ("NUMBERS", "_FLOW_NODES", "_HOMES", "_ATTACHED_HOMES",
                 "_flow_logged"):
        monkeypatch.setattr(runner, name, getattr(runner, name))
    got: list = []

    def create(**request):
        shown = json.JSONDecoder().raw_decode(
            request["messages"][1]["content"])[0]
        form = next(key for key in REPLIES if key in shown)
        got.append(SimpleNamespace(form=form, shown=shown, **request))
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(
            finish_reason="stop", message=SimpleNamespace(
                content=json.dumps(REPLIES[form])))])
    client = SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(runner, "_client", lambda: client)
    monkeypatch.setattr(runner.trace, "event", lambda *a, **k: None)

    def build(tree=None):
        if tree is not None:
            monkeypatch.setattr(flow_map, "tree_of",
                                lambda profile=None: tree)
        runner.take_flow(PROFILE)
        reader = runner.make_reader(SPEC, PROFILE, lambda *a, **k: [],
                                    lambda *a, **k: [])
        return reader, got
    with rules.overlaid():
        rules.use(PROFILE)
        yield build


def test_each_question_reaches_the_model_as_its_step_says(as_a_run):
    reader, got = as_a_run()
    held = read_whole()
    came = runner.make_chooser(PROFILE)(held, SPEC, reader)
    assert came == {step: {"asked": 1, "answered": 1}
                    for step in STEPS.values()}
    assert sorted(one.form for one in got) == sorted(REPLIES)
    rooms = {node["id"]: node["rules"]["max_tokens"]
             for node, _ in runner.choose_steps(PROFILE)}
    prompts = set()
    for one in got:
        # the answer room of its step, and the prompt of its step with the
        # reply of its form written out
        assert one.max_tokens == rooms[STEPS[one.form]]
        system = one.messages[0]["content"]
        assert f'"{one.form}"' in system and "{{" not in system
        assert json.dumps(sorted(REPLIES[one.form]))[1:-1] in json.dumps(
            sorted(json.loads(system.strip().splitlines()[-1])))
        prompts.add(system)
    assert len(prompts) == len(REPLIES)
    assert {key for row in held.tuples for key in row
            if key in MARKS} == set(MARKS)


def test_a_step_is_asked_however_short_its_answer_and_not_without_room(
        as_a_run, monkeypatch):
    # an answer room under the rule `least_answer_tokens` for one of the
    # four steps: its question goes out with that room
    short = rules.get("least_answer_tokens") - 1
    tree = copy.deepcopy(flow_map.tree_of(PROFILE))
    for node in tree:
        if isinstance(node, dict) and node.get("id") == "description":
            node["rules"]["max_tokens"] = short
    reader, got = as_a_run(tree)
    held = read_whole()
    came = runner.make_chooser(PROFILE)(held, SPEC, reader)
    assert came == {step: {"asked": 1, "answered": 1}
                    for step in STEPS.values()}
    assert [one.max_tokens for one in got if one.form == "sentences"] \
        == [short]
    assert [row for row in held.tuples if "value_chosen" in row]
    # the failure by construction: a window that leaves an answer no room.
    # Nothing is sent, and the rows stay as they were read
    monkeypatch.setattr(runner, "model_window", lambda: 100)
    del got[:]
    held = read_whole()
    came = runner.make_chooser(PROFILE)(held, SPEC, reader)
    assert came == {step: {"asked": 1, "answered": 0}
                    for step in STEPS.values()}
    assert got == []
    assert not {key for row in held.tuples for key in row if key in MARKS}
