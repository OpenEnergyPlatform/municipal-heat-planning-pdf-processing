"""A DOI, a year and, where the text yields none, the authors the document
does not print are looked up in its catalogue record: found first by the DOI
the corpus index holds, then by the DOI the harvest read, then by the title,
AND a record a DOI finds is taken without an author match, while one the
title finds counts only where two of its authors' family names stand among
the authors read, or one where either side names one author, AND never over
a DOI or a year the document prints, while the title, the authors, the year
and the DOI of a record a DOI found are given whatever it prints
(`catalogue_first_fields`), AND a DOI the catalogue gave is no key to it,
AND a DOI read for another work is no key to it, AND what a record gives goes
first only where the DOI the index holds or a DOI of the publication read on
a front page found it, AND two authors of one name keep each their own
identity, AND the trace names as open only what the front pages left open,
AND not without a title read unless a DOI is known; such a row is quoted by
the read value it was found with and carries its record, AND is graded D for
its own reason, AND is a valid harvest row, AND is about this publication
whatever work the row it was found with was read for, derived and without
that row's evidence of its work, AND the row it was found with stays as it
is, AND the anchor is a title row of this publication where there is one,
AND the catalogue's title is told without its markup, AND a record without a
title gives none, AND a document without a read title whose DOI finds a
record gets the record's title, AND once the catalogue cannot be reached the
run asks it no more.

A field its front pages give, or one looked up already, is not looked up,
AND one read only elsewhere is; the record is found with the title AND the
DOI of the front pages where they were read there, AND a record the title
finds is matched against the authors of the front pages where it read any
there (owner decision 2026-11-05).

Each promise has a case that breaks it by construction beside the one that
keeps it."""
import copy
import io
import json
import sqlite3
import urllib.error
from pathlib import Path

import pytest

from docpipe import rules
from docpipe.extraction import runner
from docpipe.extraction.fields import DERIVED
from docpipe.extraction.pipeline import DocumentReport
from docpipe.extraction.spec import load as load_spec
from docpipe.extraction.trust import CATALOGUE, LEVEL_D, trust
from profiles.scenarios import completion

SPEC = load_spec(json.loads(
    (Path(__file__).resolve().parent.parent / "profiles" / "scenarios"
     / "extraction_spec.json").read_text(encoding="utf-8")))

TITLE = "Socio-economic factors and future challenges of 1.5°C goal"
PASSAGE = {"document_id": 4, "page": 1, "section_number": 0,
           "section_title": TITLE, "title": TITLE, "parent_section": None,
           "block_id": None, "via": "survey", "owner_kind": "section",
           "owner_id": 48498}
DOI = "10.1080/17583004.2018.1477374"


def read(parameter, value, quote=None) -> dict:
    return {"parameter": parameter, "parameter_state": "read",
            "value": value, "value_raw": value, "quote": quote or value,
            "work": "work:this_publication", "work_raw": quote or value,
            "work_quote": quote or value, "work_state": "read",
            "tier": "text_located", "provenance": dict(PASSAGE)}


# What the rule `catalogue_first_fields` has the catalogue give first.
FIRST = ("publication_title", "publication_author", "publication_date",
         "publication_doi")

AUTHORS = [read("publication_author", name, f"{name} Center for Research")
           for name in ("Jing-Yu Liu*", "Shinichiro Fujimori1",
                        "Kiyoshi Takahashi")]


def record(*authors) -> dict:
    return {"id": "https://openalex.org/W2806", "doi": f"https://doi.org/{DOI}",
            "display_name": "Socioeconomic factors and future challenges",
            "publication_year": 2018, "publication_date": "2018-06-11",
            "authorships": [{"author": {"display_name": name}}
                            for name in authors]}


RECORD = record("Jingyu Liu", "Shinichiro Fujimori", "Kiyoshi Takahashi")


def report_of(*rows) -> DocumentReport:
    report = DocumentReport(document_id=4)
    report.tuples.extend(rows)
    return report


def looked(found):
    asked = []

    def fetch(title):
        asked.append(title)
        return found
    return fetch, asked


def looked_up(report) -> dict:
    return {row["parameter"]: row for row in report.tuples
            if row.get("catalogue")}


@pytest.fixture(autouse=True)
def reachable():
    """Each case starts with a catalogue the run has not yet failed to reach."""
    completion.OFFLINE.clear()
    yield
    completion.OFFLINE.clear()


def no_doi(doi):
    raise AssertionError(f"a DOI was looked up: {doi}")


def test_a_record_two_read_authors_name_fills_doi_and_year_by_the_title():
    title = read("publication_title", TITLE)
    report = report_of(title, *AUTHORS)
    fetch, asked = looked(RECORD)
    outcome = completion.complete(report, SPEC, fetch=fetch)
    got = looked_up(report)
    assert asked == [TITLE] and outcome["outcome"] == "taken"
    assert got["publication_doi"]["value"] == DOI
    assert got["publication_date"]["value"] == "2018"
    for row in got.values():
        assert row["quote"] == title["quote"]
        assert row["provenance"]["owner_id"] == PASSAGE["owner_id"]
        assert row["catalogue"]["publication_date"] == "2018-06-11"
        verdict = trust(row)
        assert verdict["level"] == LEVEL_D
        assert CATALOGUE in verdict["reasons"]


