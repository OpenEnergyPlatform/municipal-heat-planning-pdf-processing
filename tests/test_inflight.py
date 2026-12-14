"""Our code keeps the model servers busy (owner request 2026-12-01: "mach die
Optimierungen auch bei der regulären Pipeline, auch da sollten wir keine
Bottlenecks haben"), by three rules in one place, `docpipe.inflight`.

Promises, each with a case that breaks it by construction:

1. A stream of requests (`inflight.each`) keeps its count open: the next goes
   out the moment one is answered, not after the slowest of a batch, AND the
   answers come in the order of the stream, AND a request that raised is
   that item's answer alone, AND a caller that stops reading sends nothing
   more.
2. The requests of one role share one count of places: never more open than
   the count, whatever threads send them, AND a document left alone uses
   every place, not only its share.
3. The largest work starts first: documents by the bytes of what they read,
   chains of requests by their length, AND equal ones keep their order.
4. The embedding keeps its count open across its batches, AND writes the
   same rows, the same vectors under the same ids, as batch after batch did.
5. A page the page index cannot embed costs that page alone, AND a page
   rendered in a worker process is the same PNG, byte for byte, as one
   rendered in this process.
6. Stage 5 asks a document's runs of tables before its figures, the longest
   run first; Stages 4 and 5 take their documents largest first; the context
   sentences ask documents side by side.
7. The structure holds as the code grows, read from the code: every list of
   document folders a stage works through is taken largest first, AND the
   requests a document may have open (LLM_NUM_PARALLEL, VLM_NUM_PARALLEL)
   size nothing but the places of their role, AND no list is sent to a
   server batch after batch outside `inflight.batches`. A place that must
   stay as it is stands on a list below, with its reason.
8. A list written back batch by batch (`inflight.batches`) is one stream
   where the server takes its items alone, AND a batch sent whole where it
   takes batches: the re-embedding and the index of the harvest's values
   keep their count open across their batches, AND write what batch after
   batch wrote; an input the re-embedding could not serve in the stream is
   asked again on its own and alone, AND one refused on its own too costs
   itself alone; a line the values index could not embed fails the build,
   as before.
"""
from __future__ import annotations

import ast
import functools
import json
import shutil
import sqlite3
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import faiss
import fitz
import numpy as np
import pytest

from docpipe import inflight, rules
from docpipe.artifacts import DOCUMENT_JSON, SECTIONS_JSON, document_dirs
from docpipe.chunking import chunking, context
from docpipe.chunking.database import get_existing_embeddings
from docpipe.chunking.embedding import create_embeddings
from docpipe.inference import pages
from docpipe.preprocessing import rendering

from test_context_sentence import Asker, doc
from test_requests_fast import two_documents
from test_search_pages import Embedder, corpus, render
from conftest import joined


def wait_until(test, seconds: float = 10.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.01)
    return test()


class Gates:
    """Requests that stay open until the test answers them, by item."""

    def __init__(self):
        self.started: list = []
        self.lock = threading.Lock()
        self.gates = defaultdict(threading.Event)
        self.everything = False

    def send(self, item):
        with self.lock:
            self.started.append(item)
            gate = self.gates[item]
            if self.everything:
                gate.set()
        assert gate.wait(10), f"{item} was never answered"
        return item

    def answer(self, *items):
        with self.lock:
            for item in items:
                self.gates[item].set()

    def answer_all(self):
        """Every request answered, also the ones sent from now on."""
        with self.lock:
            self.everything = True
            for gate in self.gates.values():
                gate.set()


def batch_after_batch(items, send, size):
    """What the embedding and the page index did before: a batch sent at
    once, waited for whole, then the next."""
    items = list(items)
    for start in range(0, len(items), size):
        batch = items[start:start + size]
        with ThreadPoolExecutor(max_workers=len(batch)) as pool:
            yield from zip(batch, pool.map(send, batch))


def read_in_background(stream):
    got: list = []
    reader = threading.Thread(target=lambda: got.extend(stream), daemon=True)
    reader.start()
    return got, reader


# -- 1. a stream keeps its count open -------------------------------------------------

def test_the_next_request_goes_out_the_moment_one_is_answered():
    gates = Gates()
    got, reader = read_in_background(inflight.each(range(5), gates.send, 2))
    assert wait_until(lambda: set(gates.started) == {0, 1})
    gates.answer(1)                       # 1 is answered, 0 is still out
    assert wait_until(lambda: 2 in gates.started)
    assert not gates.gates[0].is_set()
    gates.answer_all()
    joined(reader)
    assert got == [(n, n) for n in range(5)]


