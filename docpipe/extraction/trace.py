"""
trace.py: Records what the harvest did as one JSON event per line, so it can be
counted after the run.

A text log tells a human reading it live what happened. It cannot answer
questions about a distribution over many requests, such as at which rank a
value was found, in which window a coordinate closed, or whether a retry
helped. Every setting this stage has, including `top_k`, the window budget, and
the batch thread count, was chosen at least once without such a distribution,
and every one of those choices was wrong.

Each document therefore gets a second file next to its harvest, with one JSON
object per event and nothing aggregated. Aggregation is left to the report
script, which can be rewritten when the question changes; the trace itself
cannot be rewritten after the fact.

Every event that reports a model request also carries the request as it was
sent (`input`) and what came back (`output`: the reply, or the error the
request ended in), so that a run can be read back request by request (owner
decision 2026-11-05). The request is taken where every request of the stage
passes (`scheduler.Repeats`, `exchanged`) and goes into the next event of the
same thread that reports it: one that carries `prompt_tokens`, or an error of
kind `exception`. With it go the request's times, to the millisecond
(`asked_at`, `sent_at`, `answered_at`: when the caller asked, when it left
the run's queue for the server, when its answer or error came), and `once`
where the answer is that of the same request sent before in the document
and nothing was sent (owner decision 2026-11-07).

Nothing repeated is written twice. A text longer than a reference to it -- a
system prompt, a reply format, a passage, a parameter's description, a list of
options, a picture -- is written once per document as a `piece` event and
referenced by its hash; a payload that is a JSON object is split at its
top-level keys first, and put back with the writing that made it, so `sent`
returns each message character for character. The file is compressed
(`<name>.trace.jsonl.gz`). `lines` reads it, and a trace an earlier run wrote
uncompressed (`<name>.trace.jsonl`), and ends quietly where a killed run left
it.

One thread writes every file (`_write_all`): a thread that traces hands its
line over and goes on, and never waits for a file or for another thread's
writing (owner decision 2026-12-08, "Ja, wie die Ernte": the threads of a
node check waited three quarters of their time on the one lock every line
was written under, whose holder gave the interpreter up for the
compression and the disk while it held the lock). The writer takes what
was handed over in its order and writes the lines of a document in one go.
`flush`, `close` and `set_head` wait until every line handed over before
them is written, and the end of the process writes what is left.

The rule `trace_on` (setting `EXTRACT_TRACE=0` turns it off) decides whether
a run traces at all: off, every call to record an event returns immediately.
`trace_requests` says whether an event carries its request and reply;
`trace_compress`, `trace_time_places` and `trace_piece_min_chars` the file's
form (owner decision 2026-11-11). Each is read where it is used.

Everything a run does can be read back from its trace, not only what it asked
(owner decision 2026-11-14: "sodass eigentlich alles rekonstruierbar ist").
A document's trace starts with its head (`run`: the commit of the code, the
image, the profile, the models, every rule in effect with what authenticates
blanked, the drawing of the flow). Every request is numbered in its document
(`rid`), and one that asks a request again (a follow-up, the same request
with a picture or with the pieces its answer fetched) names the one it
follows (`of`). Every search is numbered too (`sid`, `searching`): the
vector search, the reranker and the pieces taken write their events under
its number, and the requests that show its pieces name it.

Author: Felix Vossel
"""
from __future__ import annotations

import atexit
import contextlib
import contextvars
import gzip
import hashlib
import json
import logging
import queue
import threading
import time
import zlib
from pathlib import Path
from typing import Callable, Iterable, Iterator, Optional

from .. import rules, shared
from ..ruleset.passes import run_value

log = logging.getLogger(__name__)


def enabled() -> bool:
    """Whether the run traces (rule `trace_on`), read when asked: a run's
    value, whatever step is writing."""
    return bool(run_value("trace_on"))


