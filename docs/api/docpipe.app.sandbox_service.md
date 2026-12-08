# docpipe.app.sandbox_service

`docpipe/app/sandbox_service.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

sandbox_service.py: Localhost HTTP wrapper around a sandbox for model code.

The service keeps KWP_SANDBOX_PARALLEL containers for as long as it runs,
with resource limits, every capability dropped and an execution timeout, so
untrusted, possibly prompt-injected LLM code cannot reach the host. Each
request runs in one of them, and what the run left behind, its processes and
its files, is cleared before that container serves the next one. The server
binds loopback only and is guarded by a bearer token; it must not be exposed
directly.

Two backends (KWP_SANDBOX_BACKEND). `podman` (llm-sandbox) also takes the
containers' network. `apptainer`, for a machine with Apptainer and no podman,
keeps instances of a SIF (KWP_SANDBOX_IMAGE) that see none of the host's
files, its home or the service's environment, with a memory limit on each
run's data; they keep the host's network, which Apptainer can only take
where the system grants users a network namespace.

    POST /run   Authorization: Bearer <KWP_SANDBOX_TOKEN>
       body: {"code": "<python>", "context": {"var": <json-value>, ...},
              "timeout": <seconds>}
       ->   {"ok": bool, "stdout": str, "stderr": str,
             "exit_code": int|null, "error": str|null,
             "timeout_s": <seconds the run got>}
       The run gets the `timeout` asked for, else KWP_SANDBOX_TIMEOUT, and
       never more than KWP_SANDBOX_MAX_TIMEOUT.
    GET  /health -> {"ok": true}    (no auth; readiness probe)

`context` entries are injected as pre-defined variables (JSON-decoded)
before the submitted code runs. Every setting is read from the
environment; see the module below for the names and defaults.

Author: Felix Vossel

## Classes

### ApptainerPool

```python
class ApptainerPool
```

KWP_SANDBOX_PARALLEL instances of the image, started with the service
and kept until it ends; one run at a time in each.

#### ApptainerPool.\_\_init\_\_

```python
def __init__(self, image: str, parallel: int, acquire_timeout: float = 600)
```

#### ApptainerPool.start

```python
def start(self, name: str, work: Path) -> None
```

#### ApptainerPool.stop

```python
def stop(self, name: str) -> None
```

#### ApptainerPool.acquire

```python
def acquire(self)
```

#### ApptainerPool.release

```python
def release(self, name: str, work: Path, broken: bool) -> None
```

Back into the pool; an instance a run or its clearing broke is
started anew first, on an emptied work dir.

#### ApptainerPool.get_stats

```python
def get_stats(self) -> dict
```

#### ApptainerPool.close

```python
def close(self) -> None
```

### ApptainerSession

```python
class ApptainerSession
```

One instance of the pool for one run and its clearing, the shape of
llm-sandbox's PooledSandboxSession that `_run` uses.

#### ApptainerSession.\_\_init\_\_

```python
def __init__(self, pool_manager: ApptainerPool)
```

#### ApptainerSession.run

```python
def run(self, code: str, timeout: int)
```

### Handler

```python
class Handler(BaseHTTPRequestHandler)
```

#### Handler.do_GET

```python
def do_GET(self)
```

#### Handler.do_POST

```python
def do_POST(self)
```

#### Handler.log_message

```python
def log_message(self, *args)
```

## Functions

### data_limit_kb

```python
def data_limit_kb(size: str) -> int
```

KWP_SANDBOX_MEM ("512m", "2g", "524288k", bytes without a unit) in the
KiB `ulimit -d` takes.

### apptainer_env

```python
def apptainer_env(home: str) -> dict
```

The environment apptainer starts with: a path, and a home of the
service's own, where apptainer keeps its instances' state and logs.

### start_argv

```python
def start_argv(image: str, work: str, name: str) -> list
```

### run_argv

```python
def run_argv(name: str, script: str, timeout: int, mem_kb: int) -> list
```

A run of /sandbox/\<script> in the instance, under SUPERVISE: the data
limit and the time limit on the run itself, and nothing it started left
when it ends.

### clear_argv

```python
def clear_argv(name: str, script: str) -> list
```

The clearing, run without a wrapper: it kills every process of the
instance but its init and itself, and a wrapper would be one of them.

### applied_timeout

```python
def applied_timeout(asked) -> int
```

The seconds a run gets: what the client asked for (its rule
`code_timeout_s`), else this service's default, and never more than its
own maximum, which stays the operator's.

### run_code

```python
def run_code(code: str, context: dict | None, timeout: int) -> dict
```

The run, with the limit it was given (`timeout_s`) in the answer.

### open_pool

```python
def open_pool()
```

The containers of this service, made when it starts.

### wait_until_ready

```python
def wait_until_ready(pool, timeout: float, clock=time.monotonic,
                     sleep=time.sleep) -> None
```

Back once every container of the pool stands idle. A run that came
before would make a container of its own while podman is still starting,
and failed so in a job.

### main

```python
def main(argv=None) -> None
```

[Back to the index](../README.md)