def test_batch_after_batch_waits_for_the_slowest_of_its_batch():
    """What promise 1 rules out: a batch's last answer holds the next batch."""
    gates = Gates()
    got, reader = read_in_background(batch_after_batch(range(5), gates.send, 2))
    assert wait_until(lambda: set(gates.started) == {0, 1})
    gates.answer(1)
    time.sleep(0.3)
    assert 2 not in gates.started         # 0 is out, so nothing more goes
    gates.answer_all()
    joined(reader)
    assert [item for item, _ in got] == list(range(5))


def test_the_answers_come_in_order_and_a_refused_request_costs_itself():
    def send(n):
        if n == 2:
            raise ValueError("refused")
        time.sleep(0.01 * (5 - n))        # the later ones answer first
        return n * n
    got = list(inflight.each(range(5), send, 3))
    assert [item for item, _ in got] == [0, 1, 2, 3, 4]
    assert isinstance(got[2][1], ValueError)
    assert [answer for n, answer in got if n != 2] == [0, 1, 9, 16]
    # By construction: a map over the same items loses every answer.
    with ThreadPoolExecutor(3) as pool, pytest.raises(ValueError):
        list(pool.map(send, range(5)))


def test_a_caller_that_stops_reading_sends_nothing_more():
    sent: list = []

    def send(n):
        sent.append(n)
        time.sleep(0.02)
        return n
    stream = inflight.each(range(100), send, 2)
    assert next(stream) == (0, 0)
    stream.close()
    count = len(sent)
    time.sleep(0.1)
    assert len(sent) == count and count <= 5


# -- 2. the places of a role -------------------------------------------------------------

class Held:
    """A chat client whose requests stay open until released, counting how
    many are open."""

    def __init__(self):
        self.open = 0
        self.lock = threading.Lock()
        self.release = threading.Event()
        self.chat = SimpleNamespace(completions=SimpleNamespace(
            create=self.create))
        self.models = SimpleNamespace(list=lambda: "the client's own")

    def create(self, **kwargs):
        with self.lock:
            self.open += 1
        try:
            assert self.release.wait(10)
            return "answer"
        finally:
            with self.lock:
                self.open -= 1


def send_side_by_side(client, threads: int, requests: int):
    pool = ThreadPoolExecutor(max_workers=threads)
    futures = [pool.submit(client.chat.completions.create, n=n)
               for n in range(requests)]
    return pool, futures


def test_no_more_requests_are_open_than_the_places_whatever_threads_send():
    client = Held()
    placed = inflight.placed(client, inflight.Places(3, "llm"))
    assert placed.models.list() == "the client's own"
    pool, futures = send_side_by_side(placed, 8, 8)
    assert wait_until(lambda: client.open == 3)
    time.sleep(0.2)
    assert client.open == 3
    client.release.set()
    assert [f.result(10) for f in futures] == ["answer"] * 8
    pool.shutdown()
    # By construction: without the places, every thread holds one open.
    loose = Held()
    pool, futures = send_side_by_side(loose, 8, 8)
    assert wait_until(lambda: loose.open == 8)
    loose.release.set()
    pool.shutdown()


def test_a_document_left_alone_uses_every_place():
    places = inflight.Places(4, "vlm")
    client = Held()
    placed = inflight.placed(client, places)
    threads = inflight.threads_for(10, places)
    pool, futures = send_side_by_side(placed, threads, 10)
    assert wait_until(lambda: client.open == 4)
    client.release.set()
    pool.shutdown()
    # By construction: a document held to its share (4 places, 2 documents)
    # opens 2 when it is the last one.
    alone = Held()
    pool, futures = send_side_by_side(inflight.placed(alone, places), 2, 10)
    assert wait_until(lambda: alone.open == 2)
    time.sleep(0.2)
    assert alone.open == 2
    alone.release.set()
    pool.shutdown()


def test_the_places_of_a_role_are_one_count_in_a_process():
    assert inflight.places("llm", 3, 2) is inflight.places("llm", 3, 2)
    assert inflight.places("llm", 3, 2).count == 6
    assert inflight.places("vlm", 3, 2) is not inflight.places("llm", 3, 2)


# -- 3. the largest first -----------------------------------------------------------------

def folders_of(tmp_path, sizes: dict):
    for name, size in sizes.items():
        folder = tmp_path / name
        (folder / "results").mkdir(parents=True)
        if size is not None:
            (folder / SECTIONS_JSON).write_bytes(b"x" * size)
    return document_dirs(tmp_path, SECTIONS_JSON)


def test_documents_go_largest_first_and_equal_ones_keep_their_order(tmp_path):
    found = folders_of(tmp_path, {"a": 10, "b": 300, "c": 10, "d": 2000})
    assert [f.name for f in found] == ["a", "b", "c", "d"]   # by their names
    ordered = inflight.largest_first(found, SECTIONS_JSON)
    assert [f.name for f in ordered] == ["d", "b", "a", "c"]


def test_the_longest_chain_goes_first_and_equal_ones_keep_their_order():
    chains = [["a"], ["b", "b"], ["c"], ["d", "d", "d"]]
    assert inflight.longest_first(chains) == [["d", "d", "d"], ["b", "b"],
                                              ["a"], ["c"]]