# A trace file, and the name traces had before they carried their requests,
# which is still read.
SUFFIX = ".trace.jsonl.gz"
PLAIN = ".trace.jsonl"
# The event a repeated text is written as, once per document.
PIECE = "piece"
# The ways this stage writes a JSON payload, tried in turn: a payload put back
# with the one that wrote it is the payload that was sent.
DUMPS = ({"ensure_ascii": False, "indent": 2}, {"ensure_ascii": False},
         {"indent": 2}, {})

# The open files ("files": document id -> file) and the pieces each holds
# ("written": document id -> pieces), changed by the writer alone
# (`_write_all`, `_do`).
_open = shared.Shared({"files": {}, "written": {}}, "open traces")
# What is handed to the writer, in the order it was handed over: a line of a
# document with the pieces it refers to, or something to do between the
# lines (`_Do`).
_QUEUE: queue.SimpleQueue = queue.SimpleQueue()
# The most the writer takes from the queue at once.
# (the folder traces go to, the function that names a file): set together,
# so that no thread sees the new folder with the old function.
_where = shared.Shared((None, None), "trace folder")
_thread = threading.local()
# The numbers given in each document so far: {document id: {"rid": n,
# "sid": n}}. Every thread numbers, so each change is made under its lock.
_numbers = shared.Shared({}, "trace numbers")
# The search running where an event is written (`searching`): {"doc", "sid",
# "vector"}, the places of the vector search by passage under "vector".
_SEARCH: contextvars.ContextVar = contextvars.ContextVar("trace_search",
                                                         default=None)
# What makes the head of a document's trace (`set_head`), and the head it
# made, made once a run.
_head_maker: Optional[Callable] = None
# The fields that say which request an event reports: a request asked again
# (`AGAIN`) follows the last one of its thread with the same of them.
SAME_REQUEST = ("parameter", "owner", "value", "coordinate", "box", "chunk",
                "kind", "step", "names")
# What a secret's value is written as in the head (`blanked`).
BLANKED = "(blanked)"


def _make_head() -> dict:
    return dict(_head_maker() or {})


# Made by the first trace opened, whole before any other thread sees it.
_head = shared.Once(_make_head, "head of the traces")


class _Do:
    """Something the writer does between the lines (`_do`): *work(held)*
    with the open files, once every line handed over before it is
    written."""

    def __init__(self, work: Callable):
        self.work = work
        self.done = threading.Event()
        self.error: Optional[BaseException] = None

    def run(self, held: dict) -> None:
        try:
            self.work(held)
        except BaseException as exc:             # handed to the caller
            self.error = exc
        finally:
            self.done.set()


def _write_all() -> None:
    """The writer: what is handed over, in its order, for as long as the
    process runs; what waits when it wakes, in one go (what is handed over
    meanwhile goes in the next). A line that cannot be written is dropped,
    never the writer."""
    while True:
        batch = [_QUEUE.get()]
        for _ in range(_QUEUE.qsize()):
            try:
                batch.append(_QUEUE.get_nowait())
            except queue.Empty:
                break
        try:
            lines: dict = {}
            with _open.changing() as held:
                for item in batch:
                    if isinstance(item, _Do):
                        _write(held, lines)
                        lines = {}
                        item.run(held)
                    else:
                        lines.setdefault(item[0], []).append(item[1:])
                _write(held, lines)
        except Exception as exc:                 # pragma: no cover - defensive
            log.debug("trace: lines dropped: %s", exc)


def _write(held: dict, lines: dict) -> None:
    """*lines* ({document id: [(pieces, line)]}) into their files, the
    lines of a document in one write, each piece once per file and before
    the first line that refers to it."""
    for document_id, entries in lines.items():
        try:
            handle = _handle(held, document_id)
            written = held["written"][document_id]
            parts = []
            for pieces, line in entries:
                for key, text in pieces.items():
                    if key not in written:
                        parts.append(json.dumps(
                            {"t": PIECE, "doc": document_id, "id": key,
                             "text": text}, ensure_ascii=False) + "\n")
                        written.add(key)
                parts.append(line + "\n")
            handle.write("".join(parts))
        except Exception as exc:                 # pragma: no cover - defensive
            log.debug("trace: lines of %s dropped: %s", document_id, exc)


