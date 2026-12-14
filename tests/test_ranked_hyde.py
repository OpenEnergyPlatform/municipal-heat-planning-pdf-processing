"""A field's pieces are ordered with HyDE sentences and not with its
label: one written for each document by the model, from the field's label,
description and list names AND from what the document says of itself (its
municipality or title), AND its label only where no sentence could be
written; the sentence of a list parameter is written with the names of its
list (owner decisions 2026-11-05, 2026-11-08 and 2026-11-09)."""
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from docpipe.extraction import runner
from docpipe.extraction.spec import load as load_spec
from docpipe.extraction.addressed import Orders, Plan
from docpipe.extraction.pipeline import Source
from profiles.scenarios import extraction as scenarios_extraction

SPEC = load_spec(json.loads(
    (Path(__file__).resolve().parent.parent / "profiles" / "scenarios"
     / "extraction_spec.json").read_text(encoding="utf-8")))
BY_URI = {parameter.uri: parameter for parameter in SPEC.parameters}
TITLE = BY_URI["publication_title"]
DIVISION = BY_URI["study_sector_division"]
PLAN = Plan(151, [Source("table", 7, "| A | B |\n| --- | --- |\n| x | 1 |",
                         {"document_id": 151, "page": 2}),
                  Source("section", 55052, "Emissions by sector follow the CRF.",
                         {"document_id": 151, "page": 3})], {}, 8)


def ordering():
    """An order of the pieces that puts the section first, and the
    sentences it was asked with."""
    asked = []

    def order(document_id, sentences, chunks):
        asked.append(list(sentences))
        return sorted(chunks, key=lambda c: c.passage.kind != "section")
    return order, asked


def order_of(order, probes=None) -> list:
    got = Orders(order, probes or (lambda parameter, document: []),
                 None)(PLAN, [DIVISION], 8)
    return got[DIVISION.uri]


def test_the_pieces_are_ordered_with_the_sentences_and_all_kept():
    order, asked = ordering()
    sentence = "Emissions are reported by sector following the CRF."
    out = order_of(order, lambda parameter, document: [sentence])
    assert asked == [[sentence]]
    # The piece the order put first, the other after it, none left out.
    assert [key[:2] for key in out] == [("section", 55052), ("table", 7)]


def test_without_a_sentence_the_order_falls_back_to_the_label():
    order, asked = ordering()
    order_of(order, lambda parameter, document: [])
    order_of(order)
    assert asked == [[DIVISION.label], [DIVISION.label]]


def test_every_field_is_written_per_document_with_what_it_says_of_itself():
    written = []

    def write(parameter, context):
        written.append((parameter.uri, context))
        return [f"{parameter.uri} {context}"]
    probes = runner.make_seek_probes(
        lambda document: {"name": f"Paper {document}"}, write)
    assert probes(TITLE, 4) != probes(TITLE, 28)
    # the failure by construction: a field about the values, not about the
    # document, is written for each document all the same
    assert probes(DIVISION, 4) != probes(DIVISION, 28)
    assert written == [("publication_title", {"name": "Paper 4"}),
                       ("publication_title", {"name": "Paper 28"}),
                       ("study_sector_division", {"name": "Paper 4"}),
                       ("study_sector_division", {"name": "Paper 28"})]


def test_a_list_parameter_is_written_with_its_names_a_string_one_without():
    names = runner.phrase_payload(DIVISION).get("names") or []
    assert len(names) == len(DIVISION.vocabulary)
    assert "names" not in runner.phrase_payload(TITLE)
    assert runner.phrase_payload(TITLE, {"name": "Paper 4"})["document"] == {
        "name": "Paper 4"}


# Promise (owner decision 2026-12-14, on the search sentences of the scenario
# harvest m9, which read "The author of the publication ... is John Doe."):
# the request for a field's sentence shows the example the spec gives of the
# field where the step that writes the sentences has the rule
# `field_example` on, AND not where it has not, whose request stays as it
# was; AND it does so whichever step asks the sentence; AND the prompt says
# what the example is only to a request that carries it; AND the scenario
# profile's step has the rule on, kwp's not.
def sentences_step(**own) -> dict:
    return {"id": "sentences", "box": "ask", "preset": "sentences",
            "rules": {"temperature": 0, "max_tokens": 300, **own}}


def test_a_field_s_sentence_is_shown_the_field_s_example_where_its_step_says():
    from docpipe import prompts
    from docpipe.extraction import thread
    from docpipe.profile import load_profile
    author = BY_URI["publication_author"]
    shown = runner.phrase_payload(author, {"name": "Paper 4"},
                                  sentences_step(field_example=True))
    assert shown["example"]["line"] == author.example["source"]
    # the failure by construction: the step does not say so, and the
    # request is the one it was
    bare = runner.phrase_payload(author, {"name": "Paper 4"},
                                 sentences_step())
    assert "example" not in bare
    assert bare == {key: value for key, value in shown.items()
                    if key != "example"}
    prompt = prompts.load(runner.PHRASE_PROMPT_ID, load_profile("scenarios"))
    told = thread.cut(prompt)
    assert '"example"' in told.system(shown.keys()).text
    assert '"example"' not in told.system(bare.keys()).text
    assert '"example"' in runner.phrase_told(prompt)