def test_a_record_only_one_of_whose_authors_was_read_is_not_taken():
    report = report_of(read("publication_title", TITLE), *AUTHORS)
    found = record("Jingyu Liu", "Maria Rossi", "Ahmed Khan")
    outcome = completion.complete(report, SPEC, fetch=looked(found)[0])
    assert looked_up(report) == {}
    assert outcome["outcome"] == "authors" and outcome["matched"] == ["liu"]


def test_one_author_on_either_side_is_enough_and_must_be_that_one():
    one = read("publication_author", "A. Smith", "A. Smith, University")
    for authors, taken in ((("Alice Smith",), True), (("Bob Jones",), False),
                           (("Alice Smith", "Bob Jones"), True)):
        report = report_of(read("publication_title", TITLE), one)
        completion.complete(report, SPEC, fetch=looked(record(*authors))[0])
        assert bool(looked_up(report)) is taken, authors


def test_a_value_the_document_prints_goes_first(monkeypatch):
    printed = read("publication_doi", "10.1000/printed",
                   "doi: 10.1000/printed, Carbon Management")
    report = report_of(read("publication_title", TITLE), *AUTHORS, printed)
    completion.complete(report, SPEC, fetch=looked(RECORD)[0],
                        fetch_doi=looked(RECORD)[0])
    # the printed DOI stays beside the record's
    assert [row["value"] for row in report.tuples
            if row["parameter"] == "publication_doi"] == ["10.1000/printed",
                                                          DOI]
    # The title, the authors, the year and the DOI come from the record a DOI
    # found whatever the document prints (`catalogue_first_fields`); the
    # printed DOI stays beside the record's.
    assert set(looked_up(report)) == set(FIRST)
    assert looked_up(report)["publication_doi"]["value"] == DOI
    assert printed in report.tuples
    year = read("publication_date", "2018", "Published 2018, Carbon Management")
    both = report_of(read("publication_title", TITLE), *AUTHORS, printed, year)
    fetch, asked = looked(RECORD)
    outcome = completion.complete(both, SPEC, fetch=fetch, fetch_doi=fetch)
    assert asked == ["10.1000/printed"]
    assert set(outcome["filled"]) == set(FIRST)
    assert set(looked_up(both)) == set(FIRST)
    # the failure by construction: a field the rule does not name keeps what
    # the document prints
    monkeypatch.setattr(completion, "first_fields",
                        lambda: ("publication_author",))
    kept = report_of(read("publication_title", TITLE), *AUTHORS, printed, year)
    outcome = completion.complete(kept, SPEC, fetch=fetch, fetch_doi=fetch)
    assert outcome["filled"] == ["publication_author"]
    assert list(looked_up(kept)) == ["publication_author"]


def test_without_a_title_read_nothing_is_looked_up():
    fetch, asked = looked(RECORD)
    report = report_of(*AUTHORS)
    outcome = completion.complete(report, SPEC, fetch=fetch)
    assert asked == [] and outcome["outcome"] == "no_title"
    assert looked_up(report) == {}


def test_a_looked_up_row_is_this_publications_whatever_work_its_anchor_has():
    for work in ("work:this_publication", "out:another_work"):
        title = dict(read("publication_title", TITLE), work=work,
                     work_means=["Another study"], work_window=["own", 1])
        report = report_of(title, *AUTHORS)
        completion.complete(report, SPEC, fetch=looked(RECORD)[0])
        rows = list(looked_up(report).values())
        assert rows and all(
            row["work"] == "work:this_publication"
            and row["work_state"] == DERIVED for row in rows), work
        # the anchor's evidence of its work is not the row's
        for row in rows:
            assert {key for key in row
                    if key.startswith("work_")} == {"work_state"}


def test_the_row_a_looked_up_row_was_found_with_keeps_its_coordinates():
    anchor = dict(read("publication_title", TITLE), work="out:another_work",
                  work_means=["Another study"])
    before = copy.deepcopy(anchor)
    row = completion.row_of(anchor, "publication_date", "2018", RECORD,
                            (completion.BY_TITLE, TITLE), [])
    assert anchor == before
    assert row["work"] == "work:this_publication"
    # the row takes the rest of the anchor's coordinates and its quote
    assert row["quote"] == anchor["quote"] and row["tier"] == anchor["tier"]
    # in a report too: the title row read stays as read
    report = report_of(anchor, *AUTHORS)
    completion.complete(report, SPEC, fetch=looked(RECORD)[0])
    assert anchor == before and anchor in report.tuples


@pytest.mark.parametrize("this, another", [
    # the entry's name, as a reading writes it (`pipeline.merge_field`)
    ("this publication", "another work"),
    # the entry's key
    ("work:this_publication", "out:another_work")])
def test_the_anchor_is_a_title_row_of_this_publication_where_one_exists(
        this, another):
    other = dict(read("publication_title", "Net Zero by 2050"), work=another)
    own = dict(read("publication_title", TITLE), work=this)
    # the other work's title is read more often
    report = report_of(other, dict(other), dict(other), own, *AUTHORS)
    fetch, asked = looked(RECORD)
    completion.complete(report, SPEC, fetch=fetch, fetch_doi=lambda doi: None)
    assert asked == [TITLE]
    # the failure by construction: where no title is of this publication, the
    # most read of all is the anchor
    fetch, asked = looked(RECORD)
    completion.complete(report_of(other, dict(other), *AUTHORS), SPEC,
                        fetch=fetch, fetch_doi=lambda doi: None)
    assert asked == ["Net Zero by 2050"]