def _start_writer() -> threading.Thread:
    writer = threading.Thread(target=_write_all, name="trace-writer",
                              daemon=True)
    writer.start()
    return writer


# The writer, started with the first thing handed over.
_writer = shared.Once(_start_writer, "trace writer")


def _put(document_id: int, pieces: dict, line: str) -> None:
    """Hand a line of *document_id* over to the writer, with the pieces it
    refers to."""
    _writer.get()
    _QUEUE.put((document_id, pieces, line))


def _do(work: Callable) -> None:
    """*work(held)* done by the writer once every line handed over before is
    written, and waited for; what it raises is raised here. Not waited for
    where the writer is gone."""
    writer = _writer.get()
    if threading.current_thread() is writer:
        with _open.changing() as held:
            work(held)
        return
    item = _Do(work)
    _QUEUE.put(item)
    while not item.done.wait(1.0):
        if not writer.is_alive():                # pragma: no cover - defensive
            log.warning("trace: the writer is gone, nothing more is written")
            return
    if item.error is not None:
        raise item.error


def _at_exit() -> None:
    """At the end of the process, every line handed over goes into its
    file, and every file is closed whole."""
    if _writer.built():
        close()


atexit.register(_at_exit)


def _root_of() -> Optional[Path]:
    """The folder traces go to, None before one is opened."""
    return _where.copy()[0]


def open_trace(directory, name_of: Callable) -> None:
    """Start writing traces under `directory`, naming files via `name_of(id)`."""
    if not enabled():
        return
    # A file opened under an earlier directory would go on taking the events
    # of its document, and this directory would never see them.
    close()
    root = Path(directory)
    _where.set((root, name_of))
    root.mkdir(parents=True, exist_ok=True)


def _handle(held: dict, document_id: int):
    """The open file for this document, started anew the first time it is
    asked for.

    Anew, not appended: a document harvested a second time in the same run is
    a document being redone, and a trace holding both attempts cannot be
    counted without knowing which line belongs to which.
    """
    handle = held["files"].get(document_id)
    if handle is not None:
        return handle
    root, name_of = _where.copy()
    name = (name_of(document_id) if name_of else None) or f"doc{document_id}"
    path = root / f"{name}{SUFFIX if compressed() else PLAIN}"
    # What an earlier run traced is kept, not truncated (archive.py); one it
    # wrote under the other name (plain or compressed) is kept the same way
    # and then replaced, as a trace of this name always was.
    from . import archive
    archive.keep(path)
    earlier = root / f"{name}{PLAIN if compressed() else SUFFIX}"
    if earlier.is_file():
        archive.keep(earlier)
        earlier.unlink()
    if compressed():
        handle = gzip.open(path, "wt", encoding="utf-8")
    else:
        handle = open(path, "wt", encoding="utf-8", newline="\n")
    held["files"][document_id] = handle
    held["written"][document_id] = set()
    _write_head(held, handle, document_id)
    return handle


# -- the stages before the harvest ------------------------------------------------
#
# The refinement (stage 4) and the visuals (stage 5) write the request log the
# harvest writes, in its form (owner request 2026-11-19, A3: "Die Stufen 4 und
# 5 schreiben dieselbe Mitschrift wie die Ernte"): each document's in its own
# folder, beside what the stage writes there, as `<stage>.trace.jsonl.gz`. A
# request names what its messages are made of (`made`, the parts of
# `prompts.composed`), so that the editor makes it again from the prompt
# files and tries it.

# The document a stage works on where its requests do not name it, as
# (its name, its folder): set per document (`working_on`) and handed to the
# threads that ask for it.
_WORKING: contextvars.ContextVar = contextvars.ContextVar("trace_working",
                                                         default=None)


def open_stage(given, batch: bool, stage: str, prompt_ids=(),
               model: Optional[str] = None) -> None:
    """Start the request log of *stage* for the documents of the folder a
    run of it was *given*: the processed root where it reads every document
    (*batch*), else one document's folder. Each document's log starts with
    the head of the run (`stage_head`)."""
    root = Path(given) if batch else Path(given).parent
    open_trace(root, lambda document: f"{document}/{stage}")
    set_head(lambda: stage_head(stage, prompt_ids, model))


