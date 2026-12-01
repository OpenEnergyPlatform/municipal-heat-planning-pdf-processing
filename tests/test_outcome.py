"""A step over documents in which every document failed ends with an error
(owner decision 2026-12-01, "Ja, dann scheitern"; docpipe/outcome.py).

The promise, in one sentence: a step that had documents to work on and in
which every one of them failed ends with an error, AND one in which only
some failed ends as before, AND one with no document to work on has not
failed; for Stages 1 to 3, the merge, the database, the embed step, the sync
and the re-embedding. Each
part has a case that breaks it by construction: the step as it was, which
ended with 0 over nothing (the rehearsal of 2026-12-01, whose layout made
none of its PDFs and whose later steps all ended with 0).
"""
from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import faiss
import pytest

from docpipe import outcome
from docpipe.artifacts import DOCUMENT_JSON
from docpipe.chunking import database
from docpipe.chunking import pipeline as chunking
from docpipe.preprocessing import pipeline as preprocessing
from docpipe.window import Window

from test_nothing_cut_index import corpus, document


# -- the rule -------------------------------------------------------------------

def test_a_step_in_which_every_document_failed_ends_with_an_error():
    with pytest.raises(outcome.EveryDocumentFailed):
        outcome.check("step", {"a": False, "b": False})


def test_a_step_in_which_some_failed_or_none_was_there_goes_on():
    outcome.check("step", {"a": False, "b": True})
    outcome.check("step", {})


# -- Stages 1 to 3 ------------------------------------------------------------------

def stages_1_to_3(tmp_path, monkeypatch, done, single=False) -> int:
    """The exit code of `python -m docpipe.preprocessing` over a folder (or
    one PDF) whose run gave *done*."""
    source = tmp_path / ("plan.pdf" if single else "pdfs")
    tmp_path.mkdir(parents=True, exist_ok=True)
    if single:
        source.write_bytes(b"%PDF")
    else:
        source.mkdir()
    monkeypatch.setattr(preprocessing, "run", lambda **kwargs: done)
    monkeypatch.setattr(sys, "argv", ["docpipe.preprocessing", str(source),
                                      str(tmp_path / "out")])
    with pytest.raises(SystemExit) as ended:
        preprocessing.main()
    return ended.value.code


def test_stages_1_to_3_end_with_an_error_where_every_pdf_failed(tmp_path,
                                                                 monkeypatch):
    assert stages_1_to_3(tmp_path, monkeypatch,
                         {"a.pdf": None, "b.pdf": None}) == 1


def test_stages_1_to_3_go_on_where_one_pdf_came_through(tmp_path, monkeypatch):
    assert stages_1_to_3(tmp_path, monkeypatch,
                         {"a.pdf": None, "b.pdf": {"pages": 3}}) == 0
    # A folder without a PDF has not failed.
    assert stages_1_to_3(tmp_path / "empty", monkeypatch, {}) == 0


def test_one_pdf_that_failed_ends_with_an_error(tmp_path, monkeypatch):
    assert stages_1_to_3(tmp_path, monkeypatch, None, single=True) == 1
    # By construction: the same PDF with a result ends with 0.
    assert stages_1_to_3(tmp_path / "ok", monkeypatch, {"sections": []},
                         single=True) == 0


# -- the merge, the database and the embed step --------------------------------------

def folders(root, *names):
    for name in names:
        merged = root / name / DOCUMENT_JSON
        merged.parent.mkdir(parents=True)
        merged.write_text(json.dumps(document()), encoding="utf-8")
    return root


def test_the_database_says_which_documents_it_took(tmp_path):
    db, _doc_id = corpus(tmp_path, document())      # holds plan.pdf
    root = folders(tmp_path / "processed", "plan", "stray")
    assert database.update_database(db, root) == {"plan": True,
                                                  "stray": False}


