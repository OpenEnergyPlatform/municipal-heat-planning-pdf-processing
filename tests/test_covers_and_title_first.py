"""
test_covers_and_title_first.py: the pages put in front of a publication are
set aside, not deleted, and the harvest says what a publication is called
before its list of works is used (owner decision 2026-12-14).

Promises, each with a case that breaks it by construction:

1. The database keeps each cover of a merged document as a row of Covers,
   with its heading, its text and its page, in their order, AND none of
   them as a section; a document's covers that stand as they were keep
   their rows, AND changed ones are written anew; a database of an older
   format gains the table; a cover is fetched like any passage.
2. Where the DOI the corpus index holds finds the publication's record, the
   first entry of the list of works describes it with the record's title,
   AND no request asks its title or its DOI, AND the step that asks the
   fields of the whole document does not ask the title again.
3. Else one request asks the DOI and one the title, over the title page AND
   the covers; the title read is a value of its field with its line as the
   quote, of this publication, AND the list of works describes it with it;
   neither field is asked again.
4. A title whose words do not stand in the line it names holds not: the
   list then says "this publication" alone, AND the title is asked with the
   other fields of the whole document.
5. The title of the record a DOI read finds goes before the title read.
6. Without the step the list says "this publication" alone, never the first
   line of the first page.
"""
from __future__ import annotations

import copy
import json
import sqlite3

import pytest

from docpipe import rules
from docpipe.chunking import database
from docpipe.extraction import addressed, fields
from docpipe.extraction import flow as flow_map
from docpipe.extraction.pipeline import Source
from docpipe.inference import db as inference_db
from docpipe.profile import load_profile
from docpipe.store import schema as store_schema
from profiles.scenarios import completion

from test_addressed import SCENARIOS, Model, plan_of, reader_of

TITLE = SCENARIOS.by_uri["publication_title"]
DOI = SCENARIOS.by_uri["publication_doi"]


@pytest.fixture(autouse=True)
def one_pass():
    with rules.overlaid(find_again_below=0):
        yield


# -- 1. the database -----------------------------------------------------------

def merged_with(tmp_path, name, covers, sections=None):
    results = tmp_path / "processed" / name / "results"
    results.mkdir(parents=True, exist_ok=True)
    (results / "document.json").write_text(json.dumps({
        "sections": sections or [{"title": "Abstract", "content": "We model",
                                  "page_number": 2, "tables": [],
                                  "figures": [], "segments": []}],
        **({"cover": covers} if covers is not None else {})}),
        encoding="utf-8")


def database_of(tmp_path, *names):
    db = tmp_path / "corpus.db"
    with sqlite3.connect(db) as conn:
        store_schema.apply(conn)
        conn.executemany("INSERT INTO Documents (filename) VALUES (?)",
                         [(f"{name}.pdf",) for name in names])
    return db


COVERS = [{"title": "LETTER • OPEN ACCESS", "content": "You may also like",
           "page_number": 1},
          {"title": "Ratcheting ambition",
           "content": ["To cite this article: Holz et al",
                       "DOI 10.1088/1748-9326/aac0c1"], "page_number": 1}]


def rows(db, table="Covers"):
    with sqlite3.connect(db) as conn:
        if table == "Covers":
            return conn.execute(
                "SELECT id, document, cover_number, title, content, "
                "page_number FROM Covers ORDER BY id").fetchall()
        return conn.execute(f"SELECT title FROM {table}").fetchall()


def test_the_database_keeps_the_covers_apart_from_the_sections(tmp_path):
    merged_with(tmp_path, "paper", COVERS)
    merged_with(tmp_path, "plain", None)
    db = database_of(tmp_path, "paper", "plain")
    database.update_database(db, tmp_path / "processed")
    held = rows(db)
    assert [(r[2], r[3], r[4], r[5]) for r in held] == [
        (0, "LETTER • OPEN ACCESS", "You may also like", 1),
        (1, "Ratcheting ambition",
         "To cite this article: Holz et al\nDOI 10.1088/1748-9326/aac0c1",
         1)]
    assert {r[1] for r in held} == {1}
    # none of them is a section, so nothing embeds or searches them
    assert rows(db, "Sections") == [("Abstract",), ("Abstract",)]


def test_covers_that_stand_as_they_were_keep_their_rows(tmp_path):
    merged_with(tmp_path, "paper", COVERS)
    db = database_of(tmp_path, "paper")
    database.note_covers(db, tmp_path / "processed")
    before = rows(db)
    assert database.note_covers(db, tmp_path / "processed") \
        == {"documents": 0, "covers": 0}
    assert rows(db) == before
    # the failure by construction: a cover that changed is written anew
    changed = copy.deepcopy(COVERS)
    changed[0]["content"] = "Related content"
    merged_with(tmp_path, "paper", changed)
    database.note_covers(db, tmp_path / "processed")
    after = rows(db)
    assert after[0][4] == "Related content"
    assert {r[0] for r in after}.isdisjoint({r[0] for r in before})