def test_a_work_a_rule_decided_counts_like_one_read():
    """A value is one of its parameter where its work is this publication,
    read so OR decided so by rule, AND not where it is another work's, AND
    not where its work stayed open."""
    from docpipe.extraction import fields
    title = SPEC.by_uri["publication_title"]
    row = read("publication_title", TITLE)
    assert fields.in_parameter(title, row)
    assert fields.in_parameter(title, dict(row, work_state=DERIVED))
    # the failures by construction
    slots = fields.axis_slots(title)
    assert not fields.closed(slots, dict(row, work_state=DERIVED))
    for work in ("another work", "out:another_work"):
        assert not fields.in_parameter(title, dict(row, work=work))
        assert not fields.in_parameter(
            title, dict(row, work=work, work_state=DERIVED))
        # decided as another work, nothing after it is asked
        assert fields.closed(slots, dict(row, work=work, work_state=DERIVED))
    for state in ("unstated", "exhausted", "unanswered", "unbacked"):
        assert not fields.in_parameter(title, dict(row, work_state=state))


def test_a_record_the_title_alone_finds_gives_nothing_the_document_prints():
    """The catalogue goes first only where a DOI found the record: one the
    title found fills what is open, AND neither its authors nor its title
    join those the document prints."""
    report = report_of(read("publication_title", TITLE), *AUTHORS)
    outcome = completion.complete(report, SPEC, fetch=looked(RECORD)[0],
                                  fetch_doi=no_doi)
    assert outcome["key"] == completion.BY_TITLE and outcome["first"] == []
    assert set(looked_up(report)) == {"publication_doi", "publication_date"}
    # the failure by construction: the same record, found by the DOI the
    # index holds, gives all four
    report = report_of(read("publication_title", TITLE), *AUTHORS)
    completion.complete(report, SPEC, fetch=no_doi, catalogue_doi=DOI,
                        fetch_doi=looked(RECORD)[0])
    assert set(looked_up(report)) == set(FIRST)


def test_a_doi_read_for_another_work_is_no_key_to_this_publication():
    """The catalogue is asked with keys of this publication: a DOI read for
    a work it cites finds no record of it."""
    cited = dict(on(read("publication_doi", CITED, f"doi:{CITED}"), 29),
                 work="another work")
    report = report_of(read("publication_title", TITLE), *AUTHORS, cited)
    outcome = completion.complete(report, SPEC, fetch=looked(RECORD)[0],
                                  fetch_doi=no_doi)
    assert outcome["key"] == completion.BY_TITLE and outcome["first"] == []
    assert "publication_title" not in looked_up(report)
    assert "publication_author" not in looked_up(report)
    # the failure by construction: the same row about this publication is a
    # key, and the catalogue is asked by it
    own = dict(cited, work="this publication")
    fetch, asked = looked(RECORD)
    completion.complete(report_of(read("publication_title", TITLE), *AUTHORS,
                                  own), SPEC, fetch=no_doi, fetch_doi=fetch)
    assert asked == [CITED]


def test_what_a_record_gives_goes_first_only_by_a_doi_the_publication_carries():
    """By the DOI the index holds or a DOI read on a front page: a DOI read
    further in, which may be one of a work the text cites, fills what is
    open AND gives nothing first."""
    inside = on(read("publication_doi", DOI, f"https://doi.org/{DOI}"), 29)
    report = report_of(read("publication_title", TITLE), *AUTHORS, inside)
    outcome = completion.complete(report, SPEC, fetch=no_doi,
                                  fetch_doi=looked(RECORD)[0])
    assert outcome["key"] == completion.BY_READ_DOI
    assert outcome["first"] == []
    assert set(looked_up(report)) == {"publication_doi", "publication_date"}
    # the failures by construction: the same DOI on a front page, and the
    # same DOI held by the index, give all four first
    front = on(inside, 1)
    report = report_of(read("publication_title", TITLE), *AUTHORS, front)
    completion.complete(report, SPEC, fetch=no_doi,
                        fetch_doi=looked(RECORD)[0])
    assert set(looked_up(report)) == set(FIRST)
    report = report_of(read("publication_title", TITLE), *AUTHORS, inside)
    completion.complete(report, SPEC, fetch=no_doi, catalogue_doi=DOI,
                        fetch_doi=looked(RECORD)[0])
    assert set(looked_up(report)) == set(FIRST)


def test_two_authors_of_one_name_keep_each_their_own_identity():
    found = {**RECORD, "authorships": [
        {"author": {"display_name": "Wei Li", "id": "https://openalex.org/A1",
                    "orcid": "https://orcid.org/0000-0001"}},
        {"author": {"display_name": "Wei Li",
                    "id": "https://openalex.org/A2"}},
        {"author": {"display_name": ""}}]}
    report = report_of(read("publication_title", TITLE))
    completion.complete(report, SPEC, fetch=no_doi, catalogue_doi=DOI,
                        fetch_doi=looked(found)[0])
    people = [row["catalogue"]["person"] for row in report.tuples
              if row["parameter"] == "publication_author"]
    assert people == [{"id": "https://openalex.org/A1",
                       "orcid": "https://orcid.org/0000-0001"},
                      {"id": "https://openalex.org/A2"}]