def stage_head(stage: str, prompt_ids=(), model: Optional[str] = None) -> dict:
    """What a run of a stage is, at the head of each document's log: the
    stage, the commit of its code, the profile, the *model* it asks, and the
    text of each prompt of *prompt_ids* as the run reads it. With those
    texts the editor reads back what a request's messages were filled with
    after a prompt file has changed (`editor.staged`)."""
    from .. import _revision
    from .. import prompts as prompt_files
    from ..profile import active_profile
    texts: dict = {}
    for prompt_id in prompt_ids:
        try:
            texts[prompt_id] = prompt_files.load(prompt_id).text
        except (LookupError, OSError, ValueError) as exc:
            log.warning("trace: prompt %s is not in the head of the log: %s",
                        prompt_id, exc)
    profile = active_profile()
    return {"stage": stage, "code": _revision.revision(),
            "profile": getattr(profile, "name", None),
            "started_at": round(time.time(), 3), "model": model,
            "prompts": texts}


@contextlib.contextmanager
def working_on(folder):
    """The requests of the block are those of the document in *folder*."""
    token = _WORKING.set((Path(folder).name, str(folder)))
    try:
        yield
    finally:
        _WORKING.reset(token)


def working() -> Optional[tuple]:
    """(name, folder) of the document a stage works on here, None outside
    one."""
    return _WORKING.get()


def stage_request(kind: str, sent: dict, attempt: int, asked_at: float, *,
                  response=None, error=None, doc=None, **notes) -> None:
    """One attempt of a request of a stage before the harvest, in its
    document's log: the request as *sent*, its reply or *error*, its times
    and tokens, and *notes* (what it is `made` of, its page and heading).
    *doc* is the document's name, the one the stage `working_on` where not
    given; nothing outside a document."""
    if doc is None:
        doc = (working() or (None,))[0]
    if doc is None:
        return
    exchanged(sent, response, error, times=(asked_at, None, time.time()))
    if error is not None:
        event("error", doc, where=kind, kind="exception", attempt=attempt,
              error=f"{type(error).__name__}: {error}", **notes)
        return
    spent = getattr(response, "usage", None)
    event(f"{kind}_ask", doc, attempt=attempt,
          prompt_tokens=getattr(spent, "prompt_tokens", None),
          completion_tokens=getattr(spent, "completion_tokens", None),
          **notes)


def set_head(maker: Optional[Callable]) -> None:
    """What every document's trace starts with: *maker()* -> {field: value},
    made once a run, the first time a trace is opened (`run`). None: no
    head. A trace a line handed over before opens with the head before."""
    def work(held: dict) -> None:
        global _head_maker
        _head_maker = maker
        _head.reset()

    _do(work)


def blanked(values: dict, known: Optional[dict] = None) -> dict:
    """*values* as a trace may hold them: a trace is read by people a key
    must not reach. What is a secret is what the editor never shows: a rule
    that says it is one (`secret`, of *known*, the rules of the run, the
    core's when not given), and a name no rule defines that ends the way a
    secret's name ends (`settings.SECRET_NAME`); a secret that is set is
    written as `BLANKED`, an empty one stays empty. Every other value is
    written whole, but an address without the user and password before its
    host (`rulespage.masked`)."""
    from .. import settings
    from ..editor.rulespage import masked
    known = rules.BY_NAME if known is None else known
    out: dict = {}
    for name, value in values.items():
        one = known.get(name)
        secret = one.secret if one is not None else bool(
            settings.SECRET_NAME.search(str(name).upper()))
        out[name] = BLANKED if secret and value not in (None, "", [], {}) \
            else masked(value)
    return out