# -- 4. the embedding ------------------------------------------------------------------------

TEXTS = ("a1", "b22", "c333", "d4444")


def inputs():
    return [chunking.EmbeddingInput("section_text", name, n, None, text,
                                    piece=0)
            for name, n, text in (("plan", 0, "a1"), ("plan", 1, "b22"),
                                  ("other", 0, "c333"), ("other", 1, "d4444"))]


def vector_of(text: str) -> np.ndarray:
    vector = np.zeros(4, dtype=np.float32)
    vector[len(text) - 2] = 1.0
    return vector


class OneByOne:
    """An embedder whose every item is a request of its own (the messages
    form), held open until the test answers it."""
    text_only = False
    one_by_one = True

    def __init__(self, gates=None):
        self.gates = gates

    def process_one(self, item):
        if self.gates is not None:
            self.gates.send(item["text"])
        return vector_of(item["text"])


class BatchAfterBatch:
    """The same answers, a batch at a time, waited for whole (as before)."""
    text_only = False

    def __init__(self, gates=None):
        self.gates = gates

    def process_each(self, items):
        def one(item):
            if self.gates is not None:
                self.gates.send(item["text"])
            return vector_of(item["text"])
        with ThreadPoolExecutor(max_workers=len(items)) as pool:
            return list(pool.map(one, items))


def embed_in_background(db, embedder):
    index = faiss.IndexIDMap(faiss.IndexFlatIP(4))
    done = threading.Thread(target=create_embeddings, daemon=True, args=(
        inputs(), index, 0, db), kwargs={"embedder": embedder,
                                         "batch_size": 2})
    done.start()
    return index, done


def test_the_embedding_keeps_its_count_open_across_its_batches(tmp_path):
    db = two_documents(tmp_path)
    gates = Gates()
    index, done = embed_in_background(db, OneByOne(gates))
    assert wait_until(lambda: set(gates.started) == {"a1", "b22"})
    gates.answer("b22")                   # the first batch's a1 is still out
    assert wait_until(lambda: "c333" in gates.started)
    gates.answer_all()
    joined(done)
    assert index.ntotal == 4


def test_batch_after_batch_held_the_next_batch_for_the_slowest(tmp_path):
    """What promise 4 rules out."""
    db = two_documents(tmp_path)
    gates = Gates()
    index, done = embed_in_background(db, BatchAfterBatch(gates))
    assert wait_until(lambda: set(gates.started) == {"a1", "b22"})
    gates.answer("b22")
    time.sleep(0.3)
    assert "c333" not in gates.started
    gates.answer_all()
    joined(done)
    assert index.ntotal == 4


def built_with(tmp_path, name, embedder):
    folder = tmp_path / name
    folder.mkdir()
    db = two_documents(folder)
    index = faiss.IndexIDMap(faiss.IndexFlatIP(4))
    create_embeddings(inputs(), index, 0, db, embedder=embedder, batch_size=2)
    with sqlite3.connect(db) as conn:
        rows = conn.execute(
            'SELECT "faiss_id", "embedding_type", "owner_kind", "owner_id", '
            '"piece", "part" FROM "Embeddings" ORDER BY 1').fetchall()
    inner = faiss.downcast_index(index.index)
    stored = inner.reconstruct_n(0, inner.ntotal)
    vectors = {int(i): stored[at].tolist() for at, i in
               enumerate(faiss.vector_to_array(index.id_map))}
    return rows, vectors


def test_the_stream_writes_what_batch_after_batch_wrote(tmp_path):
    stream = built_with(tmp_path, "stream", OneByOne())
    batches = built_with(tmp_path, "batches", BatchAfterBatch())
    assert stream == batches
    rows, vectors = stream
    assert len(rows) == 4 and sorted(vectors) == [0, 1, 2, 3]
    assert get_existing_embeddings(tmp_path / "stream" / "corpus.db",
                                   "plan") == {("section_text", 0, None, 0, 0),
                                               ("section_text", 1, None, 0, 0)}


# -- 5. the page index ------------------------------------------------------------------

def page_of(item) -> int:
    return int(item["image"].rsplit("_", 1)[-1][:-4])


class RefusesPageTwo(Embedder):
    """The page index's test embedder, asked page by page, that refuses
    page 2, and refuses a batch that holds it."""

    def process(self, items):
        if any(page_of(item) == 2 for item in items):
            raise RuntimeError("refused")
        return super().process(items)

    def process_one(self, item):
        return self.process([item])[0]