def test_a_database_with_a_row_for_none_of_the_documents_ends_the_step(
        tmp_path):
    db, _doc_id = corpus(tmp_path, document())
    root = folders(tmp_path / "processed", "stray", "other")
    with pytest.raises(outcome.EveryDocumentFailed):
        chunking.run(root, db, tmp_path / "faiss.index", step="db")
    # By construction: as the step was, it ended over both without a word
    # of them in the database.
    assert database.update_database(db, root) == {"stray": False,
                                                  "other": False}


def embed_step(tmp_path, monkeypatch, saved: list, *names) -> None:
    """The embed step over the folders *names*, with nothing open to embed
    in any of them; what it saved goes into *saved*."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    db, _doc_id = corpus(tmp_path, document())      # holds plan.pdf
    root = folders(tmp_path / "processed", *names)
    index = faiss.IndexIDMap(faiss.IndexFlatIP(4))
    monkeypatch.setattr(chunking, "load_embedder", lambda name: SimpleNamespace(
        text_only=False, window=lambda: Window(limit=100)))
    monkeypatch.setattr(chunking, "load_or_create_index",
                        lambda path: (index, 0))
    monkeypatch.setattr(chunking, "save_index",
                        lambda idx, path: saved.append("index"))
    monkeypatch.setattr(chunking, "note_embedding", lambda *a: None)
    monkeypatch.setattr(chunking, "build_embedding_inputs", lambda *a: [])
    chunking.run(root, db, tmp_path / "faiss.index", step="embed")


def test_an_embed_step_where_no_document_has_a_row_ends_after_saving(
        tmp_path, monkeypatch):
    saved: list = []
    with pytest.raises(outcome.EveryDocumentFailed):
        embed_step(tmp_path, monkeypatch, saved, "stray", "other")
    assert saved == ["index"]          # the index first, then the end
    # By construction: one document with its row, and the step goes on.
    saved.clear()
    embed_step(tmp_path / "with_plan", monkeypatch, saved, "plan", "stray")
    assert saved == ["index"]


def test_a_merge_in_which_every_document_failed_ends_the_step(tmp_path,
                                                             monkeypatch):
    monkeypatch.setattr(chunking, "merge_batch",
                        lambda root, force=False: {"a": False, "b": False})
    monkeypatch.setattr(chunking, "ask_all", lambda root: {})
    with pytest.raises(outcome.EveryDocumentFailed):
        chunking.run(tmp_path, tmp_path / "corpus.db", tmp_path / "faiss.index",
                     step="merge")
    # By construction: one document merged, and the step goes on.
    monkeypatch.setattr(chunking, "merge_batch",
                        lambda root, force=False: {"a": False, "b": True})
    chunking.run(tmp_path, tmp_path / "corpus.db", tmp_path / "faiss.index",
                 step="merge")


def empty_index(path):
    faiss.write_index(faiss.IndexIDMap(faiss.IndexFlatIP(4)), str(path))
    return path


def test_a_sync_where_no_document_has_a_row_ends_before_an_index_is_touched(
        tmp_path):
    from docpipe.chunking.sync import run_sync
    db, _doc_id = corpus(tmp_path, document())      # holds plan.pdf
    index = empty_index(tmp_path / "faiss.index")
    root = folders(tmp_path / "processed", "stray", "other")
    with pytest.raises(outcome.EveryDocumentFailed):
        run_sync(root, db, [index])
    # A dry run only counts.
    assert sorted(run_sync(root, db, [index], dry_run=True).unregistered) == [
        "other", "stray"]
    # By construction: one document with its row, and the sync goes on.
    with_plan = folders(tmp_path / "with_plan", "plan", "stray")
    assert run_sync(with_plan, db, [index]).unregistered == ["stray"]


def test_a_reembedding_where_no_document_has_a_row_ends_after_saving(tmp_path):
    from docpipe.chunking.reembed import record_path, run_reembed
    from test_reembed import Fake
    db, _doc_id = corpus(tmp_path, document())      # holds plan.pdf
    target = tmp_path / "new.index"
    root = folders(tmp_path / "processed", "stray", "other")
    with pytest.raises(outcome.EveryDocumentFailed):
        run_reembed(root, db, target, embedder=Fake())
    assert target.exists() and record_path(target).exists()
