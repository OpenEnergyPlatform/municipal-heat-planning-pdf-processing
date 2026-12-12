# docpipe.extraction.throttle

`docpipe/extraction/throttle.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

throttle.py: How many model requests the harvest keeps open, steered by the
server's own queue.

A fixed number of client threads left the server idle: at 140 requests in
flight vLLM reported nothing waiting and 58 percent of its KV cache in use,
so the harvest, not the four GPUs, set the pace. The right number is not a
constant either. It moves with what is being asked (a field request over two
passages is a fraction of a rows request over a table) and with how much of
each prompt the server already holds in its prefix cache.

So the limit is steered while the run goes (additive increase, multiplicative
decrease). Every few seconds the controller reads the server's /metrics:

  up    the KV cache below `limit_kv_grow`, and the client actually using
        the limit it has
  down  the KV cache at `limit_kv_high`, or a preemption

Requests waiting at the server are no reason either way (owner decision
2026-12-12, "Bremse am Speicher"). A request waits whenever the server's step
cannot take its prompt yet, which with long prompts is nearly always: a limit
that fell after two looks with any request waiting, and did not grow while
one waited, held a scenario harvest at 16 requests from 15:00 to
16:30 while the KV cache of its server stood at 22 to 64 percent. A server
that cannot keep up fills its cache and preempts; those are the signs.

The time per output token is not a reason to step down: it grows with every
sequence in the batch while the tokens per second of the whole batch still
rise, and those are what the harvest waits for. The rule `limit_token_time_s`
makes it one for a server shared with interactive users.

Every number here is a rule (`limit_*`), read where it is used and not once
when the module is loaded.

After a step down it holds for a few samples, so the server can drain before
it is pushed again. A server without /metrics gets no limit at all, and one
that stops answering them leaves the limit where it is. The limit decides only
when a request is sent, never what it asks or what is accepted from its answer.

A hosted API shows no queue. What it does say is "not now": a 429, which
closes the endpoint's gate (docpipe/providers/governor.py). The limit of a
hosted run is steered by that alone: it starts at the minimum, grows while
every request is served and the limit is in use, and steps down each time the
API asks to wait.

## Classes

### AdaptiveLimit

```python
class AdaptiveLimit
```

A semaphore whose size can change while requests hold it. Each bound
that is not given is the rule's (`limit_start`, `limit_least`,
`limit_most`).

#### AdaptiveLimit.\_\_init\_\_

```python
def __init__(self, start: Optional[int] = None,
             minimum: Optional[int] = None,
             maximum: Optional[int] = None)
```

#### AdaptiveLimit.limit

```python
@property
def limit(self) -> int
```

#### AdaptiveLimit.in_flight

```python
@property
def in_flight(self) -> int
```

#### AdaptiveLimit.take_peak

```python
def take_peak(self) -> int
```

The most requests open at once since the last call.

#### AdaptiveLimit.acquire

```python
def acquire(self) -> None
```

#### AdaptiveLimit.release

```python
def release(self) -> None
```

#### AdaptiveLimit.resize

```python
def resize(self, limit: int) -> int
```

### Limited

```python
class Limited
```

A client whose chat.completions.create waits for a place in *limit*.

The client's own timeout starts once the place is taken: waiting here is
the harvest's queue, not the server's slowness.

#### Limited.\_\_init\_\_

```python
def __init__(self, client, limit: AdaptiveLimit)
```

#### Limited.create

```python
def create(self, *args, **kwargs)
```

### Sample

```python
@dataclass
class Sample
```

One reading of the server, differences taken against the last one.

Fields:

- `running: float`
- `waiting: float`
- `kv: float`: fraction of KV cache blocks in use
- `preempted: float = 0.0`: preemptions since the last sample
- `tpot: Optional[float] = None`: mean seconds per output token

### Reader

```python
class Reader
```

Samples the server's /metrics, turning counters into differences.

#### Reader.\_\_init\_\_

```python
def __init__(self, base_url: str, timeout: Optional[float] = None)
```

#### Reader.fetch

```python
def fetch(self) -> str
```

#### Reader.sample

```python
def sample(self) -> Optional[Sample]
```

### Controller

```python
class Controller
```

Decides the next limit from one sample; no threads, no I/O.

#### Controller.\_\_init\_\_

```python
def __init__(self, limit: AdaptiveLimit, *, step: Optional[int] = None,
             backoff: Optional[float] = None,
             kv_grow: Optional[float] = None,
             kv_high: Optional[float] = None,
             tpot_max: Optional[float] = None)
```

#### Controller.decide

```python
def decide(self, sample: Sample, used: int) -> tuple
```

(new limit, reason) for *sample*, *used* the peak requests open.
The requests waiting at the server decide nothing (see the top of
this module).

### RateController

```python
class RateController
```

Decides the next limit from whether the API asked to wait.

#### RateController.\_\_init\_\_

```python
def __init__(self, limit: AdaptiveLimit, *, step: Optional[int] = None,
             backoff: Optional[float] = None)
```

#### RateController.limited

```python
def limited(self) -> None
```

The gate's listener: the API has just asked to wait.

#### RateController.decide

```python
def decide(self, used: int, closed: bool = False) -> tuple
```

(new limit, reason), *used* the peak requests open.

While the gate is *closed* the limit does not grow: the requests
that wait at the gate hold their places, so the limit looks in use
when nothing is being asked.

## Functions

### parse_metrics

```python
def parse_metrics(text: str) -> dict
```

{metric name: value summed over its label sets} from Prometheus text.

### start_hosted

```python
def start_hosted(gate, *, limit: Optional[AdaptiveLimit] = None,
                 poll: Optional[float] = None) -> AdaptiveLimit
```

An adaptive limit for a hosted API, steered by its gate. It starts at
the rule `limit_start_hosted`, the fewest requests (`limit_least`) where
that says 0.

### start

```python
def start(base_url: str, *, limit: Optional[AdaptiveLimit] = None,
          reader: Optional[Reader] = None,
          poll: Optional[float] = None) -> Optional[AdaptiveLimit]
```

An adaptive limit and the daemon thread that steers it.

None when the server does not serve vLLM's /metrics: without a queue to
read there is nothing to steer by, and the thread pools bound the
requests as they did before (rule `limit_without_metrics` none). With
the rule at fixed the limit stays where `limit_start` puts it.

[Back to the index](../README.md)
