# docpipe.standin

`docpipe/standin.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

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

    python -m docpipe.standin --port 9001 --model Qwen/X --window 262144         --embedding-dim 4096 --log requests.jsonl

With --finds none a find names no line: the answers of a run that finds
nothing, for the control of a rehearsal whose graph must stay empty.

Author: Felix Vossel

## Classes

### Line

```python
class Line
```

A line a request shows: its address and its text.

#### Line.\_\_init\_\_

```python
def __init__(self, address: str, text: str)
```

#### Line.said

```python
def said(self, key: str) -> str
```

What an answer says under *key*: the address ("at"), the line
("quote") or its first word ("words").

### StandIn

```python
class StandIn
```

What the server answers and counts.

#### StandIn.\_\_init\_\_

```python
def __init__(self, models: list, window: int, embedding_dim: int,
             api_key: str = "", log_path: Optional[str] = None,
             delay: float = 0.0, finds: str = "first")
```

#### StandIn.came

```python
def came(self) -> None
```

A request has come: it is open, and its log line will say when
it came and how many were open then, itself counted.

#### StandIn.went

```python
def went(self) -> None
```

#### StandIn.note

```python
def note(self, record: dict) -> None
```

#### StandIn.model_of

```python
def model_of(self, body: dict) -> str
```

#### StandIn.cards

```python
def cards(self) -> dict
```

#### StandIn.tokenize

```python
def tokenize(self, body: dict) -> dict
```

#### StandIn.chat

```python
def chat(self, body: dict, header: Optional[str] = None) -> dict
```

#### StandIn.embeddings

```python
def embeddings(self, body: dict) -> dict
```

#### StandIn.rerank

```python
def rerank(self, body: dict) -> dict
```

#### StandIn.metrics

```python
def metrics(self) -> str
```

## Functions

### least

```python
def least(schema: Any, defs: Optional[dict] = None, depth: int = 0,
          find: bool = False, line: Optional["Line"] = None,
          text: str = "") -> Any
```

The smallest value *schema* (JSON Schema) allows: the required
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
schema allows.

### first_word

```python
def first_word(text: str) -> str
```

The first word of *text* that has a letter or a digit, without the
marks around it.

### shown_line

```python
def shown_line(messages: list) -> Optional[Line]
```

The first line a request shows, read from its messages as the model
reads them: of the last message that shows lines, the first of the
request's own passage (an address without a letter), else the first
at all; None where no message shows a line.

### shown_strings

```python
def shown_strings(part: str) -> list
```

The strings of what a message shows: of the JSON it ends with (its
words, then what it shows), where it ends with one, so that a line its
words quote as an example is no shown line; else every JSON string in
it.

### reply_schema

```python
def reply_schema(body: dict, header: Optional[str] = None) -> Optional[dict]
```

The schema a chat request asks its reply inside, None for none: its
grammar, else the form its header names (*header*).

### form_of

```python
def form_of(header: Optional[str]) -> Optional[tuple]
```

(name, schema) of the reply form a header names, None for none.

### tokens_of_text

```python
def tokens_of_text(text: str) -> int
```

About the tokens of *text*: a token for every four bytes.

### tokens_of_messages

```python
def tokens_of_messages(messages: list) -> int
```

### unit_vector

```python
def unit_vector(seed: str, dim: int) -> list
```

A unit vector of *dim* numbers, the same for the same *seed*.

The seed is read once: what a request costs the stand-in grows with its
size only by that one reading. Hashed whole for every 32 numbers, a
picture of a few megabytes cost it 128 copies of the picture per vector,
and the embedding of the pictures of twelve plans waited on the
stand-in, not on the code it measured (2026-12-01: 13 requests a second
where the texts went at 128).

### score_of

```python
def score_of(query: Any, document: Any) -> float
```

### handler_of

```python
def handler_of(standin: StandIn)
```

### serve

```python
def serve(standin: StandIn, host: str, port: int) -> ThreadingHTTPServer
```

The server, bound and not yet serving (`serve_forever`).

### main

```python
def main(argv: Optional[list] = None) -> int
```

[Back to the index](../README.md)
