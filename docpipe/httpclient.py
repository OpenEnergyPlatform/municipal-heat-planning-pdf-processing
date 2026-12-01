"""One HTTP client for the servers a stage asks beside its chat client: the
embedder, the reranker and the tokenizer of a served model.

A request sent with `httpx.post` builds a client of its own, and a new client
loads the CA bundle into an SSL context: about 0.3 s of CPU, under the GIL,
for a request whose round trip to a server on the same node takes 3 ms. The
embedding step sent one such request per entry and the reranker one per
search, so the threads that sent them waited for each other's clients
(measured 2026-12-01 against the stand-in: 223 entries took 38 s, 31 of them
in building clients; with one client, a request took 2.8 ms instead of
335 ms). The one client here is built once (`shared.Once`), pools its
connections and serves every thread; each request still names its own
timeout and headers. Its connections are not bounded, as they were not with a
client per request, so no thread waits for another's connection.
"""
from __future__ import annotations

import httpx

from . import shared


def _build() -> httpx.Client:
    return httpx.Client(limits=httpx.Limits(max_connections=None))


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