def test_the_trace_names_as_open_only_what_the_front_pages_left_open():
    """A field the catalogue only goes first for was never open: a record
    that has no value for it leaves nothing open."""
    printed = [read("publication_title", TITLE), *AUTHORS,
               read("publication_doi", DOI, f"https://doi.org/{DOI}"),
               read("publication_date", "2018", "Published 2018, Carbon")]
    undated = {key: value for key, value in RECORD.items()
               if key not in ("publication_year", "publication_date")}
    outcome = completion.complete(report_of(*printed), SPEC, fetch=no_doi,
                                  fetch_doi=looked(undated)[0])
    assert outcome["open"] == []
    assert "publication_date" not in outcome["first"]
    assert "publication_title" in outcome["first"]
    # the failure by construction: a year the front pages do not print was
    # open, and stays so where the record has none
    open_year = report_of(*printed[:-1])
    outcome = completion.complete(open_year, SPEC, fetch=no_doi,
                                  fetch_doi=looked(undated)[0])
    assert outcome["open"] == ["publication_date"]


def test_the_catalogue_title_is_told_without_its_markup():
    marked = ("Mitigating CO<sub>2</sub> &amp; <i>methane</i>:\n  a  1.5 "
              "&lt; 2 study")
    told = completion.title_of({"display_name": marked})
    assert told == "Mitigating CO2 & methane: a 1.5 < 2 study"
    # the failure by construction: the title as the catalogue holds it is
    # not the text told
    assert marked != told
    # a title without markup stays as it is, its comparison signs too, also
    # where they enclose letters: only what has the form of a tag goes
    for plain in (TITLE, "Emissions < 2 degrees and > 1 degree",
                  "emissions x<y and y>z", "Cost <b and c> trend"):
        assert completion.title_of({"display_name": plain}) == plain
    # markup the catalogue holds escaped goes as well, and a tag that breaks
    # a line leaves a space where one that marks a word leaves none
    assert completion.title_of(
        {"display_name": "Net-zero &lt;i&gt;EU&lt;/i&gt;"}) == "Net-zero EU"
    assert completion.title_of(
        {"display_name": 'Part 1<br>Part 2 of <span class="x">CO<sub>2'
                         '</sub></span>'}) == "Part 1 Part 2 of CO2"
    # a record without a title gives none
    for empty in ({}, {"display_name": None}, {"display_name": ""},
                  {"display_name": "<i></i>  "}):
        assert completion.title_of(empty) is None
        assert completion.FILLED["publication_title"](empty) == []
    report = report_of(read("publication_title", TITLE), *AUTHORS)
    found = {**RECORD, "display_name": None}
    completion.complete(report, SPEC, fetch=no_doi,
                        fetch_doi=looked(found)[0], catalogue_doi=DOI)
    assert "publication_title" not in looked_up(report)
    # and a record with one gives it, told without markup
    report = report_of(read("publication_title", TITLE), *AUTHORS)
    found = {**RECORD, "display_name": "A <b>bold</b> title"}
    completion.complete(report, SPEC, fetch=no_doi,
                        fetch_doi=looked(found)[0], catalogue_doi=DOI)
    assert looked_up(report)["publication_title"]["value"] == "A bold title"


def test_a_document_without_a_read_title_is_asked_by_its_doi():
    fetch, asked = looked(RECORD)
    report = report_of(*AUTHORS)
    outcome = completion.complete(report, SPEC, fetch=no_doi, fetch_doi=fetch,
                                  catalogue_doi=DOI)
    assert asked == [DOI] and outcome["outcome"] == "taken"
    got = looked_up(report)
    assert got["publication_title"]["value"] == RECORD["display_name"]
    # a row made of the document alone: its id, no quote, no page
    for row in got.values():
        assert row["provenance"] == {"document_id": 4,
                                     "via": CATALOGUE}
        assert not row.get("quote") and row["work"] == "work:this_publication"
        assert trust(row)["level"] == LEVEL_D
    # where a DOI row was read, the rows stand on it
    printed = read("publication_doi", DOI, f"doi:{DOI} Received")
    report = report_of(printed)
    completion.complete(report, SPEC, fetch=no_doi, fetch_doi=looked(RECORD)[0])
    assert {row["quote"] for row in looked_up(report).values()} \
        == {printed["quote"]}
    assert looked_up(report)["publication_title"]["provenance"]["page"] == 1


def test_a_document_without_title_and_doi_is_not_asked_at_all():
    report = report_of(*AUTHORS)
    outcome = completion.complete(report, SPEC, fetch=no_doi, fetch_doi=no_doi)
    assert outcome["outcome"] == "no_title" and looked_up(report) == {}
    # the failure by construction: a DOI the catalogue does not hold finds
    # nothing, and the document stays without a title
    fetch, asked = looked(None)
    report = report_of(*AUTHORS)
    outcome = completion.complete(report, SPEC, fetch=no_doi, fetch_doi=fetch,
                                  catalogue_doi=DOI)
    assert asked == [DOI] and outcome["outcome"] == "no_hit"
    assert looked_up(report) == {}
    # a record the title would find is not asked for without a title
    assert completion.complete(report_of(), SPEC, fetch=no_doi,
                               fetch_doi=no_doi)["outcome"] == "no_title"


