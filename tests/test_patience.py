"""A request whose server failed is asked again until it answers, in every
step that asks a server (owner decision 2026-12-14, "Überall gleich"); a
refusal and a fault of our own code are not asked again here.

Each promise has a case that breaks it by construction: a server that only
ever refuses, code that fails on its own, a run told to halt, an embedder of
the harvest that has its own rule.
"""
from __future__ import annotations

import httpx
import pytest

from docpipe import rules
from docpipe.chunking.embedding import ApiIndexEmbedder
from docpipe.embedding.api import ApiEmbedder
from docpipe.providers import patience


class Status(Exception):
    def __init__(self, status_code: int):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


def flaky(failures: list, answer="served"):
    """A call that raises each of *failures* in turn, then answers."""
    left = list(failures)
    calls = []

    def call():
        calls.append(1)
        if left:
            raise left.pop(0)
        return answer
    call.calls = calls
    return call


@pytest.fixture
def no_limit(monkeypatch):
    real = rules.get
    monkeypatch.setattr(patience.rules, "get", lambda name, *a, **k:
                        0 if name == "server_retry_most" else real(name, *a, **k))


def test_broken_connections_are_asked_again_until_served(no_limit):
    waits = []
    call = flaky([ConnectionResetError("reset by peer"),
                  httpx.RemoteProtocolError("Server disconnected"),
                  Status(503), Status(429)])
    assert patience.until_served(call, "t", wait=waits.append) == "served"
    assert len(call.calls) == 5 and len(waits) == 4


def test_a_refusal_is_raised_at_once(no_limit):
    call = flaky([Status(400)])
    with pytest.raises(Status):
        patience.until_served(call, "t", wait=lambda s: None)
    assert len(call.calls) == 1


def test_a_fault_of_our_own_code_is_raised_at_once(no_limit):
    call = flaky([ValueError("ours")])
    with pytest.raises(ValueError):
        patience.until_served(call, "t", wait=lambda s: None)
    assert len(call.calls) == 1


def test_a_halted_process_stops_asking(no_limit):
    call = flaky([ConnectionResetError("reset")] * 5)
    with pytest.raises(ConnectionResetError):
        patience.until_served(call, "t", halted=lambda: True,
                              wait=lambda s: None)
    assert len(call.calls) == 1


def test_server_retry_most_bounds_it_where_set(monkeypatch):
    real = rules.get
    monkeypatch.setattr(patience.rules, "get", lambda name, *a, **k:
                        2 if name == "server_retry_most" else real(name, *a, **k))
    call = flaky([Status(500)] * 5)
    with pytest.raises(Status):
        patience.until_served(call, "t", wait=lambda s: None)
    assert len(call.calls) == 3


def test_a_step_may_keep_one_failure_for_itself(no_limit):
    """The transcription keeps a timeout: its next attempt differs."""
    call = flaky([httpx.ReadTimeout("slow")])
    with pytest.raises(httpx.ReadTimeout):
        patience.until_served(call, "t", wait=lambda s: None,
                              again=lambda e: isinstance(e, ConnectionError))
    assert len(call.calls) == 1


def embedder(failures: list) -> ApiEmbedder:
    post = flaky(failures, answer={"data": [{"embedding": [3.0, 4.0]}],
                                   "usage": {"prompt_tokens": 2}})
    return ApiEmbedder(base_url="http://127.0.0.1:9", model="m",
                       form="messages", post=lambda body: post())


def test_the_index_embedder_is_served_after_resets(no_limit, monkeypatch):
    monkeypatch.setattr(patience.time, "sleep", lambda s: None)
    index = ApiIndexEmbedder(embedder([ConnectionResetError("reset"),
                                       httpx.RemoteProtocolError("gone")]))
    vector = index.process_one({"text": "a"})
    assert [round(float(x), 3) for x in vector] == [0.6, 0.8]


def test_the_harvest_embedder_keeps_its_own_rule(no_limit):
    """Without the index around it the first reset is the caller's, whose
    rule (`runner.persistently`) asks again and counts it."""
    plain = embedder([ConnectionResetError("reset")])
    with pytest.raises(ConnectionResetError):
        plain.one({"text": "a"})
