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

## Classes

### Clients

```python
class Clients(httpx.Client)
```

One client to hand around, which sends each request through a client
of its own (`take`) that no other thread uses until the request is
answered: one that is idle, else a new one where fewer than *most* are
made (None: no bound), else the first one given back. An idle one is
taken and given back without a lock: in CPython a list's pop and append
are each one step that no other thread interrupts. Each keeps one
connection open between its requests, so that no more connections stay
open than clients are made, and no more are made than requests were in
flight at once. All of them check servers with the same certificates
(`certificates`).

#### Clients.\_\_init\_\_

```python
def __init__(self, most: Optional[int] = None, **kwargs)
```

#### Clients.take

```python
def take(self) -> httpx.Client
```

A client no other thread uses until it is given back (`give`).

#### Clients.give

```python
def give(self, one: httpx.Client) -> None
```

*one* back, for the next request. A thread that waits counts
itself (`_waiting`) before it looks for an idle client, so one given
back after its look finds it counted and wakes it.

#### Clients.made

```python
def made(self) -> int
```

How many clients of their own are made.

#### Clients.send

```python
def send(self, request: httpx.Request, **kwargs) -> httpx.Response
```

#### Clients.close

```python
def close(self) -> None
```

## Functions

### certificates

```python
def certificates() -> ssl.SSLContext
```

The certificates every client of the process checks a server with,
loaded once.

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