def test_a_looked_up_row_is_a_valid_harvest_row():
    validators = runner._harvest_validators(SPEC)

    def errors(row):
        return list(validators[("tuple", row["parameter"])].iter_errors(
            {"kind": "tuple", **row}))
    title = read("publication_title", TITLE)
    assert errors(title) == []
    report = report_of(title, *AUTHORS)
    completion.complete(report, SPEC, fetch=looked(RECORD)[0])
    rows = list(looked_up(report).values())
    assert len(rows) == 2 and all(errors(row) == [] for row in rows)
    # A key the schema does not name is refused: the check can fail.
    wrong = dict(rows[0])
    wrong["catalog"] = wrong.pop("catalogue")
    assert errors(wrong)


def test_a_printed_doi_finds_the_record_without_authors_and_fills_them():
    title = read("publication_title", TITLE)
    printed = read("publication_doi", DOI, f"https://doi.org/{DOI} Received")
    report = report_of(title, printed)
    by_doi, asked = looked(RECORD)
    outcome = completion.complete(report, SPEC, fetch=no_doi, fetch_doi=by_doi)
    assert asked == [DOI] and outcome["key"] == completion.BY_READ_DOI
    got = [row for row in report.tuples if row.get("catalogue")]
    assert {row["parameter"] for row in got} == {
        "publication_date", "publication_author", "publication_title",
        "publication_doi"}
    assert [row["value"] for row in got
            if row["parameter"] == "publication_author"] == [
        "Jingyu Liu", "Shinichiro Fujimori", "Kiyoshi Takahashi"]
    for row in got:
        assert row["quote"] == printed["quote"]
        assert row["catalogue"]["key"] == completion.BY_READ_DOI
        assert trust(row)["level"] == LEVEL_D
    # The same record found by the title, with no author read, is not taken.
    by_title = report_of(read("publication_title", TITLE))
    outcome = completion.complete(by_title, SPEC, fetch=looked(RECORD)[0],
                                  fetch_doi=lambda doi: None)
    assert outcome["outcome"] == "authors" and looked_up(by_title) == {}


def test_the_index_doi_goes_before_the_printed_one_and_the_title():
    title = read("publication_title", TITLE)
    asked = []

    def by_doi(doi):
        asked.append(doi)
        return RECORD if doi == DOI else None
    report = report_of(title)
    outcome = completion.complete(report, SPEC, fetch=no_doi, fetch_doi=by_doi,
                                  catalogue_doi=f"https://doi.org/{DOI}")
    assert asked == [DOI] and outcome["key"] == completion.BY_INDEX_DOI
    assert looked_up(report)["publication_doi"]["value"] == DOI
    assert looked_up(report)["publication_doi"]["quote"] == title["quote"]
    # A DOI the paper cites, read as its own, is never asked before the index's.
    asked.clear()
    cited = read("publication_doi", "10.5281/zenodo.123", "doi:10.5281/zenodo.123")
    report = report_of(title, cited)
    outcome = completion.complete(report, SPEC, fetch=no_doi, fetch_doi=by_doi,
                                  catalogue_doi=DOI)
    assert asked == [DOI] and outcome["key"] == completion.BY_INDEX_DOI
    # An index DOI the catalogue does not hold gives way to the printed one.
    asked.clear()
    printed = read("publication_doi", DOI, f"doi:{DOI}")
    report = report_of(title, printed)
    outcome = completion.complete(report, SPEC, fetch=no_doi, fetch_doi=by_doi,
                                  catalogue_doi="10.1000/unknown")
    assert asked == ["10.1000/unknown", DOI]
    assert outcome["key"] == completion.BY_READ_DOI


def test_an_unreachable_catalogue_is_asked_no_more_in_the_run():
    def down(_key):
        raise urllib.error.URLError("timed out")
    fetch, asked = looked(RECORD)
    first = report_of(read("publication_title", TITLE), *AUTHORS)
    assert completion.complete(first, SPEC, fetch=down)["outcome"] == "offline"
    second = report_of(read("publication_title", TITLE), *AUTHORS)
    assert completion.complete(second, SPEC, fetch=fetch)["outcome"] == "offline"
    assert asked == [] and looked_up(second) == {}


def test_an_answer_with_an_error_is_no_reason_to_stop_asking():
    def refused(_key):
        raise urllib.error.HTTPError("u", 503, "busy", {}, io.BytesIO(b""))
    report = report_of(read("publication_title", TITLE), *AUTHORS)
    assert completion.complete(report, SPEC, fetch=refused)["outcome"] == "error"
    assert not completion.OFFLINE.is_set()
    fetch, asked = looked(RECORD)
    completion.complete(report, SPEC, fetch=fetch)
    assert asked == [TITLE]


def test_a_doi_the_catalogue_does_not_hold_is_no_hit_not_an_error(monkeypatch):
    def missing(_url):
        raise urllib.error.HTTPError("u", 404, "not found", {}, io.BytesIO(b""))
    monkeypatch.setattr(completion, "_get", missing)
    assert completion.by_doi(DOI) is None
    def busy(_url):
        raise urllib.error.HTTPError("u", 500, "error", {}, io.BytesIO(b""))
    monkeypatch.setattr(completion, "_get", busy)
    with pytest.raises(urllib.error.HTTPError):
        completion.by_doi(DOI)


