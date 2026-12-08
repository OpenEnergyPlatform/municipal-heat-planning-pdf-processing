"""The profile every test reads its spec, wording and decimal mark from,
and the stand-in for a model that answers in turn."""
import os
import sqlite3
from pathlib import Path

import pytest

os.environ.setdefault("DOCPIPE_PROFILE", "kwp")

_NO_REPLY = object()


@pytest.fixture(autouse=True)
def _nothing_read_from_the_oekg():
    """No test reads the OEKG over the network: each starts from an empty
    list of what it holds (`profiles.scenarios.known`); a test of the
    comparison hands its own list over."""
    from profiles.scenarios import known
    known.use({"bundles": [], "records": {}})
    yield
    known.use(None)


def step_node(kind: str, ident: str = "x") -> dict:
    """A step of *kind* as a flow draws it: a step of "Ask the model" with
    the preset of that name, else the box of the library of that name
    (owner decision 2026-11-12 evening: every question is "Ask the
    model")."""
    from docpipe.extraction import blocks
    from docpipe.extraction.presets import PRESETS
    blocks.LIBRARY.get("ask")           # the profiles' presets are read
    if kind in PRESETS:
        return {"id": ident, "box": "ask", "preset": kind}
    return {"id": ident, "box": kind}


def in_turn(said, what: str = "the model"):
    """A callable giving the replies *said* one by one. Asked once more
    than the test gave replies, it ends the test as failed: `pytest.fail`
    passes through the code's `except Exception`, which takes any other
    exception without a status for the server's failure and asks again
    without end (owner decision 2026-11-09), so a stand-in that ran dry
    would loop until the machine's memory is gone."""
    told = iter(said)
    count = len(said)

    def next_reply():
        got = next(told, _NO_REPLY)
        if got is _NO_REPLY:
            pytest.fail(f"{what} was asked more often than the test gave it "
                        f"replies ({count})", pytrace=False)
        return got

    return next_reply


# How long a test waits for a thread it started. The values index's build of
# three lines takes 0.5 to 1.2 s alone and took more than 10 s under the full
# suite's sixteen workers (2026-12-08); a minute leaves that room several
# times over and stays below the suite's faulthandler limit of 300 s, so a
# thread that hangs fails its own test, by name.
THREAD_WAIT = 60


def joined(*threads, seconds: float = THREAD_WAIT) -> None:
    """Waits until each of *threads* has ended, *seconds* at most for each,
    and fails the test where one has not: a join with a limit says nothing
    by itself, and a test that reads on reads half of what the thread makes,
    or holds a file the thread then cannot replace (the values index's test
    on 2026-12-08 opened the index while its build still ran)."""
    for thread in threads:
        thread.join(seconds)
        assert not thread.is_alive(), (
            f"{thread.name} has not ended after {seconds} s")


# What a test makes for its own use lies in pytest's temporary folder of the
# run, which pytest clears (it keeps the last three runs), not in the system's
# temporary folder, which nothing clears: on 2026-12-08 that held 4,743
# folders, each with nothing but the empty database of a graph test.
_RUN = {}


@pytest.fixture(scope="session", autouse=True)
def _temporary_folder_of_the_run(tmp_path_factory):
    """Hands pytest's temporary folder of the run to the helpers that are no
    fixtures (`empty_db`)."""
    _RUN["folder"] = tmp_path_factory
    yield
    _RUN.clear()


def empty_db() -> Path:
    """A database with no table: no document in it had pages a model read.
    A new one each time, in pytest's temporary folder of the run."""
    path = _RUN["folder"].mktemp("empty") / "empty.db"
    sqlite3.connect(path).close()
    return path
