"""Every request of a run goes out through one client, which holds no more
connections than the requests the run may have open at once: a server
behind a proxy that takes about 20 connections refused the rest of a probe
whose eleven clients each kept their own.

- Two clients of the run share one client, AND it makes at most the run's
  limit of clients of its own.
- Each request goes out through a client that no other thread uses until it
  is answered (`httpclient.Clients`), AND no more of them are made than the
  limit: a request that finds all of them busy waits for one given back.
- A request that finds a client idle takes it without waiting for the lock
  another thread holds: in one pool for all, the senders of a node check
  waited a sixth of their time for the pool's lock.
"""
import threading
from types import SimpleNamespace

import pytest

from docpipe import httpclient
from docpipe import shared
from docpipe import rules
from docpipe.extraction import runner


@pytest.fixture
def fresh(monkeypatch):
    monkeypatch.setattr(runner, "_HTTP", shared.PerKey("http client"))
    monkeypatch.setattr(runner, "LIMIT", SimpleNamespace(maximum=18))
    monkeypatch.setattr(runner, "SCHEDULER", None)
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")
    rules.reset()
    yield
    rules.reset()
    made = runner._HTTP.peek("client")
    if made is not None:
        made.close()


def made(monkeypatch):
    """The keyword arguments of every client the run asks the provider for."""
    calls = []
    monkeypatch.setattr(runner.providers, "client",
                        lambda role, **kwargs: calls.append(kwargs) or object())
    return calls


def test_two_clients_of_a_run_share_one_of_the_run_s_size(fresh, monkeypatch):
    calls = made(monkeypatch)
    runner._client(), runner._client()
    first, second = (call["http_client"] for call in calls)
    assert first is second
    assert first.most == 18


def test_a_pool_of_its_own_per_client_is_found(fresh, monkeypatch):
    import httpx
    calls = made(monkeypatch)
    monkeypatch.setattr(runner, "shared_http",
                        lambda limit=None: httpx.Client())
    runner._client(), runner._client()
    first, second = (call["http_client"] for call in calls)
    assert first is not second


def held_apart(clients) -> bool:
    """Do two requests at once go out through two clients?"""
    first, second = clients.take(), clients.take()
    try:
        return first is not second
    finally:
        clients.give(second)
        clients.give(first)


class OneForAll:
    """One client for every request: what the promise rules out."""

    def __init__(self):
        self.one = object()

    def take(self):
        return self.one

    def give(self, one):
        pass


def test_each_request_goes_through_a_client_no_other_thread_uses():
    assert not held_apart(OneForAll())
    clients = httpclient.Clients(2)
    try:
        assert held_apart(clients)
        first, second = clients.take(), clients.take()
        got = []
        waiter = threading.Thread(target=lambda: got.append(clients.take()),
                                  daemon=True)
        waiter.start()
        waiter.join(0.3)
        # The third waits: no more clients are made than the limit.
        assert waiter.is_alive() and clients.made() == 2
        clients.give(second)
        waiter.join(5)
        assert got == [second] and clients.made() == 2
    finally:
        clients.close()


class Locked(httpclient.Clients):
    """Takes every client under the lock: what the promise rules out."""

    def take(self):
        with self._turn:
            return super().take()


def takes_while_locked(clients) -> bool:
    """Does a request take an idle client while another thread holds the
    lock of *clients*?"""
    clients.give(clients.take())
    held, release = threading.Event(), threading.Event()

    def hold():
        with clients._turn:
            held.set()
            release.wait(5)

    holder = threading.Thread(target=hold, daemon=True)
    holder.start()
    held.wait(5)
    got = []
    taker = threading.Thread(target=lambda: got.append(clients.take()),
                             daemon=True)
    taker.start()
    taker.join(0.5)
    took = bool(got)
    release.set()
    holder.join(5)
    taker.join(5)
    for one in got:
        clients.give(one)
    return took


def test_an_idle_client_is_taken_without_waiting_for_the_lock():
    for kind, takes in ((Locked, False), (httpclient.Clients, True)):
        clients = kind(2)
        try:
            assert takes_while_locked(clients) is takes, kind.__name__
        finally:
            clients.close()


def test_a_request_goes_out_through_a_client_of_its_own():
    import httpx

    def answer(request):
        return httpx.Response(200, json={"path": request.url.path})

    for most in (None, 2):
        clients = httpclient.Clients(most,
                                     transport=httpx.MockTransport(answer))
        try:
            for _ in range(2):
                reply = clients.post("http://server/v1/x", json={})
                assert reply.json() == {"path": "/v1/x"}
            # The second request took the client the first gave back.
            assert clients.made() == 1
        finally:
            clients.close()
        with pytest.raises(RuntimeError):
            clients.post("http://server/v1/x", json={})