def test_the_index_doi_is_the_one_the_index_holds_for_this_document():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE DocumentMeta (document INTEGER, doi TEXT)")
    conn.executemany("INSERT INTO DocumentMeta VALUES (?, ?)",
                     [(5, "10.1000/other"), (4, f"https://doi.org/{DOI}"),
                      (6, None)])
    assert completion.index_doi(conn, 4) == DOI
    assert completion.index_doi(conn, 6) is None
    assert completion.index_doi(conn, 7) is None
    # Another profile's DocumentMeta, without a doi column, holds none.
    other = sqlite3.connect(":memory:")
    other.execute("CREATE TABLE DocumentMeta (document INTEGER, ags TEXT)")
    assert completion.index_doi(other, 4) is None


# Promise: the run's database is opened by its path, read-only, for the index
# DOI of one document, AND a database that is not there gives none.
def test_the_index_doi_is_read_from_the_run_database_file(tmp_path):
    db = tmp_path / "run.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE DocumentMeta (document INTEGER, doi TEXT)")
    conn.executemany("INSERT INTO DocumentMeta VALUES (?, ?)",
                     [(5, "10.1000/other"), (4, f"https://doi.org/{DOI}")])
    conn.commit()
    conn.close()
    assert completion._index_doi_in(db, 4) == DOI
    assert completion._index_doi_in(db, 6) is None
    # the failure by construction: no database where the run says it is
    assert completion._index_doi_in(tmp_path / "missing.db", 4) is None
    assert not (tmp_path / "missing.db").exists()


def test_the_completer_hands_the_run_database_to_the_profile():
    got = {}

    class Profile:
        def component(self, module, attr):
            def complete(report, spec, **kwargs):
                got.update(kwargs)
            return complete if (module, attr) == ("completion",
                                                  "complete") else None
    runner.make_completer(Profile(), Path("run.db"))(report_of(), SPEC)
    assert got == {"db": Path("run.db")}


def test_without_a_given_index_doi_the_run_database_is_asked(monkeypatch):
    seen = []
    monkeypatch.setattr(completion, "_index_doi_in",
                        lambda db, document: seen.append((db, document)) or DOI)
    by_doi, asked = looked(RECORD)
    report = report_of(read("publication_title", TITLE))
    outcome = completion.complete(report, SPEC, fetch=no_doi, fetch_doi=by_doi,
                                  db="run.db")
    assert seen == [("run.db", 4)] and asked == [DOI]
    assert outcome["key"] == completion.BY_INDEX_DOI


# -- the front pages (owner decision 2026-11-05) ---------------------------------

def on(row: dict, page: int) -> dict:
    """*row* as read on *page*."""
    return {**row, "provenance": {**row["provenance"], "page": page}}


CITED = "10.1080/14693062.2020.1798734"


def by_index(doi):
    return RECORD if doi == DOI else None


def test_a_field_read_only_off_the_front_pages_is_looked_up(monkeypatch):
    title, year = (read("publication_title", TITLE),
                   read("publication_date", "2018", "Published 2018"))
    cited = on(read("publication_doi", CITED, f"doi:{CITED}"), 29)
    report = report_of(title, *AUTHORS, year, cited)
    outcome = completion.complete(report, SPEC, fetch=no_doi,
                                  fetch_doi=by_index, catalogue_doi=DOI)
    # The authors come from the record the DOI found whatever the front
    # pages print (`catalogue_first_fields`).
    assert outcome["filled"] == ["publication_doi", "publication_title",
                                 "publication_author", "publication_date"]
    assert looked_up(report)["publication_doi"]["value"] == DOI
    # the failure by construction: with no field named by the rule, the same
    # DOI on the title page is the document's own and is not looked up
    # (nor is the catalogue asked for what it adds, where it adds nothing)
    monkeypatch.setattr(completion, "first_fields", lambda: ())
    front = report_of(title, *AUTHORS, year, on(cited, 1))
    with rules.overlaid(catalogue_adds=[]):
        outcome = completion.complete(front, SPEC, fetch=no_doi,
                                      fetch_doi=by_index, catalogue_doi=DOI)
    assert outcome is None and looked_up(front) == {}


def test_a_field_looked_up_already_is_not_looked_up_again():
    report = report_of(read("publication_title", TITLE), *AUTHORS)
    completion.complete(report, SPEC, fetch=looked(RECORD)[0])
    assert set(looked_up(report)) == {"publication_doi", "publication_date"}
    # The DOI the record found by the title gave is no key to the catalogue,
    # so the authors are not asked by it either.
    fetch, asked = looked(RECORD)
    assert completion.complete(report, SPEC, fetch=fetch,
                               fetch_doi=fetch) is None
    assert asked == []
    # the failure by construction: without the rows looked up it is asked
    fresh = report_of(*[row for row in report.tuples
                        if not row.get("catalogue")])
    assert completion.complete(fresh, SPEC, fetch=fetch)["outcome"] == "taken"
    assert asked == [TITLE]


