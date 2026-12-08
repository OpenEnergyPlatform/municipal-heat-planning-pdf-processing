"""
test_scenarios_oekg_review.py: the scenarios graph as the OEKG loads it
(owner decisions of 2026-11-24 on the OEKG's review of the release of 14
November, points 1 to 5, 8 and 11).

The promises, each part a test of its own with a case that breaks it by
construction:

1. No literal the graph or an API body writes holds a character XML 1.0
   cannot carry, AND every other character stays as it is.
2. Where the drawing requires a box of names, a document without a node of
   it writes nothing: a bundle without a scenario is not written, AND one
   with a scenario is.
3. A bundle is named by its publication, the DOI, else the title, whatever
   study name is read, AND a scenario by that and its own name.
4. A bundle's label is the study's printed name, AND else the publication's
   title, AND the fields its label and its printed acronym come from are
   settings of the drawing's block (`label_from`, `acronym_from`).
5. A bundle's acronym is the printed one, cleaned, where no other bundle of
   the graph has it; one another bundle has gets the first author and the
   year; where none is printed the first author and the year; a letter
   where two would still share one; none without author or year. A bundle
   of the OEKG about another publication counts as another bundle, one about
   the same publication and the harvest's own do not, AND the acronyms are
   worked out over the whole harvest the serializer was handed.
6. A field of `catalogue_first_fields` takes the value of the record a DOI
   found whatever the front pages print: the title, the year and the DOI as
   well as the authors, AND a record the title found does not go first, AND a
   field the rule does not name keeps the front page first; the completion
   asks the catalogue for it even where the front pages print it, only where
   a DOI is known, AND an author it gives carries who the catalogue says it
   is, AND a year looked up reaches the graph whatever work the row it was
   found with was read for, AND a document without a read title whose DOI
   finds a record is written with the record's title.
7. A node the OEKG holds is called by the OEKG's IRI only where it is surely
   the same: an organisation or a funder by exactly its name where the OEKG
   holds one node of it; a person by family name and identity in the
   catalogue, never by the name alone, AND the harvest's own bundles (the
   mark `oekg_own_mark`) are not compared with. The list is read from the
   address the rule `oekg_bundles_address` names, with the rule's
   `oekg_timeout_s`, AND a copy kept for less than `oekg_kept_hours` is read
   without asking the platform, AND without an address the kept copy is
   read.
8. A probe of the graph (`Writer.fresh`) writes what the graph will hold and
   logs nothing, AND the writer of the graph logs it.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

import pytest
from rdflib import Graph, URIRef

from docpipe import graphfile, upstream
from docpipe.extraction import bricks, graphkit
from docpipe.extraction import graph as program
from docpipe.extraction.pipeline import DocumentReport
from profiles.scenarios import completion, kg, known, oekg_api
from test_catalogue_completion import SPEC, record, read
from conftest import empty_db
from test_graph_from_shapes import OEO, PROFILE, own

LABEL = URIRef("http://www.w3.org/2000/01/rdf-schema#label")
ACRONYM = URIRef("http://purl.org/dc/terms/acronym")
AUTHOR = URIRef(OEO + "OEO_00000506")
ORGANISATION = URIRef(OEO + "OEO_00000510")
BUNDLE = URIRef(OEO + "OEO_00020227")
SCENARIO = URIRef(OEO + "OEO_00000365")
OEKG = "https://openenergyplatform.org/ontology/oekg/"


def paper(title, doi=None, *, project=None, acronym=None, authors=(),
          year=None, scenarios=("NDC",), organisations=(), extra=()):
    """The rows of one publication, as the reading leaves them."""
    rows = [{"parameter": "publication_title", "value": title,
             "quote": title, "provenance": {"page": 1}}]
    if doi:
        rows.append({"parameter": "publication_doi", "value": doi,
                     "quote": f"https://doi.org/{doi}",
                     "provenance": {"page": 1}})
    for field_, value in (("study_project_name", project),
                          ("study_acronym", acronym),
                          ("publication_date", year)):
        if value:
            rows.append({"parameter": field_, "value": value,
                         "quote": f"the {value}", "provenance": {"page": 1}})
    for name in authors:
        rows.append({"parameter": "publication_author", "value": name,
                     "quote": name, "provenance": {"page": 1}})
    for name in organisations:
        rows.append({"parameter": "study_organisation", "value": name,
                     "quote": name, "provenance": {"page": 1}})
    for name in scenarios:
        rows.append({"parameter": "scenario_label", "value": name,
                     "value_uri": name, "value_raw": name,
                     "quote": f"the {name} scenario"})
    return rows + list(extra)


@pytest.fixture
def graph_rules(tmp_path, monkeypatch):
    """Lay values over the rules of the graph file."""
    def lay(**values):
        file = tmp_path / "graph_rules.json"
        file.write_text(json.dumps({"rules": values}), encoding="utf-8")
        monkeypatch.setenv(graphfile.ENV, str(file))
        graphfile.reset()
    yield lay
    monkeypatch.delenv(graphfile.ENV, raising=False)
    graphfile.reset()


def written(documents: dict, *, handed=True) -> Graph:
    """The graph the serializer writes for {name: rows}, the harvest handed
    over first as `serialize.run` hands it (*handed*)."""
    harvest = {name: own(rows) for name, rows in documents.items()}
    serializer = program.make_serializer(PROFILE, empty_db())
    if handed:
        serializer.prepare(harvest)
    text = "\n".join(serializer(name, rows) or ""
                     for name, rows in harvest.items())
    return Graph().parse(data=text, format="turtle")


def bundles(graph: Graph) -> dict:
    """{label: acronym} of the bundles of *graph*."""
    out = {}
    for bundle in graph.subjects(predicate=None, object=BUNDLE):
        acronym = graph.value(bundle, ACRONYM)
        out[str(graph.value(bundle, LABEL))] = \
            str(acronym) if acronym is not None else None
    return out


def subjects(graph: Graph, klass: URIRef) -> set:
    return set(graph.subjects(predicate=None, object=klass))


# -- 1: literals ----------------------------------------------------------------

def test_no_literal_holds_a_character_xml_cannot_carry():
    text = "• \x07In phase II\x0b of the NGFS:\tsee é and \U0001F600"
    one_line = graphkit.ttl_string(text)
    long = graphkit.ttl_literal(text + "\nnext line")
    for written_ in (one_line, long):
        assert graphkit.NOT_XML.search(written_) is None
        assert "•" in written_ and "é" in written_
        assert "In phase II of the NGFS" in written_
    assert "\\t" in one_line and "\t" in long and "next line" in long
    # the failure by construction: the text itself holds both characters
    assert len(graphkit.NOT_XML.findall(text)) == 2


def test_a_fact_written_with_a_datatype_is_escaped_like_any_literal():
    doc = type("Doc", (), {"facts": {"said": 'a "quoted"\x07 word'}})()
    found = bricks._fact(bricks.Call(doc=doc, settings={
        "fact": "said", "datatype": "xsd:string"}))
    assert found[0][0] == '"a \\"quoted\\" word"^^xsd:string'


def test_the_graph_and_an_api_body_drop_the_character_from_an_abstract():
    said = "\x07In phase II the NDC scenario holds"
    abstract = {"parameter": "scenario_abstract", "value": said,
                "quote": said, "scenario": "NDC", "scenario_raw": "NDC"}
    graph = written({"a": paper("NGFS", "10.1/ngfs", extra=[abstract])})
    texts = [str(o) for o in graph.objects()]
    assert "In phase II the NDC scenario holds" in texts
    assert not any(graphkit.NOT_XML.search(text) for text in texts)
    body = oekg_api.body({"bundle": {"label": "NGFS\x07", "tags": {}},
                          "reports": [], "scenarios": [{
                              "label": "NDC", "acronym": None,
                              "abstract": "\x07In phase II"}]}, {})
    assert body["label"] == "NGFS"
    assert body["scenarios"][0]["abstract"] == "In phase II"


# -- 2: a bundle without a scenario ---------------------------------------------

def test_a_publication_without_a_scenario_is_not_written():
    serializer = program.make_serializer(PROFILE, empty_db())
    erratum = own(paper("Erratum to: Implication of Paris Agreement",
                        "10.1/erratum", scenarios=()))
    assert serializer("erratum", erratum) is None
    # the failure by construction: the same publication with one scenario
    assert serializer("paper", own(paper("Implication of Paris Agreement",
                                         "10.1/paper")))


# -- 3: the bundle's and the scenarios' addresses --------------------------------

def addresses(rows) -> tuple:
    graph = written({"doc": rows})
    return subjects(graph, BUNDLE), subjects(graph, SCENARIO)


def test_a_bundle_is_named_by_its_doi_whatever_study_name_is_read():
    one = addresses(paper("Energy investment needs", "10.1038/s41560-018",
                          project="CD-LINKS"))
    other = addresses(paper("Energy investment needs", "10.1038/s41560-018",
                            project="CD-LINKS project"))
    assert one[0] == other[0]
    # the failure by construction: another DOI names another bundle
    assert addresses(paper("Energy investment needs", "10.1038/other",
                           project="CD-LINKS"))[0] != one[0]


def test_without_a_doi_the_title_names_the_bundle():
    one = addresses(paper("A study", project="ENGAGE"))
    assert addresses(paper("A study", project="ADVANCE"))[0] == one[0]
    assert addresses(paper("Another study", project="ENGAGE"))[0] != one[0]


def test_a_scenario_is_named_by_its_publication_and_its_name():
    one = addresses(paper("Title read once", "10.1/x"))[1]
    assert addresses(paper("The title read again", "10.1/x"))[1] == one
    # the failure by construction: another name, another scenario
    assert addresses(paper("Title read once", "10.1/x",
                           scenarios=("CurPol",)))[1] != one


# -- 4: the bundle's label -------------------------------------------------------

def test_a_bundle_is_labelled_by_the_printed_study_name_else_the_title():
    graph = written({"a": paper("Net-zero EU", "10.1/a", project="ENGAGE"),
                     "b": paper("Net-zero EU without a project", "10.1/b")})
    assert set(bundles(graph)) == {"ENGAGE", "Net-zero EU without a project"}


def test_the_fields_that_name_the_bundle_are_settings_of_its_block():
    serializer = program.make_serializer(PROFILE, empty_db())
    serializer("a", own(paper("Net-zero EU", "10.1/a", project="ENGAGE",
                              acronym="NZE")))
    doc = serializer.writer.last
    assert kg.bundle_facts(doc, {})["bundle_label"] == "ENGAGE"
    assert kg.bundle_facts(doc, {})["bundle_acronym"] == "NZE"
    # the failure by construction: other fields, another name
    assert kg.bundle_facts(doc, {"label_from": ["publication_title"]})[
        "bundle_label"] == "Net-zero EU"
    assert kg.bundle_facts(doc, {"acronym_from": "study_project_name"})[
        "bundle_acronym"] == "ENGAGE"


# -- 5: the bundle's acronym ------------------------------------------------------

HARVEST = {
    "mccollum": paper("Energy investment needs", "10.1/a", acronym="CD- LINKS",
                      authors=("David L. McCollum",), year="2018"),
    "schaeffer": paper("Comparing national pathways", "10.1/b",
                       acronym="CD-LINKS", authors=("Roberto Schaeffer",),
                       year="2020"),
    "aeo": paper("Annual Energy Outlook 2018", "10.1/c", acronym="#AEO2018",
                 authors=("John Conti",), year="2018"),
    "blanco": paper("Potential for hydrogen", "10.1/d",
                    authors=("Herib Blanco",), year="2018"),
    "paltsev_1": paper("Hard-to-abate sectors", "10.1/e",
                       authors=("Sergey Paltsev",), year="2021"),
    "paltsev_2": paper("Global electrification", "10.1/f",
                       authors=("Sergey Paltsev",), year="2021"),
    "nobody": paper("A report without authors", "10.1/g"),
}


def test_the_acronyms_follow_the_scheme_over_the_whole_harvest():
    assert bundles(written(HARVEST)) == {
        "Energy investment needs": "CD-LINKS McCollum2018",
        "Comparing national pathways": "CD-LINKS Schaeffer2020",
        "Annual Energy Outlook 2018": "AEO2018",
        "Potential for hydrogen": "Blanco2018",
        "Hard-to-abate sectors": "Paltsev2021a",
        "Global electrification": "Paltsev2021b",
        "A report without authors": None}


def test_a_bundle_seen_alone_knows_of_no_other():
    # the failure by construction: without the harvest handed over, each
    # bundle is the only one and keeps its printed acronym
    graph = written({"mccollum": HARVEST["mccollum"],
                     "schaeffer": HARVEST["schaeffer"]}, handed=False)
    assert bundles(graph) == {"Energy investment needs": "CD-LINKS",
                              "Comparing national pathways": "CD-LINKS"}


def oekg_with(*listed) -> dict:
    """A list of what the OEKG holds: bundles of (acronym, DOI), a report
    each."""
    return {"bundles": [{"acronym": acronym, "organisations": [],
                         "funders": [], "study_reports": [{
                             "label": f"Report {acronym}", "doi": doi,
                             "authors": []}]}
                        for acronym, doi in listed],
            "records": {}}


def test_an_acronym_of_the_oekg_counts_only_for_another_publication():
    one = {"aeo": HARVEST["aeo"]}
    known.use(oekg_with(("AEO2018", "10.9/elsewhere")))
    assert bundles(written(one)) == {
        "Annual Energy Outlook 2018": "AEO2018 Conti2018"}
    # the failure by construction: the OEKG's bundle is this publication's
    known.use(oekg_with(("AEO2018", "10.1/c")))
    assert bundles(written(one)) == {"Annual Energy Outlook 2018": "AEO2018"}
    # the harvest's own bundle loaded before is no other bundle
    known.use(oekg_with(("AEO2018 [harvest]", "10.9/elsewhere")))
    assert bundles(written(one)) == {"Annual Energy Outlook 2018": "AEO2018"}


def test_a_family_name_is_written_as_an_acronym_takes_it():
    assert [kg.family_name(name) for name in (
        "Detlef P. van Vuuren", "Keramidas, K.", "Bundit Limmeechokchai*,1",
        "Eduardo Müller-Casseres", "Adriana Marcucci1 & Socrates "
        "Kypreos2", "Bas van der Zwaan", "Nico Bauer1 ✉",
        "Gunnar Luderer1,2", "Yi-Ming Wei a,b", "Mark Roelfsema et al.",
        "Roberts H", "La Rovere EL", "Emilio Lèbre La Rovere",
        "Gaëlle Le Treut", "JENNIFER MORRIS", "YI LI")] == [
        "vanVuuren", "Keramidas", "Limmeechokchai", "Müller-Casseres",
        "Marcucci", "vanderZwaan", "Bauer", "Luderer", "Wei", "Roelfsema",
        "Roberts", "laRovere", "laRovere", "leTreut", "Morris", "Li"]
    # the failure by construction: a word of the name is never dropped as a
    # mark, and a word before it that is no particle stays out
    assert kg.family_name("Ka Lok Chan") == "Chan"
    assert kg.family_name("Gaëlle Le Treut", particles=()) == "Treut"
    assert kg.clean_acronym(" #AEO2018 ") == "AEO2018"
    assert kg.clean_acronym("CD-\nLINKS") == "CD-LINKS"
    assert kg.clean_acronym("Clim2Power (C2P).") == "Clim2Power (C2P)"
    # the failure by construction: a hyphen that joins words stays, and a
    # bracket the acronym does not open goes
    assert kg.clean_acronym("RE-BUILDS 2.0") == "RE-BUILDS 2.0"
    assert kg.clean_acronym("(SFFA)") == "SFFA"


# -- 6: the catalogue first -------------------------------------------------------

def from_record(name, key):
    anchor = {"parameter": "publication_title", "value": "Net-zero EU",
              "quote": "Net-zero EU", "provenance": {"page": 1}}
    found = {"id": "https://openalex.org/W1",
             "authorships": [{"author": {"display_name": name}}]}
    return completion.row_of(anchor, "publication_author", name, found,
                             (key, "10.1/a"), [])


def looked_row(parameter, value, key, work=None):
    """One value of the catalogue's record, found with a title row that is
    read for the work *work* where one is given."""
    anchor = {"parameter": "publication_title", "value": "Net-zero EU",
              "quote": "Net-zero EU", "provenance": {"page": 1}}
    if work:
        anchor.update(work=work, work_state="read", work_quote="Net-zero EU")
    found = {"id": "https://openalex.org/W1"}
    return completion.row_of(anchor, parameter, value, found,
                             (key, "10.1/a"), [])


REPORT_DATE = URIRef(OEO + "OEO_00390096")
REPORT_DOI = URIRef(OEO + "OEO_00390098")


def facts_of(graph: Graph) -> tuple:
    """(bundle labels, the report's year, its DOI) of *graph*."""
    date = next(graph.objects(predicate=REPORT_DATE), None)
    doi = next(graph.objects(predicate=REPORT_DOI), None)
    return (set(bundles(graph)), str(date)[:4] if date is not None else None,
            str(doi) if doi is not None else None)


def authors_in(graph: Graph) -> list:
    return sorted(str(graph.value(author, LABEL))
                  for author in graph.objects(predicate=AUTHOR))


def test_the_authors_a_doi_found_in_the_catalogue_go_first(graph_rules):
    joined = "Tom Kober, Evangelos Panos and Kathrin Volkart"
    names = ("Tom Kober", "Evangelos Panos", "Kathrin Volkart")
    by_doi = [from_record(name, completion.BY_INDEX_DOI) for name in names]
    graph = written({"a": paper("Net-zero EU", "10.1/a", authors=(joined,),
                                extra=by_doi)})
    assert authors_in(graph) == sorted(names)
    # the failure by construction: a record the title found does not go
    # before the front page
    by_title = [from_record(name, completion.BY_TITLE) for name in names]
    graph = written({"a": paper("Net-zero EU", "10.1/a", authors=(joined,),
                                extra=by_title)})
    assert authors_in(graph) == [joined]
    # a field the rule does not name keeps the front page first
    graph_rules(catalogue_first_fields=[])
    graph = written({"a": paper("Net-zero EU", "10.1/a", authors=(joined,),
                                extra=by_doi)})
    assert authors_in(graph) == [joined]


def test_the_title_the_year_and_the_doi_a_doi_found_go_first(graph_rules):
    printed = dict(title="Printed title", doi="10.1/printed", year="2018")
    by_doi = [looked_row("publication_title", "Catalogue title",
                         completion.BY_INDEX_DOI),
              looked_row("publication_date", "2021", completion.BY_INDEX_DOI),
              looked_row("publication_doi", "10.1/a", completion.BY_INDEX_DOI)]
    graph = written({"a": paper(printed["title"], printed["doi"],
                                year=printed["year"], extra=by_doi)})
    assert facts_of(graph) == ({"Catalogue title"}, "2021", "10.1/a")
    # the failure by construction: a record the title found goes after the
    # front page
    by_title = [looked_row(row["parameter"], row["value"],
                           completion.BY_TITLE) for row in by_doi]
    graph = written({"a": paper(printed["title"], printed["doi"],
                                year=printed["year"], extra=by_title)})
    assert facts_of(graph) == ({"Printed title"}, "2018", "10.1/printed")
    # a field the rule does not name keeps the front page first
    graph_rules(catalogue_first_fields=["publication_title"])
    graph = written({"a": paper(printed["title"], printed["doi"],
                                year=printed["year"], extra=by_doi)})
    assert facts_of(graph) == ({"Catalogue title"}, "2018", "10.1/printed")


def test_a_year_looked_up_reaches_the_graph_whatever_the_anchor_work_is():
    other = {"work": "out:another_work", "work_state": "read",
             "work_quote": "Net-zero EU"}
    anchor = {"parameter": "publication_title", "value": "Net-zero EU",
              "quote": "Net-zero EU", "provenance": {"page": 1}, **other}
    row = completion.row_of(anchor, "publication_date", "2021",
                            {"id": "https://openalex.org/W1"},
                            (completion.BY_INDEX_DOI, "10.1/a"), [])
    graph = written({"a": paper("Net-zero EU", "10.1/a", extra=[row])})
    assert facts_of(graph)[1] == "2021"
    # the failure by construction: a year read for another work is not this
    # publication's, and does not reach the graph
    read_for_another = {"parameter": "publication_date", "value": "2021",
                        "quote": "In 2021, the IEA wrote", **other,
                        "provenance": {"page": 1}}
    graph = written({"a": paper("Net-zero EU", "10.1/a",
                                extra=[read_for_another])})
    assert facts_of(graph)[1] is None


def test_a_document_without_a_read_title_is_written_by_the_records_title():
    found = {**record("Tom Kober"), "display_name": "Net-zero <i>EU</i>"}
    report = DocumentReport(document_id=4)
    report.tuples.extend(paper("x", scenarios=("NDC",))[1:])
    outcome = completion.complete(report, SPEC, fetch_doi=lambda doi: found,
                                  catalogue_doi="10.1/a")
    assert outcome["outcome"] == "taken"
    graph = written({"a": report.tuples})
    assert set(bundles(graph)) == {"Net-zero EU"}
    # the failure by construction: without the record's title the bundle is
    # not written
    without = [row for row in report.tuples if not row.get("catalogue")]
    assert bundles(written({"a": without})) == {}


def report_of(*rows) -> DocumentReport:
    report = DocumentReport(document_id=4)
    report.tuples.extend(rows)
    return report


def test_the_catalogue_is_asked_for_printed_authors_only_by_a_doi():
    printed = read("publication_author", "Jing-Yu Liu*")
    found = record("Jingyu Liu", "Shinichiro Fujimori")
    found["authorships"][0]["author"].update(
        id="https://openalex.org/A1", orcid="https://orcid.org/0000-0001")
    report = report_of(read("publication_title", "A title"), printed)
    outcome = completion.complete(report, SPEC, fetch_doi=lambda doi: found,
                                  catalogue_doi="10.1/a")
    given = [row for row in report.tuples if row.get("catalogue")
             and row["parameter"] == "publication_author"]
    assert [row["value"] for row in given] == ["Jingyu Liu",
                                               "Shinichiro Fujimori"]
    assert outcome["first"] == ["publication_title", "publication_author"]
    assert given[0]["catalogue"]["person"] == {
        "id": "https://openalex.org/A1", "orcid": "https://orcid.org/0000-0001"}
    assert given[1]["catalogue"]["person"] == {}
    # asked once: a second pass leaves the record's authors as they are
    assert completion.complete(report, SPEC, fetch_doi=lambda doi: found,
                               catalogue_doi="10.1/a") is None
    # the failure by construction: without a DOI the title finds the record,
    # and the printed authors stay the only ones
    report = report_of(read("publication_title", "A title"), printed)
    completion.complete(report, SPEC, fetch=lambda title: found,
                        fetch_doi=lambda doi: None)
    assert [row["value"] for row in report.tuples
            if row["parameter"] == "publication_author"] == ["Jing-Yu Liu*"]


# -- 7: the nodes the OEKG holds ----------------------------------------------------

def held(organisations=(), people=(), records=None, acronym="Agora-2045"):
    """What the OEKG holds: one bundle with *organisations* [(IRI, label)]
    and a report with *people* [(IRI, label)] under the DOI 10.9/report."""
    return {"bundles": [{
        "acronym": acronym,
        "organisations": [{"iri": iri, "label": label}
                          for iri, label in organisations],
        "funders": [],
        "study_reports": [{"label": "Their report", "doi": "10.9/report",
                           "authors": [{"iri": iri, "label": label}
                                       for iri, label in people]}]}],
        "records": records or {}}


def organisations_in(graph: Graph) -> set:
    return set(graph.objects(predicate=ORGANISATION))


def test_an_organisation_of_exactly_that_name_is_the_oekgs(graph_rules):
    rows = {"a": paper("A study", "10.1/a",
                       organisations=("International Energy Agency",))}
    known.use(held([(OEKG + "iea", "International Energy Agency")]))
    assert organisations_in(written(rows)) == {URIRef(OEKG + "iea")}
    # the failure by construction: two nodes of that name, and the graph
    # mints its own
    known.use(held([(OEKG + "iea", "International Energy Agency"),
                    (OEKG + "iea2", "International Energy Agency")]))
    mine = organisations_in(written(rows))
    assert mine and not mine & {URIRef(OEKG + "iea"), URIRef(OEKG + "iea2")}
    # not exactly that name
    known.use(held([(OEKG + "iea", "International Energy Agency (IEA)")]))
    assert URIRef(OEKG + "iea") not in organisations_in(written(rows))
    # the harvest's own bundle is not compared with
    known.use(held([(OEKG + "iea", "International Energy Agency")],
                   acronym="Blanco2018 [harvest]"))
    assert URIRef(OEKG + "iea") not in organisations_in(written(rows))
    # whose bundle it is says the mark the rule names
    graph_rules(oekg_own_mark=" [ours]")
    known.use(held([(OEKG + "iea", "International Energy Agency")],
                   acronym="Blanco2018 [harvest]"))
    assert organisations_in(written(rows)) == {URIRef(OEKG + "iea")}


def test_a_person_is_the_oekgs_only_by_the_same_identity():
    person = {"id": "https://openalex.org/A9", "orcid": None}
    them = held(people=[(OEKG + "luderer", "Gunnar Luderer")],
                records={"10.9/report": [{"name": "Gunnar Luderer", **person}]})
    by_doi = from_record("Gunnar Luderer", completion.BY_INDEX_DOI)
    by_doi["catalogue"]["person"] = {"id": "https://openalex.org/A9"}
    rows = {"a": paper("A study", "10.1/a", extra=[by_doi])}
    known.use(them)
    assert set(written(rows).objects(predicate=AUTHOR)) == {
        URIRef(OEKG + "luderer")}
    # the failure by construction: the same name with another identity, or
    # with none, is not taken for the same person
    other = dict(by_doi, catalogue=dict(by_doi["catalogue"], person={
        "id": "https://openalex.org/A10"}))
    assert URIRef(OEKG + "luderer") not in set(written(
        {"a": paper("A study", "10.1/a", extra=[other])}).objects(
        predicate=AUTHOR))
    assert URIRef(OEKG + "luderer") not in set(written(
        {"a": paper("A study", "10.1/a", authors=("Gunnar Luderer",))}
    ).objects(predicate=AUTHOR))


def test_the_oekg_is_read_from_its_list_and_its_records():
    pages = {
        "https://x.org/b/": {"results": [{"_meta": {"uid": "u1"}},
                                         {"_meta": {"uid": "u2"}}],
                             "next": None},
        "https://x.org/b/u1/": held(people=[(OEKG + "p", "Gunnar Luderer")])
        ["bundles"][0],
        "https://x.org/b/u2/": {"acronym": "Mine [harvest]",
                                "study_reports": [{"doi": "10.9/mine",
                                                   "authors": []}]}}
    asked = []

    def lookup(doi):
        asked.append(doi)
        return {"authorships": [{"author": {
            "display_name": "Gunnar Luderer",
            "id": "https://openalex.org/A9"}}]}
    original = known._get
    known._get = pages.__getitem__
    try:
        found = known.fetch("https://x.org/b/", lookup=lookup)
    finally:
        known._get = original
    assert len(found["bundles"]) == 2 and asked == ["10.9/report"]
    table = known.table(found)
    assert table["person"][OEKG + "p"]["ids"] == {"https://openalex.org/A9"}
    assert known.same_node("person", "Gunnar Luderer", [{"catalogue": {
        "person": {"id": "https://openalex.org/A9"}}}], table)[0] == OEKG + "p"
    # the failure by construction: no identity on the reading, no match
    assert known.same_node("person", "Gunnar Luderer", [], table)[0] is None


def test_the_list_is_kept_as_long_as_the_rule_says(graph_rules, tmp_path,
                                                  monkeypatch):
    monkeypatch.setattr(upstream, "CACHE", tmp_path)
    asked = []

    def fetch(address, lookup=None):
        asked.append(address)
        return held(acronym="Fresh")
    monkeypatch.setattr(known, "fetch", fetch)
    kept = known.cache_path()
    kept.parent.mkdir(parents=True)
    kept.write_text(json.dumps(held(acronym="Kept")), encoding="utf-8")
    graph_rules(oekg_kept_hours=24, oekg_bundles_address="https://x.org/b/")
    assert known.snapshot()["bundles"][0]["acronym"] == "Kept"
    assert asked == []
    # the failure by construction: a copy older than the rule says is read
    # again from the address the rule names, and kept
    old = time.time() - 25 * 3600
    os.utime(kept, (old, old))
    assert known.snapshot()["bundles"][0]["acronym"] == "Fresh"
    assert asked == ["https://x.org/b/"]
    assert json.loads(kept.read_text(encoding="utf-8"))[
        "bundles"][0]["acronym"] == "Fresh"
    # without an address the copy kept is read, however old
    os.utime(kept, (old, old))
    graph_rules(oekg_kept_hours=24, oekg_bundles_address="")
    assert known.snapshot()["bundles"][0]["acronym"] == "Fresh"
    assert asked == ["https://x.org/b/"]


def test_the_platform_is_asked_with_the_rule_s_timeout(graph_rules,
                                                       monkeypatch):
    waited = []

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'{"results": [], "next": null}'

    def urlopen(request, timeout=None):
        waited.append(timeout)
        return Answer()
    monkeypatch.setattr(known.urllib.request, "urlopen", urlopen)
    graph_rules(oekg_timeout_s=7)
    assert known._get("https://x.org/b/") == {"results": [], "next": None}
    graph_rules(oekg_timeout_s=90)
    known._get("https://x.org/b/")
    assert waited == [7, 90]


# -- 8: a probe says nothing -------------------------------------------------------

def test_a_probe_writes_what_the_graph_holds_and_says_nothing(caplog):
    writer = program.make_serializer(PROFILE, empty_db()).writer
    erratum = own(paper("Erratum to: Implication of Paris Agreement",
                        "10.1/erratum", scenarios=()))
    with caplog.at_level(logging.INFO, logger="docpipe.extraction.graph"):
        assert writer.fresh().write("erratum", erratum) is None
        assert not caplog.records
        # the failure by construction: the writer of the graph says it
        assert writer.write("erratum", erratum) is None
        assert caplog.records