def test_an_older_database_gains_the_table_and_a_cover_is_fetched(tmp_path):
    db = tmp_path / "old.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE Documents (id INTEGER PRIMARY KEY, "
                     "filename TEXT)")
        assert "Covers" not in store_schema.tables(conn)
        store_schema.migrate(conn)
        assert "Covers" in store_schema.tables(conn)
        conn.execute("INSERT INTO Documents (filename) VALUES ('a.pdf')")
        conn.execute("INSERT INTO Covers (document, cover_number, title, "
                     "content, page_number) VALUES (1, 0, 'T', 'Text', 1)")
        conn.row_factory = sqlite3.Row
        got = inference_db.fetch_owner_content(conn, "cover", 1)
        assert (got["text"], got["page_number"], got["document_id"]) \
            == ("Text", 1, 1)
        assert inference_db.fetch_owner_content(conn, "cover", 2) is None


# -- 2. to 6. the title before the list of works --------------------------------

FIRST_PAGE = (
    Source("section", 1, "LETTER • OPEN ACCESS\n"
                         "Ratcheting ambition to limit warming\n"
                         "to 1.5 °C – trade-offs\nChristian Holz",
           {"document_id": 7, "page": 1}),
    Source("section", 20, "Our scenarios are Central and High.",
           {"document_id": 7, "page": 3, "section_title": "4 Results"}))
COVER = Source("cover", 5, "To cite this article: Christian Holz et al 2018 "
                           "Environ Res Lett 13 064028\n"
                           "https://doi.org/10.1088/1748-9326/aac0c1\n"
                           "View the article online for updates",
               {"document_id": 7, "page": 1})
RECORD = {"display_name": "Ratcheting ambition to limit warming to "
                          "1.5 °C–trade-offs between emission reductions",
          "doi": "https://doi.org/10.1088/1748-9326/aac0c1"}


def lines_of(payload, key):
    return [line for line in payload.get(key) or () if isinstance(line, str)]


def first_pages_asks(model) -> list:
    """(field, payload) of the requests the step asked: those that show the
    title page or the covers and no search hits."""
    return [(noted.get("parameter"), payload)
            for payload, noted in model.of("docfield")
            if "passages" not in payload]


def asked_again(model) -> list:
    """The fields the step that asks the fields of the whole document asked
    over its search hits."""
    return [noted.get("parameter") for payload, noted in model.of("docfield")
            if "passages" in payload]


def address_of(payload, key, words) -> str:
    line = next(line for line in lines_of(payload, key) if words in line)
    return line.split(" ", 1)[0]


def answers(doi=None, title=None):
    """A docfield reply that finds *doi* and *title* where the step asks
    them, each (block, words of the line, words of the answer)."""
    def reply(payload, noted):
        if "passages" in payload:
            return {"found": []}
        wanted = doi if noted.get("parameter") == DOI.uri else title
        if wanted is None:
            return {"found": []}
        key, line, words = wanted
        if callable(line):
            return line(payload)
        return {"found": [{"at": address_of(payload, key, line),
                           "words": words}]}
    return reply


@pytest.fixture
def catalogue(monkeypatch):
    asked = []

    def by_doi(doi):
        asked.append(doi)
        return RECORD if doi == "10.1088/1748-9326/aac0c1" else None
    monkeypatch.setattr(completion, "by_doi", by_doi)
    monkeypatch.setattr(completion, "offline", lambda: False)
    return asked


def read(model, front=None, tree=None):
    reader = reader_of(model, spec=SCENARIOS, works=SCENARIOS.works,
                       front=(lambda document_id: front or {}),
                       catalogue=completion.record_by_doi,
                       **({"flow": tree} if tree is not None else {}))
    plan = plan_of(*FIRST_PAGE)
    reads = reader(plan, [TITLE, DOI])
    return plan, reads


def values_of(reads, parameter) -> list:
    return [claim for read in reads if read.batch.parameter is parameter
            for claim in read.claims]


def test_a_record_the_index_doi_finds_names_the_publication(catalogue):
    model = Model(docfield=answers())
    plan, reads = read(model, {"doi": "10.1088/1748-9326/aac0c1"})
    assert catalogue == ["10.1088/1748-9326/aac0c1"]
    assert plan.names["work"].entries[0].name \
        == "this publication: " + RECORD["display_name"]
    assert first_pages_asks(model) == []
    # the title is the catalogue step's to give, and asked no further
    assert TITLE.uri in plan.given
    assert all(noted.get("parameter") != TITLE.uri
               for _, noted in model.of("docfield"))
    # the failure by construction: an index DOI the catalogue does not know
    model = Model(docfield=answers())
    plan, _reads = read(model, {"doi": "10.1/unknown"})
    assert [field for field, _ in first_pages_asks(model)] \
        == [DOI.uri, TITLE.uri]
    assert TITLE.uri not in plan.given


