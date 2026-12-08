"""Our own code is no bottleneck of the requests it sends (owner request
2026-12-01: "Unser Code kann doch bestimmt schneller gemacht werden, sodass
er kein Bottleneck ist").

Promises, each with a case that breaks it by construction:

1. Every request to the servers beside the chat (embedder, reranker,
   tokenizer) goes through one HTTP client, built once for the process
   whatever thread sends it, AND each request keeps its own timeout and
   headers. `httpx.post` builds a client per request, about 0.3 s each.
2. The embedding window, the embedder's messages form and the reranker send
   through that client.
3. The embed loop writes its rows to disk once per batch, whatever number of
   documents the batch holds, AND the rows of a batch are on disk when it is
   done.
4. A text or a frame that many threads count at once is counted by the
   server once (one thread asks, the others wait for its count), AND a text
   the server did not count is not kept and is asked again.
"""
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import faiss
import httpx
import numpy as np

from docpipe import httpclient, shared, window
from docpipe.chunking import chunking
from docpipe.chunking.database import EmbeddingWriter, get_existing_embeddings
from docpipe.chunking.embedding import create_embeddings
from docpipe.store import schema as store_schema
from conftest import joined


def counting_client(made: list, seen: list):
    """A client class that counts how often it is built and answers every
    request itself, noting its URL, timeout and headers."""
    def answer(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.extensions.get("timeout"),
                     request.headers.get("authorization")))
        path = request.url.path
        if path.endswith("/tokenize"):
            return httpx.Response(200, json={"count": 7, "max_model_len": 99})
        if path.endswith("/rerank"):
            return httpx.Response(200, json={"results": []})
        return httpx.Response(200, json={"data": [{"embedding": [1.0, 0.0]}]})

    class Counting(httpx.Client):
        def __init__(self, *args, **kwargs):
            made.append(1)
            kwargs.pop("transport", None)
            super().__init__(*args, transport=httpx.MockTransport(answer),
                             **kwargs)
    return Counting


def own_client(monkeypatch, made, seen):
    built = counting_client(made, seen)
    monkeypatch.setattr(httpclient, "_CLIENT", shared.Once(
        lambda: built(), "the HTTP client of the servers"))


# -- 1. one client ---------------------------------------------------------------

def test_requests_from_many_threads_share_one_client_and_keep_their_own_terms(
        monkeypatch):
    made, seen = [], []
    own_client(monkeypatch, made, seen)
    gate = threading.Barrier(16)

    def send(n):
        gate.wait(10)
        for i in range(5):
            httpclient.post(f"http://s/v1/embeddings?n={n}-{i}", json={},
                            timeout=float(n + 1),
                            headers={"Authorization": f"Bearer {n}"})

    threads = [threading.Thread(target=send, args=(n,)) for n in range(16)]
    for one in threads:
        one.start()
    joined(*threads)
    assert len(made) == 1 and len(seen) == 80
    for url, timeout, auth in seen:
        n = int(url.split("n=")[1].split("-")[0])
        assert timeout["read"] == float(n + 1) and auth == f"Bearer {n}"


def test_a_request_sent_with_httpx_post_builds_a_client_of_its_own(
        monkeypatch):
    """What promise 1 rules out: the cost of a request was a new client."""
    made, seen = [], []
    monkeypatch.setattr(httpx._api, "Client", counting_client(made, seen))
    for _ in range(3):
        httpx.post("http://s/v1/embeddings", json={})
    assert len(made) == 3


# -- 2. the senders ----------------------------------------------------------------

def test_the_window_the_embedder_and_the_reranker_send_through_it(monkeypatch):
    made, seen = [], []
    own_client(monkeypatch, made, seen)
    count = window.server_counter("http://s/v1", "m", "k")
    assert count("a text") == 7 and count("another text") == 7
    from docpipe.embedding.api import ApiEmbedder
    embedder = ApiEmbedder(base_url="http://s/v1", api_key="k", model="m",
                           form="messages")
    embedder.embed([{"text": "one"}, {"text": "two"}])
    from docpipe.inference.rerank import Reranker
    Reranker(base_url="http://s", api_key="k", model="m").post(
        {"documents": []})
    assert len(made) == 1
    paths = [url.split("//s")[1] for url, _t, _a in seen]
    assert paths.count("/tokenize") >= 2 and "/rerank" in paths
    assert paths.count("/v1/embeddings") == 2


# -- 3. one write per batch -------------------------------------------------------