def _write_head(held: dict, handle, document_id: int) -> None:
    """The head of a document's trace, its long texts as pieces. A head that
    could not be made is left out: the trace goes on without it."""
    if _head_maker is None:
        return
    try:
        head = _head.get()
        pieces: dict = {}
        record = {"t": "run", "doc": document_id}
        for name, value in head.items():
            text = json.dumps(value, ensure_ascii=False, default=str,
                              sort_keys=True)
            ref = _ref(text, pieces) if isinstance(value, (dict, list)) \
                else None
            record[name] = {"piece": ref} if ref is not None else value
        written = held["written"][document_id]
        for key, text in pieces.items():
            handle.write(json.dumps({"t": PIECE, "doc": document_id,
                                     "id": key, "text": text},
                                    ensure_ascii=False) + "\n")
            written.add(key)
        handle.write(json.dumps(record, ensure_ascii=False, default=str)
                     + "\n")
    except Exception as exc:                      # pragma: no cover - defensive
        log.warning("trace: the head of %s dropped: %s", document_id, exc)


def _number(document_id: int, what: str) -> int:
    """The next number of *what* ("rid", "sid") in the document, from 1."""
    with _numbers.changing() as numbers:
        held = numbers.setdefault(document_id, {})
        held[what] = held.get(what, 0) + 1
        return held[what]


def compressed() -> bool:
    """Whether a trace is written compressed (rule `trace_compress`)."""
    return bool(run_value("trace_compress"))


def exchanged(request: dict, response=None, error=None, *,
              times: Optional[tuple] = None, once: bool = False) -> None:
    """The request the calling thread has just sent, with the reply that came
    back or the error it ended in, for the event that reports it (`event`).
    A thread's next request takes the place of one no event reported.
    *times* are (asked, sent, answered) in seconds since the epoch, sent
    None where no queue held the request; *once* says the answer is that of
    the same request sent before and nothing was sent
    (`scheduler.Once`)."""
    if not enabled() or _root_of() is None:
        return
    if not rules.get("trace_requests"):
        # The step that sent it does not record its requests: whatever
        # request the thread held for an event is gone with it.
        _thread.exchange = None
        return
    _thread.exchange = (request, response, error, times, once)


def _times(times: Optional[tuple]) -> dict:
    """A request's times as its event carries them, to the millisecond."""
    if not times:
        return {}
    asked, sent, answered = times
    places = run_value("trace_time_places")
    out = {"asked_at": round(asked, places)}
    if sent is not None:
        out["sent_at"] = round(sent, places)
    out["answered_at"] = round(answered, places)
    return out


def _reports(kind: str, fields: dict) -> bool:
    """Whether an event reports the request its thread sent last: it carries
    what the reply cost, or the error that left it without one."""
    return "prompt_tokens" in fields or (
        kind == "error" and fields.get("kind") == "exception")


def _numbered(kind: str, document_id: int, record: dict) -> None:
    """*record*, an event that reports a request, with the request's number
    in its document (`rid`), and where it asks a request again (a follow-up,
    the same request with a picture or with the pieces its answer fetched)
    the number of the request it follows (`of`): the last one of this
    thread with the same identity (`SAME_REQUEST`). An attempt that failed
    is numbered and follows nothing."""
    rid = _number(document_id, "rid")
    record["rid"] = rid
    _thread.last = (document_id, rid)
    if kind == "error" or not kind.endswith("_ask"):
        return
    base = record.get("asked") if kind == "follow_ask" else kind[:-4]
    key = (document_id, base) + tuple(
        json.dumps(record.get(name), default=str, sort_keys=True)
        for name in SAME_REQUEST)
    held = getattr(_thread, "requests", None)
    if held is None or len(held) > 20000:
        held = _thread.requests = {}
    if kind == "follow_ask" or "picture" in record or "fetched" in record:
        before = held.get(key)
        if before is not None:
            record["of"] = before
    held[key] = rid


def last_request(document_id: Optional[int] = None) -> Optional[int]:
    """The number of the request this thread reported last (`rid`), None
    where it reported none, or none of *document_id*."""
    last = getattr(_thread, "last", None)
    if last is None or (document_id is not None and last[0] != document_id):
        return None
    return last[1]


# -- searches -------------------------------------------------------------------

