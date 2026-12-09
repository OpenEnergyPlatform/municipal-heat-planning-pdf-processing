"""One thread writes every trace file (owner decision 2026-12-08, "Ja, wie
die Ernte"): a thread that traces hands its line over and goes on.

- A thread that traces does not wait while the writer is held up, AND
  `flush` waits for every line handed over before it.
- The lines of many threads all reach their files, each thread's in the
  order it handed them over, AND each piece stands once per file and before
  the first line that refers to it.
"""
import json
import threading

import pytest

from docpipe import rules, shared
from docpipe.extraction import trace


@pytest.fixture
def traced(tmp_path, monkeypatch):
    monkeypatch.setenv("EXTRACT_TRACE", "1")
    rules.reset()
    monkeypatch.setattr(trace, "_where", shared.Shared(
        (None, None), "trace folder"))
    trace.open_trace(tmp_path, lambda document_id: f"plan{document_id}")
    yield tmp_path
    trace.close()
    trace._thread.exchange = None


def held_up() -> threading.Event:
    """The writer held until the event returned is set."""
    held, release = threading.Event(), threading.Event()

    def work(_):
        held.set()
        release.wait(10)

    threading.Thread(target=trace._do, args=(work,), daemon=True).start()
    assert held.wait(5)
    return release


def finishes(target, *args, wait: float = 1.0, **kwargs) -> bool:
    """Does *target* return within *wait* seconds, run on a thread of its
    own?"""
    done = threading.Event()

    def run():
        target(*args, **kwargs)
        done.set()

    threading.Thread(target=run, daemon=True).start()
    return done.wait(wait)


def events_of(directory, name) -> list:
    return [e for e in trace.lines(trace.path_of(directory, name))
            if e["t"] != "run"]


def test_a_thread_that_traces_does_not_wait_for_the_writer(traced):
    release = held_up()
    try:
        assert finishes(trace.event, "read", 7, parameter="energy", values=1)
        # What waits for the lines handed over waits for the writer.
        assert not finishes(trace.flush, wait=0.3)
    finally:
        release.set()
    trace.close()
    assert [e["t"] for e in events_of(traced, "plan7")] == ["read"]


def pieces_first(events) -> bool:
    """Does each piece stand once, before the first line that refers to
    it?"""
    seen: set = set()
    for event in events:
        if event["t"] == trace.PIECE:
            if event["id"] in seen:
                return False
            seen.add(event["id"])
        elif event.get("ref") not in seen:
            return False
    return True


def test_the_lines_of_many_threads_reach_their_files_in_order(traced):
    assert not pieces_first([{"t": "read", "ref": "a"},
                             {"t": trace.PIECE, "id": "a"}])
    assert not pieces_first([{"t": trace.PIECE, "id": "a"},
                             {"t": trace.PIECE, "id": "a"}])

    def write(by):
        for n in range(300):
            document = 7 if n % 2 else 8
            key = f"piece{n % 7}"
            trace._put(document, {key: f"text {n % 7}"}, json.dumps(
                {"t": "read", "doc": document, "by": by, "n": n,
                 "ref": key}))

    threads = [threading.Thread(target=write, args=(by,)) for by in range(8)]
    for one in threads:
        one.start()
    for one in threads:
        one.join()
    trace.close()
    for name, odd in (("plan7", 1), ("plan8", 0)):
        events = events_of(traced, name)
        assert pieces_first(events)
        order: dict = {}
        for event in events:
            if event["t"] == "read":
                order.setdefault(event["by"], []).append(event["n"])
        assert order == {by: [n for n in range(300) if n % 2 == odd]
                         for by in range(8)}