def two_documents(tmp_path):
    from docpipe.chunking.database import _insert_sections
    db = tmp_path / "corpus.db"
    conn = sqlite3.connect(db)
    store_schema.apply(conn)
    for name in ("plan.pdf", "other.pdf"):
        conn.execute("INSERT INTO Documents (filename) VALUES (?)", (name,))
        doc_id = conn.execute("SELECT id FROM Documents WHERE filename = ?",
                              (name,)).fetchone()[0]
        _insert_sections(doc_id, {"sections": [
            {"title": "A", "content": "eins", "page_number": 1},
            {"title": "B", "content": "zwei", "page_number": 1}]}, conn)
    conn.commit()
    conn.close()
    return db


class Ones:
    text_only = False

    def process_each(self, items):
        return [np.ones(4, dtype=np.float32) for _ in items]


def test_a_batch_of_several_documents_is_written_once_and_is_on_disk(
        tmp_path, monkeypatch):
    db = two_documents(tmp_path)
    commits = []
    real = EmbeddingWriter.commit

    def counted(self):
        commits.append(1)
        real(self)
    monkeypatch.setattr(EmbeddingWriter, "commit", counted)
    inputs = [chunking.EmbeddingInput("section_text", name, n, None, text,
                                      piece=0)
              for name in ("plan", "other") for n, text in
              enumerate(["eins", "zwei"])]
    index = faiss.IndexIDMap(faiss.IndexFlatIP(4))
    create_embeddings(inputs, index, 0, db, embedder=Ones(), batch_size=8)
    assert len(commits) == 1                      # one batch, two documents
    assert get_existing_embeddings(db, "plan") == {
        ("section_text", 0, None, 0, 0), ("section_text", 1, None, 0, 0)}
    assert get_existing_embeddings(db, "other") == {
        ("section_text", 0, None, 0, 0), ("section_text", 1, None, 0, 0)}


def test_rows_written_and_not_yet_committed_are_not_on_disk(tmp_path):
    """What the commit of a batch is for: before it, no other connection
    sees the rows."""
    db = two_documents(tmp_path)
    writer = EmbeddingWriter(db)
    try:
        writer.write("plan", [("section_text", 0, None, 5)])
        with sqlite3.connect(db) as other:
            assert other.execute(
                "SELECT COUNT(*) FROM Embeddings").fetchone()[0] == 0
        writer.commit()
        with sqlite3.connect(db) as other:
            assert other.execute(
                "SELECT COUNT(*) FROM Embeddings").fetchone()[0] == 1
    finally:
        writer.close()


# -- 4. a count many threads ask for at once is asked once ------------------------

def counting(answer, seconds=0.2):
    asked: list = []

    def count(text, *args, **kwargs):
        asked.append(text)
        time.sleep(seconds)
        return answer
    return asked, count


def at_once(job, threads=8):
    gate = threading.Barrier(threads)

    def one(_n):
        gate.wait(10)
        return job()
    with ThreadPoolExecutor(threads) as pool:
        return list(pool.map(one, range(threads)))


def test_a_text_many_threads_count_at_once_is_counted_once():
    asked, count = counting(7)
    held = window.Window(limit=10, count=count)
    got = at_once(lambda: held.tokens("a text over the room", room=1))
    assert got == [7] * 8 and asked == ["a text over the room"]


def test_a_frame_many_threads_need_at_once_is_counted_once(monkeypatch):
    from docpipe import llm_preflight
    asked, frame = counting(20)
    monkeypatch.setattr(llm_preflight, "served_window", lambda role: 1000)
    monkeypatch.setattr(llm_preflight.windows, "server_frame", frame)
    monkeypatch.setattr(llm_preflight.windows, "server_counter",
                        lambda *args: None)
    fits = llm_preflight.stage_fits("llm", "http://frames-once/v1", "m")
    messages = [{"role": "user", "content": "short"}]
    assert at_once(lambda: fits(messages, 10)) == [True] * 8
    assert len(asked) == 1


def test_looked_up_and_then_filled_a_count_is_asked_by_every_thread():
    """What promise 4 rules out: the memo before, looked up and then
    filled."""
    memo = shared.PerKey("counted texts")
    asked, count = counting(7)

    def tokens():
        known = memo.peek("t")
        if known is None:
            known = memo.put("t", count("t"))
        return known
    assert at_once(tokens) == [7] * 8
    assert len(asked) > 1


def test_a_text_the_server_did_not_count_is_not_kept_and_asked_again():
    asked, count = counting(None, seconds=0)
    held = window.Window(limit=10, count=count)
    assert held.tokens("twelve bytes", room=1) == 12
    assert held.tokens("twelve bytes", room=1) == 12
    assert len(asked) == 2