def test_a_page_the_embedder_refuses_costs_that_page_alone(tmp_path):
    db = corpus(tmp_path)
    root = tmp_path / "pdf"
    root.mkdir()
    (root / "a.pdf").write_bytes(b"%PDF")
    embedder = RefusesPageTwo()
    held = pages.build(db, pdf_root=root, embedder=embedder, render=render,
                       model="m1")
    assert held["pages"] == 3 and held["failed"] == 1
    index = pages.connect(db, model="m1")
    one_hot = lambda n: [1.0 if i == n - 1 else 0.0 for i in range(4)]  # noqa
    assert index.search([one_hot(1), one_hot(3), one_hot(4)], 7, 9) == [
        1, 3, 4]
    # By construction: the batch of eight it was sent in before is lost whole.
    items = [{"text": "", "image": f"x/7_{n}.png"} for n in (1, 2, 3, 4)]
    with pytest.raises(RuntimeError):
        embedder.process(items)


def a_pdf(path: Path, count: int) -> Path:
    document = fitz.open()
    for n in range(count):
        page = document.new_page()
        page.insert_text((72, 72 + 20 * n), f"Seite {n + 1}: Wärmeplan")
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(path)
    document.close()
    return path


class KeepsPictures(Embedder):
    def __init__(self):
        super().__init__()
        self.bytes: dict = {}

    def process(self, items):
        for item in items:
            self.bytes[page_of(item)] = Path(item["image"]).read_bytes()
        return super().process(items)


def test_a_page_rendered_in_a_worker_is_the_same_png_as_one_rendered_here(
        tmp_path, monkeypatch):
    pdf = a_pdf(tmp_path / "pdf" / "a.pdf", 4)
    db = corpus(tmp_path)
    monkeypatch.setattr(pages, "_render_processes", lambda: 2)
    embedder = KeepsPictures()
    held = pages.build(db, pdf_root=tmp_path / "pdf", embedder=embedder,
                       model="m1")
    assert held["pages"] == 4 and held["failed"] == 0
    for number in (1, 2, 3, 4):
        here = tmp_path / f"here_{number}.png"
        pages.render_page(pdf, number, pages.DEFAULT_DPI).save(here)
        assert embedder.bytes[number] == here.read_bytes()
    # By construction: another page renders to other bytes.
    assert embedder.bytes[1] != embedder.bytes[2]
    # And a page that is not there says why, not a picture.
    assert rendering.render_png(str(pdf), 9, 150, str(tmp_path / "x.png"))


# -- 6. the stages ------------------------------------------------------------------------

HEAD = "| a |\n| --- |\n| 1 |"


def table_(name: str, page: int) -> dict:
    return {"id": name, "page_number": page, "path": f"images/{name}.png",
            "caption": f"Tabelle {name}"}


def stage5_document(tmp_path) -> Path:
    """Runs of tables, in reading order: Ta-Tb (2), T1-T2-T3 (3), T4 (1),
    and two figures."""
    folder = tmp_path / "plan"
    (folder / "results").mkdir(parents=True)
    sections = [
        {"title": "A", "page_number": 1,
         "tables": [table_("Ta", 1), table_("Tb", 1)],
         "figures": [{"id": "F1", "page_number": 1, "path": "images/F1.png"},
                     {"id": "F2", "page_number": 1, "path": "images/F2.png"}]},
        {"title": "B", "page_number": 4,
         "tables": [table_("T1", 4), table_("T2", 4), table_("T3", 5)]},
        {"title": "C", "page_number": 9, "tables": [table_("T4", 9)]}]
    (folder / SECTIONS_JSON).write_text(json.dumps({"sections": sections}),
                                        encoding="utf-8")
    return folder


def test_stage5_asks_the_runs_first_the_longest_first(tmp_path, monkeypatch):
    from docpipe.visuals import pipeline as stage5
    folder = stage5_document(tmp_path)
    asked: list = []

    def table(item, *args, **kwargs):
        asked.append(item["id"])
        return {**item, "markdown": HEAD,
                "continues": kwargs.get("before") is not None}

    def figure(item, *args, **kwargs):
        asked.append(item["id"])
        return {**item, "description": "d"}
    monkeypatch.setattr(stage5, "process_table", table)
    monkeypatch.setattr(stage5, "process_figure", figure)
    monkeypatch.setattr(stage5, "create_client", lambda **kw: Held())
    monkeypatch.setattr(stage5, "check_model_available", lambda *a: True)
    monkeypatch.setattr(stage5.prompts, "record", lambda *a, **kw: None)
    # One place: the requests go one after another, in the order asked.
    monkeypatch.setattr(stage5, "places", lambda: inflight.Places(1))
    with rules.overlaid(table_continuation_page_gap=1):
        assert stage5.run_single(folder) is not None
    assert asked == ["T1", "T2", "T3", "Ta", "Tb", "T4", "F1", "F2"]
    # By construction: the order of reading put the figures first and the
    # longest run second.
    reading = ["F1", "F2", "Ta", "Tb", "T1", "T2", "T3", "T4"]
    assert asked != reading and sorted(asked) == sorted(reading)