def test_the_example_is_shown_whichever_step_asks_the_sentence():
    from docpipe import rules
    author = BY_URI["publication_author"]
    step = sentences_step(field_example=True)
    # the box that orders the chunks of a field of the whole document asks
    # the sentence from its own step, which sets no such rule
    with rules.in_step(rules.stepped({"id": "document_order",
                                      "box": "order"}, {})):
        assert "example" in runner.phrase_payload(author, None, step)
        # the failure by construction: read with the asking step's values
        # alone, the rule is off there
        assert rules.get("field_example") is False
    # and a step that sets it does not show it for a step that does not
    with rules.in_step(rules.stepped({"id": "document_fields", "box": "ask"},
                                     {"field_example": True})):
        assert "example" not in runner.phrase_payload(
            author, None, sentences_step(field_example=False))


def test_the_scenario_profile_shows_the_example_at_its_sentences_and_kwp_not():
    from docpipe.extraction import blocks, flow
    from docpipe.profile import load_profile

    def step_of(name: str) -> dict:
        return next(node for node, _frames
                    in flow.walk(flow.tree_of(load_profile(name)))
                    if blocks.target_of(node) == "chunk_order")
    assert step_of("scenarios")["rules"].get("field_example") is True
    assert not step_of("kwp")["rules"].get("field_example")


def test_a_publication_says_its_title_from_the_index():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE DocumentMeta (document INTEGER, title TEXT)")
    conn.executemany("INSERT INTO DocumentMeta VALUES (?, ?)",
                     [(5, "Another paper"), (4, " Net zero by 2050 ")])
    assert scenarios_extraction.document_context(conn, 4) == {
        "name": "Net zero by 2050"}
    assert scenarios_extraction.document_context(conn, 6) == {}
    assert scenarios_extraction.document_context(
        sqlite3.connect(":memory:"), 4) == {}


# Promise: the run's database is opened by its path, read-only, for what a
# document says of itself, AND without a database or without the profile's
# function the context is {}.
def test_the_document_context_is_read_from_the_run_database_file(tmp_path):
    db = tmp_path / "run.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE DocumentMeta (document INTEGER, title TEXT)")
    conn.execute("INSERT INTO DocumentMeta VALUES (4, 'Net zero by 2050')")
    conn.commit()
    conn.close()
    context_of = runner.document_context_of(
        db, scenarios_extraction.document_context)
    assert context_of(4) == {"name": "Net zero by 2050"}
    assert context_of(6) == {}

    def writes(conn, document_id):
        conn.execute("CREATE TABLE written (x)")
    with pytest.raises(sqlite3.OperationalError):
        runner.document_context_of(db, writes)(4)
    # the failure by construction: no database, no function of the profile
    assert runner.document_context_of(
        None, scenarios_extraction.document_context)(4) == {}
    assert runner.document_context_of(db, None)(4) == {}


# Promise: the request that writes a search sentence goes into the trace of
# the document that asked for it, as `phrase_ask` with its tokens, AND each
# document asks its own.
def test_a_search_sentence_request_is_traced_for_its_document(monkeypatch):
    events = []
    monkeypatch.setattr(
        runner.trace, "event",
        lambda kind, document=None, /, **fields: events.append(
            (kind, document, fields.get("prompt_tokens"))))
    said = "Emissions are reported by CRF sector."
    reply = SimpleNamespace(
        choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(
            content=json.dumps({"phrase": said})))],
        usage=SimpleNamespace(prompt_tokens=11, completion_tokens=3))
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
        create=lambda **kwargs: reply)))
    monkeypatch.setattr(runner, "_client", lambda: client)
    probes = runner.make_seek_probes()
    assert probes(DIVISION, 4) == probes(DIVISION, 28) == [said]
    assert [e for e in events if e[0].endswith("_ask")] == [
        ("phrase_ask", 4, 11), ("phrase_ask", 28, 11)]


# Promise: an order is kept under what writes its sentences, AND one kept
# from sentences written otherwise is made again.
def test_an_order_kept_from_sentences_written_otherwise_is_made_again(
        tmp_path):
    order, asked = ordering()

    def made(written):
        Orders(order, lambda parameter, document: ["Sentence."], tmp_path,
               written=written)(PLAN, [DIVISION], 8)
        return len(asked)
    assert made("document:a") == 1
    assert made("document:a") == 1          # kept, not made again
    assert made("document:b") == 2