def test_the_record_is_found_by_the_title_of_the_front_pages():
    other = on(read("publication_title", "Net Zero by 2050 (IEA)"), 12)
    report = report_of(read("publication_title", TITLE), other, on(other, 13),
                       *AUTHORS)
    fetch, asked = looked(RECORD)
    completion.complete(report, SPEC, fetch=fetch, fetch_doi=lambda doi: None)
    assert asked == [TITLE]
    # the failure by construction: without the title page's reading, the
    # other work's title is the key
    fetch, asked = looked(RECORD)
    completion.complete(report_of(other, on(other, 13), *AUTHORS), SPEC,
                        fetch=fetch, fetch_doi=lambda doi: None)
    assert asked == ["Net Zero by 2050 (IEA)"]


def test_the_record_is_found_by_the_doi_of_the_front_pages():
    title = read("publication_title", TITLE)
    own = read("publication_doi", DOI, f"doi:{DOI}")
    cited = on(read("publication_doi", CITED, f"doi:{CITED}"), 20)
    by_doi, asked = looked(RECORD)
    completion.complete(report_of(title, own, cited, on(cited, 21), *AUTHORS),
                        SPEC, fetch=no_doi, fetch_doi=by_doi)
    assert asked == [DOI]
    # the failure by construction: read twice, the cited DOI is the key
    # where the front pages print none
    by_doi, asked = looked(RECORD)
    completion.complete(report_of(title, cited, on(cited, 21), *AUTHORS),
                        SPEC, fetch=no_doi, fetch_doi=by_doi)
    assert asked == [CITED]


def test_a_record_the_title_finds_is_matched_against_the_front_page_authors():
    one = read("publication_author", "A. Smith", "A. Smith, University")
    others = [on(read("publication_author", name, f"{name} et al."), 12)
              for name in ("Carl Weber", "Dora Lang")]
    found = record("Alice Smith", "Xavier Roe")
    report = report_of(read("publication_title", TITLE), one, *others)
    completion.complete(report, SPEC, fetch=looked(found)[0],
                        fetch_doi=lambda doi: None)
    assert set(looked_up(report)) == {"publication_doi", "publication_date"}
    # the failure by construction: the same three names on the front page
    # ask for two family names, and only one of them stands in the record
    report = report_of(read("publication_title", TITLE), one,
                       *[on(row, 1) for row in others])
    outcome = completion.complete(report, SPEC, fetch=looked(found)[0],
                                  fetch_doi=lambda doi: None)
    assert outcome["outcome"] == "authors" and looked_up(report) == {}


# -- the catalogue is a step of the flow (owner decision 2026-11-11) --

def test_the_catalogue_runs_where_its_box_is_on_and_not_otherwise(
        monkeypatch):
    from docpipe.extraction import flow as flow_map
    from docpipe.profile import load_profile
    scenarios = load_profile("scenarios")
    shipped = flow_map.tree_of(scenarios)
    assert runner.make_completer(scenarios) is not None
    off = [dict(node, off=True) if node.get("box") == "catalogue" else node
           for node in shipped]
    monkeypatch.setattr(flow_map, "tree_of", lambda profile=None: off)
    assert runner.make_completer(scenarios) is None
    gone = [node for node in shipped if node.get("box") != "catalogue"]
    monkeypatch.setattr(flow_map, "tree_of", lambda profile=None: gone)
    assert runner.make_completer(scenarios) is None
    # a profile with no completion has none, whatever the flow says
    monkeypatch.setattr(flow_map, "tree_of", lambda profile=None: shipped)
    assert runner.make_completer(load_profile("kwp")) is None


def test_a_value_set_at_the_catalogue_box_is_the_one_the_lookup_reads():
    from docpipe import rules
    title = read("publication_title", TITLE)
    report = report_of(title, *AUTHORS)
    completion.complete(report, SPEC, fetch=looked(RECORD)[0])
    assert set(looked_up(report)) == {"publication_doi", "publication_date"}
    report = report_of(title, *AUTHORS)
    box = {"id": "catalogue", "box": "catalogue"}
    with rules.in_step(rules.stepped(
            box, {"catalogue_fills": ["publication_doi"]})):
        completion.complete(report, SPEC, fetch=looked(RECORD)[0])
    assert set(looked_up(report)) == {"publication_doi"}


def test_the_catalogue_stands_once_after_compute_at_the_end():
    from docpipe.extraction import flow as flow_map
    from docpipe.profile import load_profile
    from docpipe.rules import step_kind
    scenarios = load_profile("scenarios")
    shipped = flow_map.tree_of(scenarios)
    known = flow_map.known_rules(scenarios)
    assert flow_map.problems(shipped, known, scenarios) == []
    box = next(node for node in shipped if node.get("box") == "catalogue")
    twice = shipped + [dict(box, id="catalogue_2")]
    assert any("catalogue stands once" in one["message"]
               for one in flow_map.problems(twice, known, scenarios))
    first = [node for node in shipped if node is not box]
    at = next(i for i, node in enumerate(first)
              if step_kind(node) == "compute")
    before = first[:at] + [box] + first[at:]
    assert any("stand in this order" in one["message"]
               for one in flow_map.problems(before, known))


# -- the institutions of the authors (owner decision 2026-11-25) --------------
#
# The institutions a record's authors belong to are added as organisations
# beside the ones the publication prints, each once with which institution
# the catalogue says it is, from the record that is taken: the one a DOI of
# the publication found, AND the one its title found where no DOI found one
# ("wenn es das einzige ist, was wir haben dann auch das"), AND not from a
# record the title found whose authors are not the publication's, AND not
# where the rule `catalogue_adds` names no field, AND once: a second pass
# adds none again.