@pytest.mark.parametrize("stage", ["docpipe.visuals.pipeline",
                                   "docpipe.refinement.pipeline"])
def test_stages_4_and_5_take_their_documents_largest_first(tmp_path,
                                                           monkeypatch, stage):
    import importlib
    module = importlib.import_module(stage)
    folders_of(tmp_path, {"a": 10, "b": 300, "c": 2000})
    asked: list = []

    def run_single(folder, **kwargs):
        asked.append(Path(folder).name)
        return {}
    monkeypatch.setattr(module, "run_single", run_single)
    monkeypatch.setattr(module, "DOC_PARALLEL", 1)
    module.run_batch(tmp_path)
    assert asked == ["c", "b", "a"]
    # By construction: the folders by their names put the largest last.
    assert [f.name for f in document_dirs(tmp_path, SECTIONS_JSON)] == [
        "a", "b", "c"]


class BothDocuments(Asker):
    """Answers no request until it has had one of each document: a run that
    asks one document at a time never gets there, and its requests end
    without a sentence."""

    def __init__(self):
        super().__init__()
        self.lock = threading.Lock()
        self.seen = set()
        self.both = threading.Event()

    def __call__(self, request):
        with self.lock:
            self.seen.add(request["caption"].split()[-1])
            if self.seen >= {"A", "B"}:
                self.both.set()
        if not self.both.wait(2):
            return None
        return super().__call__(request)


def with_two_documents(tmp_path):
    for name, size in (("plan_a", 1), ("plan_b", 400)):
        folder = tmp_path / name
        (folder / "images").mkdir(parents=True)
        (folder / "results").mkdir()
        for picture in ("p1_tbl0", "p1_fig0"):
            (folder / "images" / f"{picture}.png").write_bytes(b"png")
        merged = doc()
        mark = name[-1].upper()
        merged["sections"][0]["tables"][0]["caption"] += f" {mark}"
        merged["sections"][0]["figures"][0]["caption"] += f" {mark}"
        merged["padding"] = "x" * size
        (folder / DOCUMENT_JSON).write_text(json.dumps(merged),
                                            encoding="utf-8")


def test_the_context_sentences_ask_documents_side_by_side(tmp_path):
    with_two_documents(tmp_path)
    asker = BothDocuments()
    with rules.overlaid(context_sentence=True):
        total = context.ask_all(tmp_path, asker)
    assert total == {"asked": 4, "answered": 4, "kept": 0, "dropped": 0,
                     "too_long": 0}


def test_one_document_at_a_time_never_has_both(tmp_path):
    """What the side by side asking rules out: the loop before it."""
    with_two_documents(tmp_path)
    asker = BothDocuments()
    answered = []
    with rules.overlaid(context_sentence=True):
        for folder in document_dirs(tmp_path, DOCUMENT_JSON):
            merged = json.loads((folder / DOCUMENT_JSON).read_text(
                encoding="utf-8"))
            answered.append(context.ask_document(
                merged, folder, asker, salt="s", workers=4)["answered"])
    # The first document waited for the second, which had not begun.
    assert answered[0] == 0


# -- 7. the structure holds -------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent

# Lists of document folders that are not taken largest first, and why the
# order of their documents makes no end of a stage wait: (path, function).
UNORDERED_ALLOWED = {
    ("docpipe/chunking/database.py", "enrich_page_source"):
        "reads the transcription reports into the database, sends no "
        "request",
    ("docpipe/chunking/database.py", "note_holes"):
        "notes what earlier stages left without content, sends no request",
    ("docpipe/chunking/database.py", "note_covers"):
        "writes the pages stage 4 set aside into the database, sends no "
        "request",
    ("docpipe/chunking/database.py", "update_database"):
        "writes the database, sends no request",
    ("docpipe/chunking/database.py", "enrich_bbox"):
        "writes the page geometry into the database, sends no request",
    ("docpipe/chunking/merge.py", "merge_batch"):
        "joins the files of each document, sends no request",
    ("docpipe/chunking/pipeline.py", "run"):
        "the embed step pools the inputs of all documents into one stream "
        "(`embedding.answered_batches`), so no document runs alone at the "
        "end; the other listing collects the ids to evict",
    ("docpipe/chunking/reembed.py", "run_reembed"):
        "pools the inputs of all documents as the embed step does",
    ("docpipe/chunking/sync.py", "run_sync"):
        "compares files with the database, sends no request",
    ("docpipe/migrate_artifact_names.py", "pending"):
        "lists files to rename, sends no request",
    ("docpipe/preprocessing/pipeline.py", "rebuild_stage3_from_cache"):
        "rebuilds Stage 3 from the pages kept on disk, sends no request",
    ("docpipe/preprocessing/pipeline.py", "report_columns"):
        "counts the column layouts, sends no request",
    ("docpipe/visuals/config.py", "longest_in"):
        "measures the longest text, sends no request",
    ("docpipe/visuals/holes.py", "count"):
        "counts what is missing, sends no request",
}

