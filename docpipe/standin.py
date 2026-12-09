"""
standin.py: A server in place of the model servers, for a rehearsal of a
job: every step of the job runs with the code and the data it will run with,
and only the model's answers are not the model's.

A job that dies after hours dies in a step that was never run with the code
it ran: on 2026-12-01 the scenarios pre-run built the inputs of its
embedding in threads that the checks before it never started. The checks
had run what the change touched. A rehearsal runs every step of the job, on
a few documents, against this server, which answers as vLLM answers:

    GET  /v1/models            the served models, each with its window
    POST /tokenize             a count of the tokens of a text or a chat
    POST /v1/chat/completions  an answer; inside the reply schema where the
                               request names one, as its grammar or in the
                               header X-Reply-Form (the least the schema
                               allows that finds something: a find quotes
                               the first line the request shows, with its
                               first word, and a text is never empty),
                               else a short text
    POST /v1/embeddings        a unit vector per input, the same for the
                               same input (the OpenAI and the messages form)
    POST /rerank, /v1/rerank   a score per document, the same for the same
                               pair
    GET  /metrics              the gauges the request limiter reads
    GET  /health               200

Only the server stands in: every request is built, sent and read by the
code of the run, so a step that would not send a request sends none here
either. Each request is written as one JSON line to the log (--log), so the
rehearsal can say which steps asked what. The line also says when the
request came (`at`), how many requests were open then, itself counted
(`open`), and when its answer was ready (`done`): with a delay standing in
for the model's time (--delay), the rehearsal sees how full each step keeps
the server, and a step that makes the server wait on the code shows as one
that keeps fewer requests open than it may. A key (--api-key) is asked on
the paths vLLM asks it on (/v1, /v2).

    python -m docpipe.standin --port 9001 --model Qwen/X --window 262144 \
        --embedding-dim 4096 --log requests.jsonl

With --finds none a find names no line: the answers of a run that finds
nothing, for the control of a rehearsal whose graph must stay empty.

Author: Felix Vossel
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional

REPLY_TEXT = "Stand-in reply."
# What a find names: the first shown line, or nothing.
FINDS = ("first", "none")
PICTURE_TOKENS = 256


# -- the least a schema allows -------------------------------------------------

def least(schema: Any, defs: Optional[dict] = None, depth: int = 0,
          find: bool = False, line: Optional["Line"] = None,
          text: str = "") -> Any:
    """The smallest value *schema* (JSON Schema) allows: the required
    properties of an object, the fewest items of an array, the first entry
    of a list of options, the lowest number, the shortest string.

    With *find* the smallest answer that finds something (owner decision
    2026-12-05, on a rehearsal, whose graph was empty because
    every name was answered "no entry" and whose node check took no answer):
    a yes is true, a choice takes a named option ("new") before a bare
    number, and a list of objects keyed by a closed list (the verdicts of a
    node check, one per field) names each entry of that list once.

    With *find* and a shown *line* (owner decision 2026-12-05, on a
    rehearsal, whose graph stayed empty because every find was an
    empty list: "Ja, bau das"): a list of finds holds one, a line is named
    by its address ("at") or its words ("quote"), the words of an answer
    are the line's first word, and a number is at least 1, the first entry
    of a list where 0 is none. The line is one the request shows, so the
    answer holds as the run checks it.

    With *find* a text says something (owner decision 2026-12-08, on a
    rehearsal, whose node check ran over its limit: every search
    sentence was answered with an empty text, which the run reads as no
    answer and asks again, three times each, 37,185 times in its harvest):
    the first word of the shown *line*, else *text*, the stand-in's own
    where it finds (empty where it finds nothing), within the lengths the
    schema allows."""
    if depth > 40 or not isinstance(schema, dict):
        return None
    defs = defs if defs is not None else {
        **(schema.get("definitions") or {}), **(schema.get("$defs") or {})}
    if "$ref" in schema:
        name = str(schema["$ref"]).rsplit("/", 1)[-1]
        return least(defs.get(name, {}), defs, depth + 1, find, line, text)
    if "const" in schema:
        return schema["const"]
    if schema.get("enum"):
        return schema["enum"][0]
    for key in ("anyOf", "oneOf"):
        options = schema.get(key)
        if options:
            usable = [one for one in options
                      if not (isinstance(one, dict)
                              and one.get("type") == "null")]
            if find:
                named = [one for one in usable if isinstance(one, dict)
                         and ("enum" in one or "const" in one)]
                usable = named or usable
            return least((usable or options)[0], defs, depth + 1, find,
                         line, text)
    if schema.get("allOf"):
        merged: dict = {}
        for one in schema["allOf"]:
            value = least(one, defs, depth + 1, find, line, text)
            if isinstance(value, dict):
                merged.update(value)
        return merged
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((one for one in kind if one != "null"),
                    kind[0] if kind else None)
    if kind == "object" or (kind is None and "properties" in schema):
        properties = schema.get("properties") or {}
        names = list(schema.get("required") or ())
        if find and line is not None and "words" in properties:
            key = next((key for key in LINE_KEYS if key in properties), None)
            names += [name for name in (key, "words")
                      if name is not None and name not in names]
        return {name: (line.said(name)
                       if find and line is not None and name in LINE_KEYS
                       + ("words",) and _takes_text(properties.get(name), defs)
                       else least(properties.get(name, {}), defs, depth + 1,
                                  find, line, text))
                for name in names}
    if kind == "array":
        item = schema.get("items") or {}
        prefix = schema.get("prefixItems") or []
        count = int(schema.get("minItems") or 0)
        keyed = _keyed_by(item, defs) if find else None
        if keyed is not None:
            name, entries = keyed
            return [{**least(item, defs, depth + 1, find, line, text),
                     name: entry}
                    for entry in entries]
        if find and line is not None and _names_a_line(item, defs):
            count = max(count, 1)
        out = [least(one, defs, depth + 1, find, line, text)
               for one in prefix[:count]]
        out += [least(item, defs, depth + 1, find, line, text)
                for _ in range(max(0, count - len(out)))]
        return out
    if kind == "string":
        said = (line.said("words") if line is not None else text)             if find else ""
        shortest = int(schema.get("minLength") or 0)
        if len(said) < shortest:
            said = "x" * shortest
        if schema.get("maxLength") is not None:
            said = said[:int(schema["maxLength"])]
        return said
    if kind in ("integer", "number"):
        low = schema.get("minimum")
        if low is None and schema.get("exclusiveMinimum") is not None:
            low = schema["exclusiveMinimum"] + 1
        value = low if low is not None else 0
        if find and line is not None:
            value = max(value, 1)
            if schema.get("maximum") is not None:
                value = min(value, schema["maximum"])
        return int(value) if kind == "integer" else float(value)
    if kind == "boolean":
        return find
    return None


# The keys an answer names its line by: its address, or its words.
LINE_KEYS = ("at", "quote")


class Line:
    """A line a request shows: its address and its text."""

    def __init__(self, address: str, text: str):
        self.address = address
        self.text = text

    def said(self, key: str) -> str:
        """What an answer says under *key*: the address ("at"), the line
        ("quote") or its first word ("words")."""
        if key == "at":
            return self.address
        if key == "quote":
            return self.text
        return first_word(self.text)


# A shown line as a request carries it: its address (a letter for another
# passage's block, the number, a cell), a space, the text.
SHOWN_LINE = re.compile(r"^([A-Z]?\d+(?:\.\d+)?) (.*\w.*)$", re.S)
# A string of JSON as a message carries it.
JSON_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')


def first_word(text: str) -> str:
    """The first word of *text* that has a letter or a digit, without the
    marks around it."""
    for word in text.split():
        bare = re.sub(r"^\W+|\W+$", "", word)
        if bare:
            return bare
    return ""


def shown_line(messages: list) -> Optional[Line]:
    """The first line a request shows, read from its messages as the model
    reads them: of the last message that shows lines, the first of the
    request's own passage (an address without a letter), else the first
    at all; None where no message shows a line."""
    for message in reversed(messages or []):
        content = message.get("content") if isinstance(message, dict) \
            else None
        parts = [content] if isinstance(content, str) else [
            part.get("text") or "" for part in content or ()
            if isinstance(part, dict) and part.get("type") == "text"]
        lines = []
        for part in parts:
            for text in shown_strings(part):
                matched = SHOWN_LINE.match(text)
                if matched and first_word(matched.group(2)):
                    lines.append(Line(matched.group(1), matched.group(2)))
        if lines:
            return next((one for one in lines
                         if one.address[0].isdigit()), lines[0])
    return None


def shown_strings(part: str) -> list:
    """The strings of what a message shows: of the JSON it ends with (its
    words, then what it shows), where it ends with one, so that a line its
    words quote as an example is no shown line; else every JSON string in
    it."""
    start = part.find("\n{")
    while start >= 0:
        try:
            return list(_strings(json.loads(part[start + 1:])))
        except ValueError:
            start = part.find("\n{", start + 1)
    if part.lstrip().startswith("{"):
        try:
            return list(_strings(json.loads(part)))
        except ValueError:
            pass
    out = []
    for raw in JSON_STRING.findall(part):
        try:
            out.append(json.loads(f'"{raw}"'))
        except ValueError:
            continue
    return out


def _strings(node: Any):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


def _resolved(node: Any, defs: dict) -> Any:
    if isinstance(node, dict) and "$ref" in node:
        return defs.get(str(node["$ref"]).rsplit("/", 1)[-1], {})
    return node


def _takes_text(node: Any, defs: dict) -> bool:
    node = _resolved(node, defs)
    if not isinstance(node, dict):
        return False
    kind = node.get("type")
    return kind == "string" or (isinstance(kind, list) and "string" in kind)


def _names_a_line(item: Any, defs: dict) -> bool:
    """Whether the items of a list are finds: objects with words and an
    address or a quote."""
    item = _resolved(item, defs)
    properties = (item.get("properties") or {}) if isinstance(item, dict) \
        else {}
    return "words" in properties and any(key in properties
                                         for key in LINE_KEYS)


def _keyed_by(item: Any, defs: dict) -> Optional[tuple]:
    """(property, its entries) where the items of a list are objects that
    require a property with a closed list of entries, else None."""
    if isinstance(item, dict) and "$ref" in item:
        item = defs.get(str(item["$ref"]).rsplit("/", 1)[-1], {})
    if not isinstance(item, dict):
        return None
    properties = item.get("properties") or {}
    for name in item.get("required") or ():
        entries = (properties.get(name) or {}).get("enum")
        if entries:
            return name, list(entries)
    return None


# The header a request names its reply form in where the form is not its
# grammar (`docpipe.providers.REPLY_FORM_HEADER`; spelled out here, so the
# stand-in imports nothing of the code it stands in for).
REPLY_FORM_HEADER = "X-Reply-Form"


def reply_schema(body: dict, header: Optional[str] = None) -> Optional[dict]:
    """The schema a chat request asks its reply inside, None for none: its
    grammar, else the form its header names (*header*)."""
    shape = body.get("response_format") or {}
    if isinstance(shape, dict) and shape.get("type") == "json_schema":
        inner = shape.get("json_schema") or {}
        return inner.get("schema") or {}
    named = form_of(header)
    if named is not None:
        return named[1]
    extra = body.get("guided_json") or (
        body.get("structured_outputs") or {}).get("json")
    if isinstance(extra, str):
        try:
            extra = json.loads(extra)
        except ValueError:
            extra = None
    return extra if isinstance(extra, dict) else None


def form_of(header: Optional[str]) -> Optional[tuple]:
    """(name, schema) of the reply form a header names, None for none."""
    if not header:
        return None
    try:
        form = json.loads(header)
    except ValueError:
        return None
    if not isinstance(form, dict) or not isinstance(form.get("schema"), dict):
        return None
    return str(form.get("name") or ""), form["schema"]


# -- counts and vectors ----------------------------------------------------------

def tokens_of_text(text: str) -> int:
    """About the tokens of *text*: a token for every four bytes."""
    return max(1, len(text.encode("utf-8")) // 4)


def tokens_of_messages(messages: list) -> int:
    count = 0
    for message in messages or ():
        content = message.get("content") if isinstance(message, dict) else ""
        if isinstance(content, str):
            count += tokens_of_text(content)
            continue
        for part in content or ():
            if not isinstance(part, dict):
                continue
            if part.get("type") == "text":
                count += tokens_of_text(part.get("text") or "")
            else:
                count += PICTURE_TOKENS
    return count + 4 * len(messages or ())


def unit_vector(seed: str, dim: int) -> list:
    """A unit vector of *dim* numbers, the same for the same *seed*.

    The seed is read once: what a request costs the stand-in grows with its
    size only by that one reading. Hashed whole for every 32 numbers, a
    picture of a few megabytes cost it 128 copies of the picture per vector,
    and the embedding of the pictures of twelve plans waited on the
    stand-in, not on the code it measured (2026-12-01: 13 requests a second
    where the texts went at 128)."""
    key = hashlib.sha256(seed.encode("utf-8")).digest()
    out: list = []
    counter = 0
    while len(out) < dim:
        digest = hashlib.sha256(key + counter.to_bytes(4, "big")).digest()
        out.extend((byte - 127.5) / 127.5 for byte in digest)
        counter += 1
    out = out[:dim]
    norm = math.sqrt(sum(value * value for value in out)) or 1.0
    return [value / norm for value in out]


def score_of(query: Any, document: Any) -> float:
    digest = hashlib.sha256(json.dumps([query, document], sort_keys=True,
                                       default=str).encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") / 2 ** 32


# -- the server -------------------------------------------------------------------

class StandIn:
    """What the server answers and counts."""

    def __init__(self, models: list, window: int, embedding_dim: int,
                 api_key: str = "", log_path: Optional[str] = None,
                 delay: float = 0.0, finds: str = "first"):
        self.models = list(models)
        self.window = int(window)
        self.embedding_dim = int(embedding_dim)
        self.api_key = api_key
        self.delay = float(delay)
        # "first": a find quotes the first shown line; "none": no find
        # names a line (the control of a rehearsal).
        if finds not in FINDS:
            raise ValueError(f"finds is one of {', '.join(FINDS)}")
        self.finds = finds
        self.running = 0
        self.asked = 0
        self._lock = threading.Lock()
        # When the request the calling thread answers came, and how many were
        # open then (`came`), for its log line.
        self._here = threading.local()
        self._log = open(log_path, "a", encoding="utf-8") if log_path \
            else None

    def came(self) -> None:
        """A request has come: it is open, and its log line will say when
        it came and how many were open then, itself counted."""
        with self._lock:
            self.running += 1
            self._here.open = self.running
        self._here.at = time.time()

    def went(self) -> None:
        with self._lock:
            self.running -= 1

    def note(self, record: dict) -> None:
        record = {**record, "at": round(getattr(self._here, "at", 0.0), 4),
                  "open": getattr(self._here, "open", None),
                  "done": round(time.time(), 4)}
        with self._lock:
            self.asked += 1
            if self._log is not None:
                self._log.write(json.dumps(record, ensure_ascii=False) + "\n")
                self._log.flush()

    def model_of(self, body: dict) -> str:
        return str(body.get("model") or (self.models[0] if self.models
                                         else "stand-in"))

    def cards(self) -> dict:
        return {"object": "list", "data": [
            {"id": model, "object": "model", "created": 0,
             "owned_by": "stand-in", "root": model,
             "max_model_len": self.window} for model in self.models]}

    def tokenize(self, body: dict) -> dict:
        count = (tokens_of_messages(body["messages"]) if "messages" in body
                 else tokens_of_text(str(body.get("prompt") or "")))
        self.note({"path": "/tokenize", "model": self.model_of(body),
                   "tokens": count})
        return {"count": count, "max_model_len": self.window, "tokens": []}

    def chat(self, body: dict, header: Optional[str] = None) -> dict:
        schema = reply_schema(body, header)
        line = (shown_line(body.get("messages") or [])
                if schema is not None and self.finds == "first" else None)
        text = (json.dumps(least(schema, find=True, line=line,
                                 text=REPLY_TEXT if self.finds == "first"
                                 else ""), ensure_ascii=False)
                if schema is not None else REPLY_TEXT)
        prompt = tokens_of_messages(body.get("messages") or [])
        answer = tokens_of_text(text)
        shape = (body.get("response_format") or {}).get("json_schema") or {}
        named = form_of(header)
        name = shape.get("name") or (named[0] if named else None)
        self.note({"path": "/v1/chat/completions",
                   "model": self.model_of(body),
                   "schema": name if schema is not None else None,
                   "max_tokens": body.get("max_tokens"),
                   "found": line.address if line is not None else None,
                   "prompt_tokens": prompt})
        count = max(1, int(body.get("n") or 1))
        return {"id": f"chatcmpl-standin-{self.asked}",
                "object": "chat.completion", "created": int(time.time()),
                "model": self.model_of(body),
                "choices": [{"index": i, "message": {
                    "role": "assistant", "content": text},
                    "finish_reason": "stop", "logprobs": None}
                    for i in range(count)],
                "usage": {"prompt_tokens": prompt,
                          "completion_tokens": answer,
                          "total_tokens": prompt + answer}}

    def embeddings(self, body: dict) -> dict:
        if "messages" in body:
            inputs = [json.dumps(body["messages"], sort_keys=True,
                                 default=str)]
            prompt = tokens_of_messages(body["messages"])
        else:
            given = body.get("input")
            inputs = given if isinstance(given, list) else [given]
            inputs = [json.dumps(one, sort_keys=True, default=str)
                      for one in inputs]
            prompt = sum(tokens_of_text(one) for one in inputs)
        self.note({"path": "/v1/embeddings", "model": self.model_of(body),
                   "inputs": len(inputs), "prompt_tokens": prompt})
        return {"object": "list", "model": self.model_of(body),
                "data": [{"object": "embedding", "index": i,
                          "embedding": unit_vector(one, self.embedding_dim)}
                         for i, one in enumerate(inputs)],
                "usage": {"prompt_tokens": prompt, "total_tokens": prompt}}

    def rerank(self, body: dict) -> dict:
        documents = body.get("documents") or []
        query = body.get("query")
        prompt = tokens_of_text(json.dumps([query, documents], default=str))
        self.note({"path": "/rerank", "model": self.model_of(body),
                   "documents": len(documents), "prompt_tokens": prompt})
        results = [{"index": i, "relevance_score": score_of(query, one),
                    "document": one} for i, one in enumerate(documents)]
        results.sort(key=lambda one: -one["relevance_score"])
        return {"id": f"rerank-standin-{self.asked}",
                "model": self.model_of(body), "results": results,
                "usage": {"prompt_tokens": prompt, "total_tokens": prompt}}

    def metrics(self) -> str:
        rows = []
        for model in self.models or ["stand-in"]:
            label = f'{{model_name="{model}"}}'
            rows += [f"vllm:num_requests_running{label} {float(self.running)}",
                     f"vllm:num_requests_waiting{label} 0.0",
                     f"vllm:kv_cache_usage_perc{label} 0.0",
                     f"vllm:num_preemptions_total{label} 0.0",
                     f"vllm:inter_token_latency_seconds_sum{label} 0.0",
                     f"vllm:inter_token_latency_seconds_count{label} 0.0"]
        return "\n".join(rows) + "\n"


def handler_of(standin: StandIn):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        # An answer goes out in two writes, the head and the body, on a
        # connection the client keeps open: held for the client's
        # acknowledgement of the first (Nagle), the body waited for the
        # client's delayed one, 41.5 ms of the 43 ms of each request of a
        # rehearsal on Linux. vLLM answers without that wait.
        disable_nagle_algorithm = True

        def log_message(self, *args):     # the log is the request log
            return

        def _send(self, status: int, payload, kind="application/json"):
            data = (payload if isinstance(payload, bytes)
                    else (payload.encode("utf-8") if isinstance(payload, str)
                          else json.dumps(payload).encode("utf-8")))
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _refused(self) -> bool:
            path = self.path.split("?", 1)[0]
            if not standin.api_key or not path.startswith(("/v1/", "/v2/")):
                return False
            if self.headers.get("Authorization") == \
                    f"Bearer {standin.api_key}":
                return False
            self._send(401, {"error": "Unauthorized"})
            return True

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if self._refused():
                return
            if path in ("/health", "/ping"):
                self._send(200, b"", "text/plain")
            elif path == "/v1/models":
                self._send(200, standin.cards())
            elif path == "/metrics":
                self._send(200, standin.metrics(), "text/plain")
            elif path == "/version":
                self._send(200, {"version": "stand-in"})
            else:
                self._send(404, {"error": f"no {path}"})

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if self._refused():
                return
            size = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(size) or b"{}")
            except ValueError:
                self._send(400, {"error": "the body is no JSON"})
                return
            routes = {"/tokenize": standin.tokenize,
                      "/v1/chat/completions": standin.chat,
                      "/v1/embeddings": standin.embeddings,
                      "/embeddings": standin.embeddings,
                      "/rerank": standin.rerank, "/v1/rerank": standin.rerank,
                      "/v2/rerank": standin.rerank}
            route = routes.get(path)
            if route is None:
                self._send(404, {"error": f"no {path}"})
                return
            standin.came()
            try:
                if standin.delay:
                    time.sleep(standin.delay)
                if route == standin.chat:
                    self._send(200, route(
                        body, self.headers.get(REPLY_FORM_HEADER)))
                else:
                    self._send(200, route(body))
            except Exception as exc:       # noqa: BLE001 - said to the client
                self._send(500, {"error": f"{type(exc).__name__}: {exc}"})
            finally:
                standin.went()

    return Handler


def serve(standin: StandIn, host: str, port: int) -> ThreadingHTTPServer:
    """The server, bound and not yet serving (`serve_forever`)."""
    server = ThreadingHTTPServer((host, port), handler_of(standin))
    server.daemon_threads = True
    return server


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m docpipe.standin",
        description="A server in place of the model servers (vLLM), for a "
                    "rehearsal of a job.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--model", action="append", default=[],
                        help="a served model name (repeatable)")
    parser.add_argument("--window", type=int, default=262144,
                        help="the window each model card reports")
    parser.add_argument("--embedding-dim", type=int, default=4096)
    parser.add_argument("--api-key", default="",
                        help="the key asked on /v1 and /v2 (none: open)")
    parser.add_argument("--log", default=None,
                        help="a file each request is written to, one JSON "
                             "line each")
    parser.add_argument("--delay", type=float, default=0.0,
                        help="seconds each answer waits")
    parser.add_argument("--finds", choices=FINDS, default="first",
                        help="what a find names: the first line the request "
                             "shows (first), or no line (none: the control "
                             "of a rehearsal whose graph must stay empty)")
    args = parser.parse_args(argv)
    standin = StandIn(args.model, args.window, args.embedding_dim,
                      args.api_key, args.log, args.delay, args.finds)
    server = serve(standin, args.host, args.port)
    print(f"stand-in serving {', '.join(args.model) or 'any model'} on "
          f"{args.host}:{args.port}", file=sys.stderr, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