@contextlib.contextmanager
def searching(document_id: Optional[int], /, **about):
    """One search of *document_id* under a number of its own (`sid`): its
    `search` event with *about* (its sentences, what asked it), and the
    events of its vector search, reranker and pieces written under the same
    number (`in_search`). A search inside a search of the same document is
    part of it and takes its number. Yields the number, None where nothing
    is traced."""
    current = _SEARCH.get()
    if current is not None and current["doc"] == document_id:
        yield current["sid"]
        return
    if not enabled() or _root_of() is None or document_id is None:
        yield None
        return
    sid = _number(document_id, "sid")
    state = {"doc": document_id, "sid": sid, "vector": {}}
    token = _SEARCH.set(state)
    _thread.search = (document_id, sid)
    try:
        event("search", document_id, sid=sid, **about)
        yield sid
    finally:
        _SEARCH.reset(token)


def search_state(document_id: Optional[int] = None) -> Optional[dict]:
    """The search running here (`searching`), None where none runs or it
    is another document's."""
    current = _SEARCH.get()
    if current is None or (document_id is not None
                           and current["doc"] != document_id):
        return None
    return current


def last_search(document_id: Optional[int] = None) -> Optional[int]:
    """The number of the search this thread began last, None where it began
    none, or none of *document_id*."""
    last = getattr(_thread, "search", None)
    if last is None or (document_id is not None and last[0] != document_id):
        return None
    return last[1]


def in_search(kind: str, document_id: Optional[int], /, **fields) -> None:
    """An event of the search running here, under its number; one written
    where no search of the document runs begins a search of its own
    (`searching`) and is written under that."""
    if not enabled() or _root_of() is None or document_id is None:
        return
    current = search_state(document_id)
    if current is not None:
        event(kind, document_id, sid=current["sid"], **fields)
        return
    with searching(document_id, implicit=True) as sid:
        event(kind, document_id, sid=sid, **fields)


def ms_since(started: float) -> int:
    """Milliseconds since *started* (`time.time()`)."""
    return int((time.time() - started) * 1000)


def event(kind: str, document_id: Optional[int] = None, /, **fields) -> None:
    """One line of trace. Never raises: a broken trace must not kill a harvest.

    Both arguments are positional-only: an event's own fields are free-form
    and several of them are called `kind` or `status`, which would otherwise
    collide with the signature rather than land in the record.
    """
    pending = None
    reports = _reports(kind, fields)
    if reports:
        pending = getattr(_thread, "exchange", None)
        _thread.exchange = None
    if not enabled() or _root_of() is None or document_id is None:
        return
    try:
        record = {"t": kind, "doc": document_id}
        record.update(fields)
        if reports:
            _numbered(kind, document_id, record)
        pieces: dict = {}
        if pending is not None:
            request, response, error, times, once = pending
            record["input"] = _input(request, pieces)
            record["output"] = _output(response, error)
            record.update(_times(times))
            if once:
                record["once"] = True
        _put(document_id, pieces,
             json.dumps(record, ensure_ascii=False, default=str))
    except Exception as exc:                      # pragma: no cover - defensive
        log.debug("trace: %s dropped: %s", kind, exc)


def flush(document_id: Optional[int] = None) -> None:
    """Push what is buffered to disk, for one document or for all of them:
    every line handed over before."""
    if not enabled() or _root_of() is None:
        return

    def work(held: dict) -> None:
        files = held["files"]
        targets = ([files[document_id]] if document_id in files
                   else list(files.values()) if document_id is None else [])
        for handle in targets:
            try:
                handle.flush()
            except Exception:                     # pragma: no cover - defensive
                pass

    _do(work)


def close_stage() -> None:
    """End the request log `open_stage` began: close every trace and forget
    the stage's head, so that what traces next in the process starts with a
    head of its own or with none."""
    close()
    set_head(None)


def close() -> None:
    """Close every open trace, with every line handed over before. Safe to
    call twice."""
    def work(held: dict) -> None:
        for handle in held["files"].values():
            try:
                handle.close()
            except Exception:                     # pragma: no cover - defensive
                pass
        held["files"].clear()
        held["written"].clear()

    _do(work)
    with _numbers.changing() as numbers:
        numbers.clear()


# -- a request, without what repeats --------------------------------------------

