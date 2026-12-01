"""The stand-in answers the code of a run as vLLM answers it (owner request
2026-12-01, "Prüf alles", on the scenarios pre-run that ended in a step the
checks before it never ran).

Promises, each with a case that breaks it by construction:

1. The window and the token counts the code asks for come back as the code
   reads them.
2. A chat request inside a reply schema is answered inside it, as the
   preflight checks; one without a schema with a text.
3. Every input of an embedding request gets one unit vector, the same for
   the same input; every document of a rerank request one score.
4. The key is asked on the paths vLLM asks it on: a request without it is
   refused there.
5. Every request is written to the log, so a rehearsal can say what each
   step asked.
"""
import json
import threading

import httpx
import jsonschema
import pytest

from docpipe import standin, window
from docpipe.llm_preflight import assert_reply_schema

MODEL = "Qwen/Stand-In"
EMBEDDER = "Qwen/Stand-In-Embedding"
KEY = "secret"


@pytest.fixture
def server(tmp_path):
    log = tmp_path / "requests.jsonl"
    made = standin.StandIn([MODEL, EMBEDDER], 65536, 8, KEY, str(log))
    httpd = standin.serve(made, "127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield base, log
    httpd.shutdown()
    made._log.close()


def post(base, path, body, key=KEY):
    answer = httpx.post(base + path, json=body, timeout=30,
                        headers={"Authorization": f"Bearer {key}"})
    answer.raise_for_status()
    return answer.json()


# -- 1. window and counts ---------------------------------------------------------

def test_the_window_and_the_counts_come_back_as_the_code_reads_them(server):
    base, _log = server
    assert window.served_limit(base + "/v1", MODEL, KEY) == 65536
    count = window.server_counter(base + "/v1", MODEL, KEY)
    assert count("one two three four five six") > 0
    assert window.server_frame(base + "/v1", MODEL, [
        {"role": "user", "content": "hello"}], KEY) > 0


# -- 2. chat inside the schema ----------------------------------------------------------

SCHEMA = {
    "type": "object",
    "$defs": {"place": {"type": "object",
                        "properties": {"line": {"type": "integer",
                                                "minimum": 1},
                                       "words": {"type": "string"}},
                        "required": ["line", "words"]}},
    "properties": {
        "found": {"type": "array", "items": {"$ref": "#/$defs/place"},
                  "minItems": 1},
        "kind": {"enum": ["table", "text"]},
        "note": {"anyOf": [{"type": "null"}, {"type": "string"}]},
        "sure": {"type": "boolean"}},
    "required": ["found", "kind", "note", "sure"]}


def test_a_request_inside_a_reply_schema_is_answered_inside_it(server):
    base, _log = server
    reply = post(base, "/v1/chat/completions", {
        "model": MODEL, "messages": [{"role": "user", "content": "Find."}],
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "found",
                                            "schema": SCHEMA}}})
    value = json.loads(reply["choices"][0]["message"]["content"])
    jsonschema.validate(value, SCHEMA)
    assert value["found"] == [{"line": 1, "words": ""}]


def test_the_least_value_breaks_a_schema_it_does_not_follow():
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"found": [], "kind": "table", "note": None,
                             "sure": False}, SCHEMA)


def test_the_preflight_takes_the_stand_in_and_a_text_answer_otherwise(
        server, monkeypatch):
    base, _log = server
    # the provider of a server of one's own (vLLM), as the jobs run it
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    assert assert_reply_schema(base + "/v1", KEY, MODEL) is None
    reply = post(base, "/v1/chat/completions", {
        "model": MODEL, "messages": [{"role": "user", "content": "Say."}]})
    assert reply["choices"][0]["message"]["content"] == standin.REPLY_TEXT


# -- 3. vectors and scores ------------------------------------------------------------------

def test_every_input_gets_one_unit_vector_the_same_for_the_same_input(server):
    base, _log = server
    first = post(base, "/v1/embeddings", {"model": EMBEDDER,
                                          "input": ["a", "b", "a"]})
    rows = [one["embedding"] for one in first["data"]]
    assert len(rows) == 3 and all(len(row) == 8 for row in rows)
    assert rows[0] == rows[2] and rows[0] != rows[1]
    assert abs(sum(v * v for v in rows[0]) - 1.0) < 1e-9
    asked = post(base, "/v1/embeddings", {
        "model": EMBEDDER, "messages": [{"role": "user", "content": "a"}]})
    assert len(asked["data"]) == 1


def test_every_document_of_a_rerank_request_gets_one_score(server):
    base, _log = server
    answer = post(base, "/rerank", {"model": MODEL, "query": "heat",
                                    "documents": ["x", "y", "z"]})
    assert sorted(one["index"] for one in answer["results"]) == [0, 1, 2]
    assert answer["usage"]["prompt_tokens"] > 0


# -- 4. the key --------------------------------------------------------------------------------

def test_a_request_without_the_key_is_refused_where_vllm_refuses_it(server):
    base, _log = server
    with pytest.raises(httpx.HTTPStatusError):
        post(base, "/v1/chat/completions", {"model": MODEL, "messages": []},
             key="wrong")
    # vLLM asks no key on /tokenize, and neither does the stand-in
    assert post(base, "/tokenize", {"model": MODEL, "prompt": "a"},
                key="wrong")["count"] >= 1


# -- 5. the log -----------------------------------------------------------------------------------

def test_every_request_is_written_to_the_log(server):
    base, log = server
    post(base, "/tokenize", {"model": MODEL, "prompt": "a"})
    post(base, "/v1/embeddings", {"model": EMBEDDER, "input": "a"})
    paths = [json.loads(line)["path"]
             for line in log.read_text(encoding="utf-8").splitlines()]
    assert paths == ["/tokenize", "/v1/embeddings"]