IIASA = {"id": "https://openalex.org/I1317774081",
         "ror": "https://ror.org/02wfhk785", "type": "nonprofit",
         "display_name": "International Institute for Applied Systems "
                         "Analysis"}
NIES = {"id": "https://openalex.org/I2",
        "display_name": "National Institute for Environmental Studies"}


def affiliated() -> dict:
    found = record("Jingyu Liu", "Shinichiro Fujimori")
    found["authorships"][0]["institutions"] = [IIASA, NIES]
    found["authorships"][1]["institutions"] = [IIASA, {"display_name": ""}]
    return found


def organisations(report) -> list:
    return [row for row in report.tuples
            if row["parameter"] == "study_organisation"]


def test_the_institutions_of_the_authors_are_added_beside_the_printed_ones():
    printed = read("study_organisation", "IIASA", "written at IIASA")
    report = report_of(read("publication_title", TITLE), *AUTHORS, printed)
    outcome = completion.complete(report, SPEC, fetch=no_doi,
                                  fetch_doi=lambda doi: affiliated(),
                                  catalogue_doi=DOI)
    rows = organisations(report)
    assert [row["value"] for row in rows] == [
        "IIASA", IIASA["display_name"], NIES["display_name"]]
    assert rows[0] is printed and "catalogue" not in rows[0]
    assert rows[1]["catalogue"]["institution"] == {
        "id": IIASA["id"], "ror": IIASA["ror"]}
    assert rows[2]["catalogue"]["institution"] == {"id": NIES["id"]}
    assert outcome["added"] == ["study_organisation"]
    assert trust(rows[1])["level"] == LEVEL_D
    # once: a second pass asks nothing and adds none again
    assert completion.complete(report, SPEC, fetch=no_doi, fetch_doi=no_doi,
                               catalogue_doi=DOI) is None
    assert len(organisations(report)) == 3


def test_the_record_the_title_finds_adds_them_where_no_doi_finds_one():
    report = report_of(read("publication_title", TITLE), *AUTHORS)
    outcome = completion.complete(report, SPEC,
                                  fetch=lambda title: affiliated(),
                                  fetch_doi=lambda doi: None)
    rows = organisations(report)
    assert [row["value"] for row in rows] == [
        IIASA["display_name"], NIES["display_name"]]
    assert all(row["catalogue"]["key"] == completion.BY_TITLE
               for row in rows)
    assert rows[0]["catalogue"]["institution"] == {
        "id": IIASA["id"], "ror": IIASA["ror"]}
    assert outcome["added"] == ["study_organisation"]
    # once: a second pass asks nothing and adds none again
    asked = []
    assert completion.complete(
        report, SPEC, fetch=lambda title: asked.append(title),
        fetch_doi=lambda doi: asked.append(doi)) is None
    assert asked == [] and len(organisations(report)) == 2
    # the record a DOI finds goes before the one the title would find
    other = record("Jingyu Liu", "Shinichiro Fujimori")
    other["authorships"][0]["institutions"] = [
        {"id": "https://openalex.org/I9", "display_name": "Another House"}]
    report = report_of(read("publication_title", TITLE), *AUTHORS)
    completion.complete(report, SPEC, fetch=lambda title: other,
                        fetch_doi=lambda doi: affiliated(),
                        catalogue_doi=DOI)
    assert [row["value"] for row in organisations(report)] == [
        IIASA["display_name"], NIES["display_name"]]


def test_the_institutions_are_added_only_from_a_record_taken_and_by_the_rule():
    # the failures by construction: the title finds a record whose authors
    # are not the ones read, which is not taken
    strangers = record("Nobody Known", "Someone Else")
    strangers["authorships"][0]["institutions"] = [IIASA]
    report = report_of(read("publication_title", TITLE), *AUTHORS)
    outcome = completion.complete(report, SPEC,
                                  fetch=lambda title: strangers,
                                  fetch_doi=lambda doi: None)
    assert outcome["outcome"] == "authors" and organisations(report) == []
    # the rule names no field
    report = report_of(read("publication_title", TITLE), *AUTHORS)
    with rules.overlaid(catalogue_adds=[]):
        outcome = completion.complete(report, SPEC, fetch=no_doi,
                                      fetch_doi=lambda doi: affiliated(),
                                      catalogue_doi=DOI)
    assert organisations(report) == [] and outcome["added"] == []
    # a record whose authors belong to no institution adds none
    report = report_of(read("publication_title", TITLE), *AUTHORS)
    outcome = completion.complete(report, SPEC, fetch=no_doi,
                                  fetch_doi=lambda doi: RECORD,
                                  catalogue_doi=DOI)
    assert organisations(report) == [] and outcome["added"] == []


def test_two_institutions_of_one_name_keep_each_their_own_identity():
    found = record("Jingyu Liu")
    found["authorships"][0]["institutions"] = [
        {"id": "https://openalex.org/I7", "display_name": "Energy Institute"},
        {"id": "https://openalex.org/I8", "display_name": "Energy Institute"},
        {"id": "https://openalex.org/I7", "display_name": "Energy Institute"}]
    assert completion.institutions_of(found) == [
        ("Energy Institute", {"id": "https://openalex.org/I7"}),
        ("Energy Institute", {"id": "https://openalex.org/I8"})]
