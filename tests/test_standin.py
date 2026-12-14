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
6. Each log line says when its request came, how many requests were open
   then, itself counted, AND when its answer was ready: requests sent side
   by side are seen open together, requests sent one after another never.
8. Its side of a connection the client keeps open sends each write at once:
   the body of an answer does not wait for the client's acknowledgement of
   its head, as vLLM's does not.
"""
import http.client
import socket
import json
import threading
import time

import httpx
import jsonschema
import pytest

from docpipe import standin, window
from docpipe.llm_preflight import assert_reply_schema
from conftest import joined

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
    assert value["found"] == [{"line": 1, "words": standin.REPLY_TEXT}]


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


# -- 6. how full the server was ---------------------------------------------------------------

@pytest.fixture
def slow_server(tmp_path):
    """A stand-in whose every answer waits 0.3 s, as a model takes its time."""
    log = tmp_path / "requests.jsonl"
    made = standin.StandIn([EMBEDDER], 65536, 8, "", str(log), delay=0.3)
    httpd = standin.serve(made, "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", log
    httpd.shutdown()
    made._log.close()


def lines_of(log):
    return [json.loads(line)
            for line in log.read_text(encoding="utf-8").splitlines()]


def test_requests_sent_side_by_side_are_seen_open_together(slow_server):
    base, log = slow_server
    gate = threading.Barrier(4)

    def ask(n):
        gate.wait(10)
        post(base, "/v1/embeddings", {"model": EMBEDDER, "input": f"t{n}"})
    threads = [threading.Thread(target=ask, args=(n,)) for n in range(4)]
    for one in threads:
        one.start()
    joined(*threads)
    seen = lines_of(log)
    assert len(seen) == 4 and max(one["open"] for one in seen) == 4
    assert all(one["done"] - one["at"] >= 0.29 for one in seen)


def test_requests_sent_one_after_another_are_never_open_together(
        slow_server):
    """What promise 6 tells apart: a step that waits for each answer before
    it asks again keeps one request open, whatever it may keep."""
    base, log = slow_server
    for n in range(3):
        post(base, "/v1/embeddings", {"model": EMBEDDER, "input": f"t{n}"})
    seen = lines_of(log)
    assert [one["open"] for one in seen] == [1, 1, 1]
    assert all(later["at"] >= earlier["done"] - 0.01
               for earlier, later in zip(seen, seen[1:]))
    assert time.time() - seen[0]["at"] >= 0.85


# -- 7. the form in the header, and an answer that finds something ----------------
# (owner decision 2026-12-05, on a rehearsal: the node check's
# request names its form in a header on a server of one's own, and the
# stand-in answers inside it with a find, so the steps after it get rows.)

NODE_CHECK = {
    "type": "object", "properties": {"checks": {
        "type": "array", "items": {
            "type": "object",
            "properties": {"field": {"type": "string",
                                     "enum": ["value", "year", "region"]},
                           "holds": {"type": "boolean"},
                           "why": {"type": "string"}},
            "required": ["field", "holds", "why"],
            "additionalProperties": False}}},
    "required": ["checks"], "additionalProperties": False}


def test_a_form_named_in_the_header_is_answered_inside_it(server):
    from docpipe import providers
    from docpipe.extraction import replies
    base, log = server
    names = ["value", "year", "region"]
    headers = providers.Unsent("node_check_reply",
                               replies.node_check(names)).headers()
    answer = httpx.post(base + "/v1/chat/completions", timeout=30, json={
        "model": MODEL, "messages": [{"role": "user", "content": "Check."}]},
        headers={"Authorization": f"Bearer {KEY}", **headers})
    answer.raise_for_status()
    value = json.loads(answer.json()["choices"][0]["message"]["content"])
    jsonschema.validate(value, replies.node_check(names))
    # every field once, each holding: what the node check takes
    assert replies.node_check_verdicts(value, names) == {
        name: (True, standin.REPLY_TEXT) for name in names}
    lines = [json.loads(line) for line in log.read_text().splitlines()]
    assert lines[-1]["schema"] == "node_check_reply"


def test_the_least_answer_a_node_check_does_not_take():
    # the case the header exists for: without the find, the least answer
    # leaves every field out, and the node check refuses it
    names = ["value", "year", "region"]
    from docpipe.extraction import replies
    assert replies.node_check_verdicts(standin.least(NODE_CHECK),
                                       names) is None
    assert replies.node_check_verdicts(
        standin.least(NODE_CHECK, find=True), names) is not None


def test_a_choice_takes_its_named_option_a_name_an_entry_and_a_yes_is_true():
    choice = {"type": "object", "required": ["entry"], "properties": {
        "entry": {"anyOf": [{"type": "integer"}, {"enum": ["new"]}]}}}
    assert standin.least(choice) == {"entry": 0}
    assert standin.least(choice, find=True) == {"entry": "new"}
    # A name is the number of an entry of the list its request shows, the
    # first: the entry of a name not on the list yet while it holds none.
    from docpipe.extraction import addressed
    entry = addressed.entry_format()["json_schema"]["schema"]
    shown = standin.Line("1", "not on the list yet")
    assert standin.least(entry, find=True, line=shown) == {"entry": 1}
    # the failure by construction: an answer that finds nothing names 0,
    # which is no entry of the list and is asked again
    assert standin.least(entry) == {"entry": 0}
    assert addressed.Reader._name_picks({"entry": 0}, 2) is None
    assert standin.least({"type": "boolean"}, find=True) is True


def test_a_text_the_run_asks_for_is_never_empty(server):
    """A search sentence (`replies.phrase`), the text a run reads as no
    answer where it is empty and asks again for (owner decision 2026-12-08,
    on a rehearsal: 37,185 of them in its harvest)."""
    from docpipe.extraction import replies
    base, _log = server
    reply = post(base, "/v1/chat/completions", {
        "model": MODEL, "messages": asked({"parameter": "energy use"},
                                          "Write a search sentence."),
        "response_format": {"type": "json_schema", "json_schema": {
            "name": "phrase_reply", "schema": replies.phrase()}}})
    value = json.loads(reply["choices"][0]["message"]["content"])
    jsonschema.validate(value, replies.phrase())
    assert value == {"phrase": standin.REPLY_TEXT}
    line = standin.Line("4", "Zieljahr 2045")
    assert standin.least(replies.phrase(), find=True, line=line)         == {"phrase": "Zieljahr"}
    bounded = {"type": "string", "minLength": 20, "maxLength": 25}
    assert standin.least(bounded, find=True, line=line) == "x" * 20
    assert standin.least({"type": "string", "maxLength": 3}, find=True,
                         text="Stand-in") == "Sta"
    # the failure by construction: the shortest text is empty, the answer
    # the run asked again for; and a stand-in that finds nothing keeps it
    assert standin.least(replies.phrase()) == {"phrase": ""}
    assert standin.least(replies.phrase(), find=True) == {"phrase": ""}


def test_a_request_without_a_form_still_gets_a_text(server):
    base, _log = server
    reply = post(base, "/v1/chat/completions", {
        "model": MODEL, "messages": [{"role": "user", "content": "Say."}],
    })
    assert reply["choices"][0]["message"]["content"] == standin.REPLY_TEXT


# -- 7. a find quotes a line the request shows --------------------------------------
# Promise (owner decision 2026-12-05, "Ja, bau das"): a request that asks for
# finds is answered with one, at the first line of its own passage that the
# request shows, AND with words that line prints; a request that shows no
# line, or a stand-in told to find nothing, finds nothing.

FOUND = {"type": "object",
         "properties": {"found": {"type": "array", "items": {
             "type": "object",
             "properties": {"at": {"type": "string"},
                            "words": {"type": "string"}},
             "required": ["at", "words"], "additionalProperties": False}}},
         "required": ["found"], "additionalProperties": False}
SHOWN = {"title": {"lines": ["A1 Title page of the study"]},
         "passage": {"kind": "text", "lines": [
             "12 (Szenario »Klimaneutral 2045«) beschreibt",
             "13 die zweite Zeile"]}}


def asked(payload, words="Find the scenario names."):
    return [{"role": "system", "content": "Answer as JSON."},
            {"role": "user", "content": words + "\n\n"
             + json.dumps(payload, ensure_ascii=False, indent=2)}]


def test_a_find_quotes_the_first_own_line_the_request_shows():
    line = standin.shown_line(asked(SHOWN))
    answer = standin.least(FOUND, find=True, line=line)
    jsonschema.validate(answer, FOUND)
    assert answer["found"] == [{"at": "12", "words": "Szenario"}]
    assert answer["found"][0]["words"] in SHOWN["passage"]["lines"][0]


def test_a_find_names_no_line_the_request_does_not_show():
    # by construction: the example of a reply is no shown line
    example = {"example": {"found": [{"at": "7", "words": "<<a name>>"}]}}
    assert standin.shown_line(asked(example)) is None
    # nor a line the words of the request quote
    quoted = asked({"passage": {"lines": []}},
                   'A line looks like "3 Zieljahr 2045".')
    assert standin.shown_line(quoted) is None
    assert standin.shown_line(asked(SHOWN, 'Not "3 Zieljahr".')).address \
        == "12"
    answer = standin.least(FOUND, find=True, line=None)
    assert answer == {"found": []}


def test_a_line_of_another_block_is_taken_only_without_an_own_line():
    other = {"lines": ["A3 Szenarien im Vergleich"]}
    assert standin.shown_line(asked(other)).address == "A3"
    both = {"other": other, "passage": {"lines": ["5 Basisszenario"]}}
    assert standin.shown_line(asked(both)).address == "5"


def test_an_answer_naming_one_line_gets_its_address_words_and_entry():
    one = {"type": "object",
           "properties": {"at": {"type": ["string", "integer"]},
                          "words": {"type": "string"},
                          "entry": {"type": "integer"}},
           "required": ["entry"], "additionalProperties": False}
    line = standin.Line("4", "Zieljahr 2045")
    assert standin.least(one, find=True, line=line) == {
        "entry": 1, "at": "4", "words": "Zieljahr"}
    # without a line the least answer stays: no entry, no address
    assert standin.least(one, find=True) == {"entry": 0}


def test_a_stand_in_told_to_find_nothing_finds_nothing(tmp_path):
    for finds, expected in (("first", 1), ("none", 0)):
        made = standin.StandIn([MODEL], 65536, 8, finds=finds)
        reply = made.chat({"model": MODEL, "messages": asked(SHOWN),
                           "response_format": {"type": "json_schema",
                                               "json_schema": {
                                                   "name": "found_reply",
                                                   "schema": FOUND}}})
        found = json.loads(reply["choices"][0]["message"]["content"])
        assert len(found["found"]) == expected
    with pytest.raises(ValueError):
        standin.StandIn([MODEL], 65536, 8, finds="some")


# -- 8. an answer is not held for the client's acknowledgement --------------------
# (a rehearsal on Linux: 41.5 ms of the 43 ms of each request went by
# between the stand-in's answer and the client's having it.)

def nodelay_of_a_kept_connection(nagle_off=None) -> int:
    """TCP_NODELAY of the stand-in's side of a connection the client keeps
    open, after one request on it; *nagle_off* in place of the stand-in's
    own setting where given."""
    httpd = standin.serve(standin.StandIn([MODEL], 65536, 8), "127.0.0.1", 0)
    if nagle_off is not None:
        httpd.RequestHandlerClass.disable_nagle_algorithm = nagle_off
    accepted = []
    take = httpd.get_request

    def get_request():
        connection, address = take()
        accepted.append(connection)
        return connection, address
    httpd.get_request = get_request
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        client = http.client.HTTPConnection("127.0.0.1",
                                            httpd.server_address[1],
                                            timeout=30)
        for _ in range(2):          # the same connection, kept open
            client.request("GET", "/health")
            client.getresponse().read()
        assert len(accepted) == 1
        return accepted[0].getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY)
    finally:
        httpd.shutdown()
        httpd.server_close()
        joined(thread)


def test_the_stand_in_sends_each_write_of_a_kept_connection_at_once():
    assert nodelay_of_a_kept_connection() != 0
    # the server as it was: the body waited for the head's acknowledgement
    assert nodelay_of_a_kept_connection(nagle_off=False) == 0