def _ref(text: str, pieces: dict) -> Optional[str]:
    """The reference *text* is written under, or None where the text is no
    longer than `trace_piece_min_chars` (by default the length of a
    reference)."""
    key = hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]
    if len(text) <= run_value("trace_piece_min_chars"):
        return None
    pieces[key] = text
    return key


def _split(obj: dict, pieces: dict) -> tuple:
    """(*obj* with every value a reference stands for set to None, {key:
    reference})."""
    kept, refs = {}, {}
    for key, value in obj.items():
        ref = _ref(json.dumps(value, ensure_ascii=False, default=str), pieces)
        if ref is None:
            kept[key] = value
        else:
            kept[key] = None
            refs[key] = ref
    return kept, refs


def _written_as(text: str, dump: dict) -> bool:
    """Can *text* be a JSON object as *dump* writes one? Its first key
    stands where that writing puts it: right after the brace, or on a line
    of its own indented as far as the writing indents; an empty object is
    written alike by every writing."""
    if text == "{}":
        return True
    indent = dump.get("indent")
    return text.startswith('{"' if indent is None
                           else "{\n" + " " * indent + '"')


def _text(text: str, pieces: dict):
    """A message text: as it is, a reference to it, or a JSON object split at
    its keys with the writing that made it. A text no writing of `DUMPS`
    can have made (`_written_as`: the harvest's messages are indented by
    one) is not read as JSON at all (owner decision 2026-12-08, "Nicht
    immer messen, einfach schneller machen")."""
    if text.lstrip().startswith("{"):
        dumps = [dump for dump in DUMPS if _written_as(text, dump)]
        try:
            obj = json.loads(text) if dumps else None
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            for dump in dumps:
                if json.dumps(obj, **dump) == text:
                    kept, refs = _split(obj, pieces)
                    return {"json": kept, "dump": dump, "pieces": refs}
    ref = _ref(text, pieces)
    return text if ref is None else {"piece": ref}


def _message(message, pieces: dict):
    if not isinstance(message, dict):
        return message
    out = dict(message)
    content = message.get("content")
    if isinstance(content, str):
        out["content"] = _text(content, pieces)
    elif isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text" \
                    and isinstance(part.get("text"), str):
                parts.append({**part, "text": _text(part["text"], pieces)})
                continue
            # A picture: its data travels once, whatever asks about it.
            ref = _ref(json.dumps(part, ensure_ascii=False, default=str),
                       pieces)
            parts.append(part if ref is None else {"piece": ref})
        out["content"] = parts
    return out


def _input(request: dict, pieces: dict) -> dict:
    """The request as sent: its messages each without what repeats, and every
    other argument a reference stands for set to None and named under
    `pieces`."""
    rest = {k: v for k, v in request.items() if k != "messages"}
    kept, refs = _split(rest, pieces)
    out = dict(kept)
    out["messages"] = [_message(m, pieces)
                       for m in request.get("messages") or ()]
    if refs:
        out["pieces"] = refs
    return out


def _output(response, error) -> dict:
    """What came back: the reply's text and why it ended, and its reasoning
    where the server sent one; or the error the request ended in."""
    if error is not None:
        return {"error": f"{type(error).__name__}: {error}"}
    try:
        choice = response.choices[0]
    except (AttributeError, IndexError, TypeError):
        return {"error": "no choice in the reply"}
    message = choice.message
    out = {"content": getattr(message, "content", None),
           "finish": getattr(choice, "finish_reason", None)}
    reasoning = getattr(message, "reasoning_content", None)
    if reasoning:
        out["reasoning"] = reasoning
    return out


# -- reading ------------------------------------------------------------------

def is_trace(path) -> bool:
    name = Path(path).name
    return name.endswith(SUFFIX) or name.endswith(PLAIN)


def name_of(path) -> str:
    """The document name a trace file is written under."""
    name = Path(path).name
    for suffix in (SUFFIX, PLAIN):
        if name.endswith(suffix):
            return name[:-len(suffix)]
    return Path(path).stem


