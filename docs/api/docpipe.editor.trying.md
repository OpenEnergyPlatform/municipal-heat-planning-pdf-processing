# docpipe.editor.trying

`docpipe/editor/trying.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

trying.py: A recorded request sent once more with a changed prompt, and what
the new answer is worth.

"Try" takes requests of a trace, makes each one's instruction from the text
being edited (`prompts.preview`) and sends it as it was recorded otherwise:
the same message, reply form and settings, to the model the installation
names for it. One request is one call, never repeated, and a click sends at
most what the rule `try_requests_most` allows (3; owner decision
2026-11-10: "nicht mit 20, max 3", a rule since 2026-11-27). The requests
are the ones the person chose, and a running try is stopped between two of
them (`begin`, `stop`). Nothing is sent by anything else in the editor.

The new answer is read as the run reads one (`runner._loads_object`,
`runner._lacking`), and each address it names is held against the lines the
request showed with the run's own check (`addressed.resolve`). The lines
are those of the recorded message, so a line's cells are taken from its
text: a row of a table as the run cuts one, any other line where "|"
divides it in two or more.

Where the model is: EDIT_TRY_BASE_URL, EDIT_TRY_API_KEY and EDIT_TRY_MODEL;
without the first, the text model of the run (LLM_BASE_URL, LLM_API_KEY,
LLM_MODEL) where the environment names one. With neither, nothing is sent
and the reason is said.

A request of the request log of stage 4 or 5 is put together and sent by
`staged` (owner request 2026-11-19, A3): a request of the refinement goes to
the text model as above, one of the visuals to the vision model the stage
asks (VLM_BASE_URL, VLM_API_KEY, VLM_MODEL), with its picture read again
from the document's folder. Its reply is read as the stage reads it; it
names no address.

Author: Felix Vossel

## Classes

### Refused

```python
class Refused(ValueError)
```

A try that is not sent, said in one sentence.

## Functions

### limit_of

```python
def limit_of(profile=None) -> int
```

How many requests one click on Try sends at most: the rule
`try_requests_most` of *profile* (owner decision 2026-11-10: "nicht mit
20, max 3", a rule since 2026-11-27).

### settings

```python
def settings(role: str = "llm", profile=None) -> dict
```

Where a try goes: `configured`, and then `base_url`, `api_key`,
`model` and the `host` to show; else `why` not. *role* "vlm" is the
vision model of the visuals (stage 5), else the text model. `limit` is
what a click sends at most (`limit_of`, for *profile*).

### client_of

```python
def client_of(config: dict)
```

The run's client for the model of *config* (its `role`, the text
model where it names none), at its address. It repeats nothing.

### shown_of

```python
def shown_of(payload) -> object
```

The lines a message shows, as the run keeps them (`units.Shown`):
every text in *payload* that starts with an address, under the letter
of its block.

### addresses

```python
def addresses(answer, payload) -> list
```

Each address *answer* names, with whether it holds against what
*payload* showed: `holds` None for the answer that nothing shown says
it (0), else whether the run's check takes it, with its reason
(`why`) where it does not.

### values_of

```python
def values_of(profile, request: dict, kind: Optional[str]) -> dict
```

The `max_tokens` and `temperature` a request of *kind* is sent with:
the values of the step that asked it where it is a step's own question
(`prompts.built_as`: such a request is asked as its step says, whatever
its kind), else those of the home of its kind
(`runner.asked_values`).

### once

```python
def once(client, model: str, request: dict, sent: dict, view: dict,
         values: Optional[dict] = None) -> dict
```

One call: the recorded request *sent* with the instruction (and,
for a request asked again, the message) of *view*
(`prompts.preview`), and what came back. *values* are its
`max_tokens` and `temperature` (`values_of`).

### role_of

```python
def role_of(trace) -> str
```

Which model the requests of *trace* ask: the stage's for a request
log of stage 4 or 5 (`staged.role_of`), else the text model.

### begin

```python
def begin(name: str) -> threading.Event
```

The flag that stops the try *name* between two requests.

### stop

```python
def stop(name: str) -> bool
```

Stop the try *name* after the request it is sending; False where no
try of that name runs.

### end

```python
def end(name: str) -> None
```

### run

```python
def run(profile, trace, indexes: list, edits: dict, read: Callable, *,
        config: Optional[dict] = None,
        make_client: Optional[Callable] = None,
        read_bytes: Optional[Callable] = None,
        stopped: Optional[threading.Event] = None) -> dict
```

The requests *indexes* of *trace* (`requests.Trace`), each sent once
with the texts of *edits*. `Refused` where nothing may be sent: more
than the rule `try_requests_most` allows, none, or no model named. A
request whose instruction cannot be put together is not sent and says
why. A picture of a request of stage 5 is read with
*read_bytes(path)*, from the folder of its log. Once *stopped* is set,
no further request is sent, and each says so.

[Back to the index](../README.md)
