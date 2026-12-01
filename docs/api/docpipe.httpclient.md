# docpipe.httpclient

`docpipe/httpclient.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

One HTTP client for the servers a stage asks beside its chat client: the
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

## Functions

### client

```python
def client() -> httpx.Client
```

The one client of this process, built at the first request.

### post

```python
def post(url: str, **kwargs) -> httpx.Response
```

`httpx.post` through the one client.

### get

```python
def get(url: str, **kwargs) -> httpx.Response
```

`httpx.get` through the one client.

[Back to the index](../README.md)