# The settings of how many requests one document may have open.
PER_DOCUMENT = ("LLM_NUM_PARALLEL", "VLM_NUM_PARALLEL")


@functools.lru_cache(maxsize=1)
def sources() -> tuple:
    """(path, tree) of every module of docpipe and the profiles, parsed once
    for the tests that read the code."""
    found = []
    for folder in ("docpipe", "profiles"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if "/ui/" in rel:
                continue
            found.append((rel, ast.parse(path.read_text(encoding="utf-8"))))
    return tuple(found)


def called(node, name: str) -> bool:
    return isinstance(node, ast.Call) and (
        (isinstance(node.func, ast.Name) and node.func.id == name)
        or (isinstance(node.func, ast.Attribute) and node.func.attr == name))


def with_parents(tree):
    """(node, its parent, the function it stands in) for every node."""
    def walk(node, parent, function):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name if function is None else function
        yield node, parent, function
        for child in ast.iter_child_nodes(node):
            yield from walk(child, node, function)
    yield from walk(tree, None, None)


def unordered_listings(tree):
    """(function, line) of each listing of document folders that is not
    taken largest first."""
    for node, parent, function in with_parents(tree):
        if called(node, "document_dirs") and not (
                called(parent, "largest_first") and parent.args
                and parent.args[0] is node):
            yield function, node.lineno


def per_document_counts(tree):
    """(function, name, line) of each read of a per-document count that does
    not size the places of a role."""
    for node, parent, function in with_parents(tree):
        if isinstance(node, ast.Name) and node.id in PER_DOCUMENT \
                and isinstance(node.ctx, ast.Load) \
                and not called(parent, "places"):
            yield function, node.id, node.lineno


def test_every_listing_a_stage_works_through_is_taken_largest_first():
    found = [f"{path}:{line}: {function} lists documents in folder order"
             for path, tree in sources()
             for function, line in unordered_listings(tree)
             if (path, function) not in UNORDERED_ALLOWED]
    assert found == [], "\n".join(found)


def test_the_list_says_only_what_still_is():
    seen = {(path, function) for path, tree in sources()
            for function, _line in unordered_listings(tree)}
    assert sorted(set(UNORDERED_ALLOWED) - seen) == []


def test_a_listing_in_folder_order_is_found_where_it_is_written():
    tree = ast.parse("def run(root):\n"
                     "    for d in document_dirs(root, 'x'):\n"
                     "        pass\n"
                     "    return inflight.largest_first(\n"
                     "        document_dirs(root, 'x'), 'x')\n")
    assert list(unordered_listings(tree)) == [("run", 2)]


def test_a_per_document_count_sizes_only_the_places_of_its_role():
    found = [f"{path}:{line}: {function} reads {name}"
             for path, tree in sources()
             for function, name, line in per_document_counts(tree)]
    assert found == [], "\n".join(found)


def test_a_pool_sized_by_a_per_document_count_is_found_where_it_is_written():
    tree = ast.parse("def run(tasks):\n"
                     "    places = inflight.places('vlm', VLM_NUM_PARALLEL)\n"
                     "    return ThreadPoolExecutor(\n"
                     "        max_workers=VLM_NUM_PARALLEL)\n")
    assert list(per_document_counts(tree)) == [("run", "VLM_NUM_PARALLEL", 4)]


# Loops that send a list to a server a step at a time, and why each may:
# (path, function).
STEPPED_ALLOWED = {
    ("docpipe/embedding/api.py", "embed"):
        "the input form: one request carries a whole batch, which the server "
        "works through as one, and a hosted API limits its requests (`_create` "
        "waits at its gate); the index is built in the messages form",
}
# What sends to a server, called on an object.
SENDS = ("embed", "process", "embed_each", "process_each", "one",
         "process_one", "_create", "create", "post")


def sending(tree) -> set:
    """The functions of *tree* that send: call one of SENDS, or a function
    of the same module that does."""
    defs = [node for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    found: set = set()
    grew = True
    while grew:
        grew = False
        for node in defs:
            if node.name not in found and any(
                    any(called(sub, name) for name in SENDS)
                    or (isinstance(sub, ast.Call)
                        and isinstance(sub.func, ast.Name)
                        and sub.func.id in found)
                    for sub in ast.walk(node)):
                found.add(node.name)
                grew = True
    return found


def stepped_sends(tree):
    """(function, line) of each loop over range(start, stop, step) whose
    body sends to a server."""
    senders = sending(tree)
    for node, _parent, function in with_parents(tree):
        if not (isinstance(node, ast.For) and called(node.iter, "range")
                and len(node.iter.args) == 3):
            continue
        if any(any(called(sub, name) for name in SENDS)
               or (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name)
                   and sub.func.id in senders)
               for statement in node.body for sub in ast.walk(statement)):
            yield function, node.lineno


def test_no_list_is_sent_to_a_server_batch_after_batch():
    found = [f"{path}:{line}: {function} sends a list a step at a time"
             for path, tree in sources()
             for function, line in stepped_sends(tree)
             if (path, function) not in STEPPED_ALLOWED]
    assert found == [], "\n".join(found)


def test_the_list_of_stepped_sends_says_only_what_still_is():
    seen = {(path, function) for path, tree in sources()
            for function, _line in stepped_sends(tree)}
    assert sorted(set(STEPPED_ALLOWED) - seen) == []


def test_a_list_sent_a_step_at_a_time_is_found_where_it_is_written():
    """By construction: the loop of the re-embedding before, through its
    helper, is found; the stream that replaced it is not."""
    tree = ast.parse("def _vectors(embedder, inputs):\n"
                     "    return embedder.process(inputs)\n"
                     "\n"
                     "def embed_into(embedder, pending):\n"
                     "    for start in range(0, len(pending), 32):\n"
                     "        _vectors(embedder, pending[start:start + 32])\n"
                     "    for got in inflight.batches(pending, 32,\n"
                     "                                whole=embedder.process):\n"
                     "        pass\n")
    assert list(stepped_sends(tree)) == [("embed_into", 5)]


# -- 8. every list written back batch by batch ------------------------------------------

def test_batches_streams_a_list_where_the_server_takes_its_items_alone():
    gates = Gates()
    got, reader = read_in_background(
        inflight.batches(range(5), 2, one=gates.send))
    assert wait_until(lambda: set(gates.started) == {0, 1})
    gates.answer(1)                       # 0 is still out
    assert wait_until(lambda: 2 in gates.started)
    gates.answer_all()
    joined(reader)
    assert got == [(0, [0, 1], [0, 1]), (2, [2, 3], [2, 3]), (4, [4], [4])]


def test_batches_sends_a_batch_whole_where_the_server_takes_batches():
    def whole(batch):
        if 2 in batch:
            raise ValueError("refused")
        return [n * n for n in batch]
    got = list(inflight.batches(range(5), 2, whole=whole))
    assert [(start, batch) for start, batch, _ in got] == [
        (0, [0, 1]), (2, [2, 3]), (4, [4])]
    assert got[0][2] == [0, 1] and got[2][2] == [16]
    assert isinstance(got[1][2], ValueError)


def pending_of():
    from docpipe.chunking.reembed import plan
    made = [chunking.EmbeddingInput("section_text", "plan", n, None, text,
                                    piece=0)
            for n, text in enumerate(TEXTS)]
    ids = {("section_text", n, None, 0, 0): 100 + n for n in range(len(TEXTS))}
    pending, _no_id, _no_input = plan(made, ids, done=set())
    return pending


def reembed_with(embedder, background: bool = False):
    from docpipe.chunking.embedding import Unembedded
    from docpipe.chunking.reembed import embed_into
    index = faiss.IndexIDMap(faiss.IndexFlatIP(4))
    missed = Unembedded()
    run = threading.Thread(target=embed_into, daemon=True, args=(
        index, pending_of(), embedder, missed), kwargs={"batch_size": 2})
    run.start()
    if not background:
        joined(run)
    return index, missed, run


def vectors_in(index) -> dict:
    inner = faiss.downcast_index(index.index)
    stored = inner.reconstruct_n(0, inner.ntotal)
    return {int(i): stored[at].tolist() for at, i in
            enumerate(faiss.vector_to_array(index.id_map))}


def test_the_reembedding_keeps_its_count_open_across_its_batches():
    gates = Gates()
    index, missed, run = reembed_with(OneByOne(gates), background=True)
    assert wait_until(lambda: set(gates.started) == {"a1", "b22"})
    gates.answer("b22")                   # the first batch's a1 is still out
    assert wait_until(lambda: "c333" in gates.started)
    gates.answer_all()
    joined(run)
    assert index.ntotal == 4 and not missed


def test_the_reembedding_batch_after_batch_held_the_next_batch():
    """What promise 8 rules out."""
    gates = Gates()
    index, _missed, run = reembed_with(BatchAfterBatch(gates), background=True)
    assert wait_until(lambda: set(gates.started) == {"a1", "b22"})
    gates.answer("b22")
    time.sleep(0.3)
    assert "c333" not in gates.started
    gates.answer_all()
    joined(run)
    assert index.ntotal == 4


def test_the_reembedding_stream_writes_what_batch_after_batch_wrote():
    stream = vectors_in(reembed_with(OneByOne())[0])
    assert stream == vectors_in(reembed_with(BatchAfterBatch())[0])
    assert sorted(stream) == [100, 101, 102, 103]


class RefusedInTheStream(OneByOne):
    """Refuses *text* in the stream; asked on its own (`process`) it answers,
    or refuses again where *always*. Counts what it is asked."""

    def __init__(self, text: str, always: bool = False):
        super().__init__()
        self.text, self.always = text, always
        self.asked: dict = defaultdict(int)
        self.lock = threading.Lock()

    def process_one(self, item):
        with self.lock:
            self.asked[item["text"]] += 1
        if item["text"] == self.text:
            raise RuntimeError("refused")
        return vector_of(item["text"])

    def process(self, items):
        with self.lock:
            for item in items:
                self.asked[item["text"]] += 1
        if self.always and any(item["text"] == self.text for item in items):
            raise RuntimeError("refused again")
        return np.stack([vector_of(item["text"]) for item in items])


def test_an_input_refused_in_the_stream_is_asked_again_on_its_own_and_alone():
    embedder = RefusedInTheStream("b22")
    index, missed, _run = reembed_with(embedder)
    assert sorted(vectors_in(index)) == [100, 101, 102, 103] and not missed
    # Only the refused input is sent twice; the others of its batch are not.
    assert dict(embedder.asked) == {"a1": 1, "b22": 2, "c333": 1, "d4444": 1}
    # By construction: refused on its own too, it costs itself alone.
    again = RefusedInTheStream("b22", always=True)
    index, missed, _run = reembed_with(again)
    assert sorted(vectors_in(index)) == [100, 102, 103]
    assert len(missed) == 1


class Lines:
    """The values index's embedder in the messages form: each line a
    request of its own (`one`), held open until the test answers it; sent
    whole (`embed`), batch after batch as before."""

    def __init__(self, gates=None, one_by_one: bool = True, refuse=None):
        from test_values_search import Words
        self.words = Words()
        self.gates = gates
        self.one_by_one = one_by_one
        self.refuse = refuse

    def one(self, item):
        if self.gates is not None:
            self.gates.send(item["text"])
        if item["text"] == self.refuse:
            raise RuntimeError("refused")
        return self.words.vector(item["text"]).tolist()

    def embed(self, items):
        with ThreadPoolExecutor(max_workers=len(items)) as pool:
            return list(pool.map(self.one, items))


def values_lines(count: int = 3):
    from test_values_search import row, store_of
    from docpipe.inference import values_index
    return values_index.lines_of(
        store_of(("plan", [row(n) for n in range(1, count + 1)])), {})


def build_values(folder, embedder, lines=None):
    from docpipe.inference import values_index
    folder.mkdir(parents=True, exist_ok=True)
    made: dict = {}
    run = threading.Thread(target=lambda: made.update(values_index.build(
        folder / "corpus", lines or values_lines(), embedder=embedder,
        batch=2)), daemon=True)
    run.start()
    return made, run


def test_the_values_index_keeps_its_count_open_across_its_batches(tmp_path):
    gates = Gates()
    made, run = build_values(tmp_path, Lines(gates))
    assert wait_until(lambda: len(gates.started) == 2)
    first, second = gates.started
    gates.answer(second)                  # the first batch's first is out
    assert wait_until(lambda: len(gates.started) == 3)
    assert not gates.gates[first].is_set()
    gates.answer_all()
    joined(run)
    assert made["embedded"] == 3
    # By construction: sent whole, the next batch waits for the first line.
    whole = Gates()
    made, run = build_values(tmp_path / "whole", Lines(whole, one_by_one=False))
    assert wait_until(lambda: len(whole.started) == 2)
    whole.answer(whole.started[1])
    time.sleep(0.3)
    assert len(whole.started) == 2
    whole.answer_all()
    joined(run)
    assert made["embedded"] == 3


def values_written(folder) -> list:
    from docpipe.inference import values_index
    with sqlite3.connect(values_index.path_for(folder / "corpus")) as index:
        return index.execute('SELECT "key", "vector" FROM "vectors" '
                             'ORDER BY "key"').fetchall()


def test_the_values_stream_writes_what_batch_after_batch_wrote(tmp_path):
    for name, one_by_one in (("stream", True), ("whole", False)):
        _made, run = build_values(tmp_path / name, Lines(one_by_one=one_by_one))
        joined(run)
    stream = values_written(tmp_path / "stream")
    assert len(stream) == 3 and stream == values_written(tmp_path / "whole")


def test_a_line_the_values_index_could_not_embed_fails_the_build(tmp_path):
    from docpipe.inference import values_index
    lines = values_lines(5)
    with pytest.raises(RuntimeError):
        values_index.build(tmp_path / "corpus", lines, batch=2,
                           embedder=Lines(refuse=sorted(lines, key=len)[-1]))
    assert not values_index.path_for(tmp_path / "corpus").exists()
    # By construction: the same lines, none refused, make the index.
    made = values_index.build(tmp_path / "corpus", lines, batch=2,
                              embedder=Lines())
    assert made["embedded"] + made["reused"] == len(set(lines))