def test_the_title_is_read_on_the_title_page_and_the_covers(catalogue):
    model = Model(docfield=answers(
        title=("title_page", "Ratcheting ambition to limit warming",
               "Ratcheting ambition to limit warming")))
    plan, reads = read(model, {"cover": [COVER]})
    asked = first_pages_asks(model)
    assert [field for field, _ in asked] == [DOI.uri, TITLE.uri]
    for _, payload in asked:
        assert any("To cite this article" in line
                   for line in lines_of(payload, "cover"))
        assert any("Ratcheting ambition" in line
                   for line in lines_of(payload, "title_page"))
    title = values_of(reads, TITLE)
    assert [c["value"] for c in title] == [
        "Ratcheting ambition to limit warming"]
    assert "Ratcheting ambition to limit warming" in title[0]["quote"]
    assert title[0]["at"]["owner"] == ["section", 1]
    work = next(option.label for slot in fields.axis_slots(TITLE)
                if slot.name == "work" for option in slot.options
                if option.uri == addressed.THIS_PUBLICATION)
    assert (title[0]["work"], title[0]["work_state"]) \
        == (work, fields.DERIVED)
    # its work decided by the question, asked no further
    assert not [n for _, n in model.of("coord")
                if n.get("parameter") == TITLE.uri]
    assert plan.names["work"].entries[0].name \
        == "this publication: Ratcheting ambition to limit warming"
    # the title is not asked again by the fields of the whole document; the
    # DOI, which the first pages did not print, is
    assert TITLE.uri in plan.given and DOI.uri not in plan.given
    assert asked_again(model) == [DOI.uri]


def test_a_title_may_span_lines_and_stand_on_a_cover(catalogue):
    def two_lines(payload):
        first = address_of(payload, "title_page", "Ratcheting ambition")
        last = address_of(payload, "title_page", "to 1.5 °C")
        return {"found": [{"at": f"{first}-{last}",
                           "words": "Ratcheting ambition to limit warming "
                                    "to 1.5 °C – trade-offs"}]}
    model = Model(docfield=answers(title=("title_page", two_lines, None)))
    plan, reads = read(model, {"cover": [COVER]})
    assert [c["value"] for c in values_of(reads, TITLE)] == [
        "Ratcheting ambition to limit warming to 1.5 °C – trade-offs"]
    # a DOI line of a cover is a value whose passage is the cover
    model = Model(docfield=answers(
        doi=("cover", "doi.org/10.1088", "10.1088/1748-9326/aac0c1")))
    plan, reads = read(model, {"cover": [COVER]})
    doi = values_of(reads, DOI)
    assert doi and doi[0]["at"]["owner"] == ["cover", 5]
    assert DOI.uri in plan.given


def test_a_title_whose_words_do_not_stand_in_its_line_holds_not(catalogue):
    # the failure by construction: words the named line does not print
    model = Model(docfield=answers(
        title=("title_page", "Ratcheting ambition to limit warming",
               "Ratcheting ambitions to limit warming")))
    plan, reads = read(model)
    assert values_of(reads, TITLE) == []
    assert [n.get("asked") for _, n in model.of("follow")] == ["docfield"]
    assert plan.names["work"].entries[0].name == "this publication"
    assert TITLE.uri not in plan.given
    assert sorted(asked_again(model)) == sorted([TITLE.uri, DOI.uri])


def test_the_record_a_doi_read_finds_goes_before_the_title_read(catalogue):
    cover = Source("cover", 5, "DOI 10.1088/1748-9326/aac0c1",
                   {"document_id": 7, "page": 1})
    model = Model(docfield=answers(
        doi=("cover", "DOI 10.1088", "10.1088/1748-9326/aac0c1"),
        title=("title_page", "Ratcheting ambition to limit warming",
               "Ratcheting ambition to limit warming")))
    plan, reads = read(model, {"cover": [cover]})
    assert catalogue == ["10.1088/1748-9326/aac0c1"]
    assert plan.names["work"].entries[0].name \
        == "this publication: " + RECORD["display_name"]
    # the title read is kept as a value of its field all the same
    assert [c["value"] for c in values_of(reads, TITLE)] == [
        "Ratcheting ambition to limit warming"]


def test_without_the_step_the_list_says_this_publication_alone(catalogue):
    tree = copy.deepcopy(flow_map.tree_of(load_profile("scenarios")))
    for node in tree:
        if isinstance(node, dict) and node.get("id") == "publication_title":
            node["off"] = True
    model = Model(docfield=answers())
    plan, _reads = read(model, {"doi": "10.1088/1748-9326/aac0c1"}, tree)
    assert plan.names["work"].entries[0].name == "this publication"
    assert catalogue == [] and plan.given == set()
    # the step on: the same document is described with its title
    model = Model(docfield=answers())
    plan, _reads = read(model, {"doi": "10.1088/1748-9326/aac0c1"})
    assert plan.names["work"].entries[0].name.startswith(
        "this publication: Ratcheting")