def path_of(directory, name: str) -> Optional[Path]:
    """The trace of *name* in *directory*, or None where there is none."""
    for suffix in (SUFFIX, PLAIN):
        path = Path(directory) / f"{name}{suffix}"
        if path.is_file():
            return path
    return None


def files(directory) -> list:
    """Every trace in *directory*, one per name in name order; where a name
    has both files, the compressed one, which is the later run's."""
    found: dict = {}
    for path in sorted(Path(directory).glob(f"*{PLAIN}*")):
        if not is_trace(path):
            continue
        name = name_of(path)
        if name not in found or path.name.endswith(SUFFIX):
            found[name] = path
    return [found[name] for name in sorted(found)]


def lines(path, kinds: Optional[Iterable[str]] = None) -> Iterator[dict]:
    """The events of a trace file of either kind, pieces among them; none for
    a file that is not there. A run that was killed leaves a last line cut
    short or a compressed stream without its end: reading stops there, with
    everything before it.

    *kinds*, where given, are the only events read. A line that does not name
    one of them anywhere is passed over without being parsed, which spares
    the requests and pieces that make most of a trace; the order of an
    event's keys decides nothing."""
    path = Path(path)
    opener = gzip.open if path.name.endswith(".gz") else open
    wanted = set(kinds) if kinds is not None else None
    marks = (tuple(json.dumps(kind) for kind in wanted)
             if wanted is not None else ())
    try:
        handle = opener(path, "rt", encoding="utf-8")
    except OSError:
        return
    with handle:
        try:
            for line in handle:
                if wanted is not None and not any(mark in line
                                                  for mark in marks):
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(record, dict) or (
                        wanted is not None and record.get("t") not in wanted):
                    continue
                yield record
        except (EOFError, zlib.error, OSError):
            return


def pieces_of(events) -> dict:
    """{reference: text} of the pieces among *events*."""
    return {e["id"]: e.get("text") for e in events
            if e.get("t") == PIECE and isinstance(e.get("id"), str)}


def head_of(events, pieces: Optional[dict] = None) -> dict:
    """The head of a trace (`run`, `_write_head`), each value written as a
    piece put back; {} where the trace has none. *pieces* are those of its
    file (`pieces_of`), read from *events* where not given."""
    pieces = pieces_of(events) if pieces is None else pieces
    for record in events:
        if record.get("t") != "run":
            continue
        out = {}
        for key, value in record.items():
            if key in ("t", "doc"):
                continue
            if isinstance(value, dict) and set(value) == {"piece"} \
                    and value["piece"] in pieces:
                try:
                    value = json.loads(pieces[value["piece"]])
                except (TypeError, ValueError):
                    pass
            out[key] = value
        return out
    return {}


def _back(value, refs: dict, pieces: dict):
    out = dict(value)
    for key, ref in refs.items():
        out[key] = json.loads(pieces[ref])
    return out


def _text_back(value, pieces: dict):
    if isinstance(value, str):
        return value
    if "piece" in value:
        return pieces[value["piece"]]
    obj = _back(value["json"], value.get("pieces") or {}, pieces)
    return json.dumps(obj, **(value.get("dump") or {}))


def sent(record: dict, pieces: dict) -> Optional[dict]:
    """The request *record* reports, as it was sent, or None where it carries
    none. *pieces* are the pieces of its file (`pieces_of`)."""
    given = record.get("input")
    if not isinstance(given, dict):
        return None
    rest = {k: v for k, v in given.items() if k not in ("messages", "pieces")}
    out = _back(rest, given.get("pieces") or {}, pieces)
    messages = []
    for message in given.get("messages") or ():
        message = dict(message)
        content = message.get("content")
        if isinstance(content, list):
            message["content"] = [
                json.loads(pieces[part["piece"]])
                if isinstance(part, dict) and set(part) == {"piece"}
                else ({**part, "text": _text_back(part["text"], pieces)}
                      if isinstance(part, dict) and part.get("type") == "text"
                      else part)
                for part in content]
        elif content is not None:
            message["content"] = _text_back(content, pieces)
        messages.append(message)
    out["messages"] = messages
    return out
