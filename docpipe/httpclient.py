"""One HTTP client for the servers a stage asks beside its chat client: the
embedder, the reranker and the tokenizer of a served model.

A request sent with `httpx.post` builds a client of its own, and a new client
loads the CA bundle into an SSL context: about 0.3 s of CPU, under the GIL,
for a request whose round trip to a server on the same node takes 3 ms. The
embedding step sent one such request per entry and the reranker one per
search, so the threads that sent them waited for each other's clients
(measured 2026-12-01 against the stand-in: 223 entries took 38 s, 31 of them
in building clients; with one client, a request took 2.8 ms instead of
335 ms). The one client here is built once (`shared.Once`) and serves every
thread; each request still names its own timeout and headers. Its
connections are not bounded, as they were not with a client per request, so
no thread waits for another's connection.

Nor for another's turn in a pool (`Clients`): each request goes out through
a client that no other thread uses meanwhile. In one pool for all, every
request took the pool's lock, and the thread holding it looked at each idle
connection's socket in turn, giving the interpreter up for every look; the
senders of a node check waited a sixth of their time for that lock
(measured 2026-12-09 on the stored harvest of two plans, 31,487 requests).
A request takes an idle client without a lock; only where none is idle does
it take the lock, to make one or to wait for one given back. The chat client
of the run is one of these too (`runner.shared_http`), with as many clients
as the run may have requests open.
"""
from __future__ import annotations

import ssl
import threading
from typing import Optional

import httpx

from . import shared


def _certificates() -> ssl.SSLContext:
    return httpx.create_ssl_context()


_CERTIFICATES = shared.Once(_certificates, "certificates of the HTTP clients")


def certificates() -> ssl.SSLContext:
    """The certificates every client of the process checks a server with,
    loaded once."""
    return _CERTIFICATES.get()


class Clients(httpx.Client):
    """One client to hand around, which sends each request through a client
    of its own (`take`) that no other thread uses until the request is
    answered: one that is idle, else a new one where fewer than *most* are
    made (None: no bound), else the first one given back. An idle one is
    taken and given back without a lock: in CPython a list's pop and append
    are each one step that no other thread interrupts. Each keeps one
    connection open between its requests, so that no more connections stay
    open than clients are made, and no more are made than requests were in
    flight at once. All of them check servers with the same certificates
    (`certificates`)."""

    def __init__(self, most: Optional[int] = None, **kwargs):
        kwargs = {**kwargs, "verify": certificates()}
        super().__init__(**kwargs)
        self.most = most
        self._kwargs = {**kwargs, "limits": httpx.Limits(
            max_connections=None, max_keepalive_connections=1)}
        self._idle: list = []
        self._made: list = []
        self._count = 0
        # Threads that wait for a client given back, changed under _turn.
        self._waiting = 0
        self._turn = threading.Condition()

    def take(self) -> httpx.Client:
        """A client no other thread uses until it is given back (`give`)."""
        try:
            return self._idle.pop()
        except IndexError:
            pass
        with self._turn:
            self._waiting += 1
            try:
                while True:
                    if self._idle:
                        return self._idle.pop()
                    if self.most is None or self._count < self.most:
                        self._count += 1
                        break
                    self._turn.wait()
            finally:
                self._waiting -= 1
        try:
            one = httpx.Client(**self._kwargs)
        except BaseException:
            with self._turn:
                self._count -= 1
                self._turn.notify()
            raise
        with self._turn:
            self._made.append(one)
        return one

    def give(self, one: httpx.Client) -> None:
        """*one* back, for the next request. A thread that waits counts
        itself (`_waiting`) before it looks for an idle client, so one given
        back after its look finds it counted and wakes it."""
        self._idle.append(one)
        if self._waiting:
            with self._turn:
                self._turn.notify()

    def made(self) -> int:
        """How many clients of their own are made."""
        with self._turn:
            return self._count

    def send(self, request: httpx.Request, **kwargs) -> httpx.Response:
        if self.is_closed:
            raise RuntimeError("Cannot send a request, as the client has "
                               "been closed.")
        one = self.take()
        try:
            return one.send(request, **kwargs)
        finally:
            self.give(one)

    def close(self) -> None:
        with self._turn:
            made, self._made, self._idle = self._made, [], []
        for one in made:
            one.close()
        super().close()

    def __exit__(self, *exc) -> None:
        self.close()


def _build() -> httpx.Client:
    return Clients()


_CLIENT = shared.Once(_build, "the HTTP client of the servers")


def client() -> httpx.Client:
    """The one client of this process, built at the first request."""
    return _CLIENT.get()


def post(url: str, **kwargs) -> httpx.Response:
    """`httpx.post` through the one client."""
    return client().post(url, **kwargs)


def get(url: str, **kwargs) -> httpx.Response:
    """`httpx.get` through the one client."""
    return client().get(url, **kwargs)
