#!/usr/bin/env python3
"""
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
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

try:
    from llm_sandbox.const import SandboxBackend
    from llm_sandbox.pool import (PoolConfig, PooledSandboxSession,
                                  create_pool_manager)
except ImportError:                 # the one package only this service needs
    # Said when the service is started (`main`), not here: `--help` has
    # to answer on a machine that does not have it.
    SandboxBackend = PoolConfig = PooledSandboxSession = None
    create_pool_manager = None

TOKEN = os.environ.get("KWP_SANDBOX_TOKEN", "")
IMAGE = os.environ.get("KWP_SANDBOX_IMAGE", "localhost/kwp-sandbox:latest")
HOST = os.environ.get("KWP_SANDBOX_HOST", "127.0.0.1")
PORT = int(os.environ.get("KWP_SANDBOX_PORT", "8600"))
DEFAULT_TIMEOUT = int(os.environ.get("KWP_SANDBOX_TIMEOUT", "20"))
MAX_TIMEOUT = int(os.environ.get("KWP_SANDBOX_MAX_TIMEOUT", "30"))
MEM = os.environ.get("KWP_SANDBOX_MEM", "512m")
PARALLEL = int(os.environ.get("KWP_SANDBOX_PARALLEL", "1"))
BACKEND = os.environ.get("KWP_SANDBOX_BACKEND", "podman")

# Container hardening. `network_mode: none` is the key guard. Resource limits are
# best-effort under rootless cgroupfs but do not break container creation.
# `stop_signal`: the idle process of the image ignores SIGTERM, and every stop
# would wait ten seconds for it. Podman takes the number only.
HARDENING = {
    "network_mode": "none",
    "mem_limit": MEM,
    "pids_limit": 128,
    "cap_drop": ["ALL"],
    "security_opt": ["no-new-privileges"],
    "stop_signal": 9,
}

# Runs at a time, one container each, one by default; keeps resource use
# bounded. A harvest has a machine to itself and many short runs.
_LOCK = threading.BoundedSemaphore(PARALLEL)

# Kept for as long as the service runs: a pool's defaults retire a container
# after five idle minutes and after an hour.
POOL_CONFIG = {"max_pool_size": PARALLEL, "min_pool_size": PARALLEL,
               "idle_timeout": None, "max_container_lifetime": None,
               "acquisition_timeout": 600}
POOL = None                         # the containers, opened by `main`
# Seconds the containers may take to stand, one after the other.
READY_TIMEOUT = int(os.environ.get("KWP_SANDBOX_READY_TIMEOUT", "900"))

# What a run left goes before its container serves the next one: every
# process but the container's own, every file in the work dir and the temp
# dirs but the venv the pool built there.
CLEAR = """
import os, shutil, signal
mine = os.path.abspath(__file__)
for pid in os.listdir("/proc"):
    if pid.isdigit() and int(pid) not in (1, os.getpid()):
        try:
            os.kill(int(pid), signal.SIGKILL)
        except OSError:
            pass
for top in ("/sandbox", "/tmp", "/var/tmp", "/dev/shm"):
    if not os.path.isdir(top):
        continue
    for name in os.listdir(top):
        path = os.path.join(top, name)
        if name in (".sandbox-venv", ".sandbox-pip-cache") or path == mine:
            continue
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        else:
            os.remove(path)
"""
CLEAR_TIMEOUT = 20

# ── The apptainer backend ────────────────────────────────────────────────────
# Each instance binds a work dir of its own at /sandbox and nothing else of the
# host: --containall gives it its own /tmp, /var/tmp and /dev/shm, its own
# processes and none of the service's environment; --no-mount bind-paths drops
# the directories the system configuration binds into every container (on a
# cluster the workspace with its keys). Apptainer starts with only the
# environment below, so none of the job's APPTAINERENV_ names (the keys among
# them) and no bind list reaches a container. One numerical thread per run: a
# library that starts a thread per core of the host would spend the memory
# limit on their stacks.
APPTAINER = "apptainer"
RUN_ENV = ("OPENBLAS_NUM_THREADS=1", "OMP_NUM_THREADS=1", "MKL_NUM_THREADS=1")
# What apptainer itself may take beyond a run's own limit, before the
# service gives up on the call.
APPTAINER_SLACK = 30
# Seconds the output of a call killed at its limit may stay open: a process
# that left the call's process group holds it for as long as it lives.
PIPE_WAIT = 5

# The wrapper of each run, handed to `python3 -I -c` in the instance with the
# data limit in KiB, the time limit and the script. The run is its child, and
# it is the subreaper of all the run starts: a process the run left in a
# session of its own or behind a double fork comes back to it when its
# parent ends, and it ends only when none is left. Without it such a process
# went to the instance's init and kept the run's output open, and the service
# waited for it (a rehearsal, 2026-12-07). Its exit status is the
# run's, a signal 128 plus its number as podman reports it, and a run stopped
# at its time limit says so on stderr. Part of this file, because a job runs
# the service as this one file.
SUPERVISE = r'''
import os, signal, subprocess, sys

SIGKILL = getattr(signal, "SIGKILL", 9)


def exit_status(code):
    """A return code as a shell reports it: a signal 128 plus its number."""
    return 128 - code if code < 0 else code


def parent_in_stat(text):
    """The parent's pid in /proc/<pid>/stat; the command name in brackets
    before it may hold spaces and brackets of its own."""
    return int(text.rsplit(")", 1)[1].split()[1])


def children(me, proc="/proc"):
    found = []
    for name in os.listdir(proc):
        if name.isdigit():
            try:
                with open(os.path.join(proc, name, "stat"),
                          errors="replace") as stat:
                    if parent_in_stat(stat.read()) == me:
                        found.append(int(name))
            except (OSError, IndexError, ValueError):
                pass                    # ended while it was read
    return found


def clear(me, kill=os.kill, wait=os.waitpid, children=children):
    """Kill every child and wait for one to end, until none is left: what a
    killed process started comes back to *me* and is killed next."""
    while True:
        for pid in children(me):
            try:
                kill(pid, SIGKILL)
            except OSError:
                pass
        try:
            wait(-1, 0)
        except ChildProcessError:
            return


def become_subreaper():
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(36, 1, 0, 0, 0) != 0:     # PR_SET_CHILD_SUBREAPER
        sys.stderr.write("sandbox: not the subreaper of the run (errno %d), "
                         "what it leaves is cleared after it\n"
                         % ctypes.get_errno())


def limit_data(kib):
    import resource
    resource.setrlimit(resource.RLIMIT_DATA, (kib * 1024, kib * 1024))


def main(argv, popen=subprocess.Popen, subreaper=become_subreaper,
         reap=clear):
    data_kib, limit, script = int(argv[0]), int(argv[1]), argv[2]
    subreaper()
    run = popen([sys.executable, "-I", script],
                preexec_fn=lambda: limit_data(data_kib))
    try:
        code = run.wait(timeout=limit)
    except subprocess.TimeoutExpired:
        run.kill()
        code = run.wait()
        sys.stderr.write("\nthe run was stopped at its time limit of %d s\n"
                         % limit)
        sys.stderr.flush()
    reap(os.getpid())
    return exit_status(code)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
'''


def _apptainer(argv: list, env: dict, timeout: float, cwd=None):
    """One call of apptainer: (exit code, stdout, stderr), a signal as 128
    plus its number; exit code None where it took longer than *timeout* and
    was killed with its children."""
    proc = subprocess.Popen([APPTAINER, *argv], env=env, cwd=cwd,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            start_new_session=True)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        try:
            out, err = proc.communicate(timeout=PIPE_WAIT)
        except subprocess.TimeoutExpired:
            proc.stdout.close()
            proc.stderr.close()
            proc.wait()
            out = err = b""
        return None, _text(out), _text(err)
    code = proc.returncode
    return (128 - code if code < 0 else code), _text(out), _text(err)


def _text(data: bytes) -> str:
    return (data or b"").decode("utf-8", errors="replace")


def data_limit_kb(size: str) -> int:
    """KWP_SANDBOX_MEM ("512m", "2g", "524288k", bytes without a unit) in the
    KiB `ulimit -d` takes."""
    size = str(size).strip().lower().rstrip("b")
    units = {"k": 1, "m": 1024, "g": 1024 ** 2}
    if size and size[-1] in units:
        return max(1, int(float(size[:-1]) * units[size[-1]]))
    return max(1, int(size) // 1024)


def apptainer_env(home: str) -> dict:
    """The environment apptainer starts with: a path, and a home of the
    service's own, where apptainer keeps its instances' state and logs."""
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home,
            "LANG": "C.UTF-8"}


def start_argv(image: str, work: str, name: str) -> list:
    return ["instance", "start", "--containall", "--no-home",
            "--no-mount", "bind-paths", "--bind", f"{work}:/sandbox",
            image, name]


def run_argv(name: str, script: str, timeout: int, mem_kb: int) -> list:
    """A run of /sandbox/<script> in the instance, under SUPERVISE: the data
    limit and the time limit on the run itself, and nothing it started left
    when it ends."""
    return ["exec", "--cleanenv", "--pwd", "/sandbox", f"instance://{name}",
            "env", *RUN_ENV, "python3", "-I", "-c", SUPERVISE,
            str(mem_kb), str(timeout), f"/sandbox/{script}"]


def clear_argv(name: str, script: str) -> list:
    """The clearing, run without a wrapper: it kills every process of the
    instance but its init and itself, and a wrapper would be one of them."""
    return ["exec", "--cleanenv", "--pwd", "/sandbox", f"instance://{name}",
            "python3", "-I", f"/sandbox/{script}"]


class ApptainerPool:
    """KWP_SANDBOX_PARALLEL instances of the image, started with the service
    and kept until it ends; one run at a time in each."""

    def __init__(self, image: str, parallel: int, acquire_timeout: float = 600):
        self.image = image
        self.acquire_timeout = acquire_timeout
        self.base = Path(tempfile.mkdtemp(prefix="kwp-sandbox-"))
        home = self.base / "home"
        home.mkdir()
        self.env = apptainer_env(str(home))
        self.idle: queue.Queue = queue.Queue()
        self.names: list = []
        try:
            for i in range(parallel):
                name = f"kwp-sandbox-{os.getpid()}-{i}"
                work = self.base / f"work{i}"
                work.mkdir()
                self.names.append(name)
                self.start(name, work)
                self.idle.put((name, work))
        except BaseException:           # a failed start, or the job's SIGTERM
            self.close()
            raise

    def start(self, name: str, work: Path) -> None:
        code, _, err = _apptainer(start_argv(self.image, str(work), name),
                                  self.env, READY_TIMEOUT, cwd=str(work))
        if code != 0:
            raise RuntimeError(f"apptainer could not start {name}: "
                               + err.strip()[-500:])

    def stop(self, name: str) -> None:
        _apptainer(["instance", "stop", name], self.env, 60)

    def acquire(self):
        try:
            return self.idle.get(timeout=self.acquire_timeout)
        except queue.Empty:
            raise RuntimeError(f"no sandbox instance free in "
                               f"{self.acquire_timeout:.0f} s") from None

    def release(self, name: str, work: Path, broken: bool) -> None:
        """Back into the pool; an instance a run or its clearing broke is
        started anew first, on an emptied work dir."""
        if broken:
            self.stop(name)
            shutil.rmtree(work, ignore_errors=True)
            work.mkdir(exist_ok=True)
            try:
                self.start(name, work)
            except RuntimeError as e:
                print(f"sandbox: {e}; {name} is out of the pool",
                      file=sys.stderr, flush=True)
                return
        self.idle.put((name, work))

    def get_stats(self) -> dict:
        return {"state_counts": {"idle": self.idle.qsize()}}

    def close(self) -> None:
        for name in self.names:
            self.stop(name)
        shutil.rmtree(self.base, ignore_errors=True)


class ApptainerSession:
    """One instance of the pool for one run and its clearing, the shape of
    llm-sandbox's PooledSandboxSession that `_run` uses."""

    def __init__(self, pool_manager: ApptainerPool):
        self.pool = pool_manager
        self.count = 0

    def __enter__(self):
        self.name, self.work = self.pool.acquire()
        return self

    def __exit__(self, kind, *_):
        self.pool.release(self.name, self.work, broken=kind is not None)
        return False

    def run(self, code: str, timeout: int):
        self.count += 1
        script = f"run_{os.getpid()}_{threading.get_ident()}_{self.count}.py"
        (self.work / script).write_text(code, encoding="utf-8")
        clearing = code == CLEAR
        argv = (clear_argv(self.name, script) if clearing
                else run_argv(self.name, script, timeout, data_limit_kb(MEM)))
        try:
            exit_code, out, err = _apptainer(argv, self.pool.env,
                                             timeout + APPTAINER_SLACK)
        finally:
            if clearing:
                (self.work / script).unlink(missing_ok=True)
        if exit_code is None:
            raise TimeoutError(f"apptainer did not answer in "
                               f"{timeout + APPTAINER_SLACK} s")
        return SimpleNamespace(exit_code=exit_code, stdout=out, stderr=err)


def _preamble(context: dict) -> str:
    """Inject each context entry as a JSON-decoded variable before the user code."""
    if not context:
        return ""
    lines = ["import json as _json"]
    for key, value in context.items():
        if isinstance(key, str) and key.isidentifier():
            lines.append(f"{key} = _json.loads({json.dumps(json.dumps(value))})")
    return "\n".join(lines) + "\n"


def applied_timeout(asked) -> int:
    """The seconds a run gets: what the client asked for (its rule
    `code_timeout_s`), else this service's default, and never more than its
    own maximum, which stays the operator's."""
    try:
        asked = float(asked)
    except (TypeError, ValueError):
        asked = 0
    return max(1, min(int(asked) if asked >= 1 else DEFAULT_TIMEOUT,
                      MAX_TIMEOUT))


def run_code(code: str, context: dict | None, timeout: int) -> dict:
    """The run, with the limit it was given (`timeout_s`) in the answer."""
    timeout = applied_timeout(timeout)
    return {**_run(code, context, timeout), "timeout_s": timeout}


def _run(code: str, context: dict | None, timeout: int) -> dict:
    full = _preamble(context or {}) + (code or "")
    session_of = (ApptainerSession if BACKEND == "apptainer"
                  else PooledSandboxSession)
    with _LOCK:
        try:
            with session_of(pool_manager=POOL) as session:
                try:
                    result = session.run(full, timeout=timeout)
                finally:
                    cleared = session.run(CLEAR, timeout=CLEAR_TIMEOUT)
                # A container that kept what a run left is not handed on
                # as if it were clean.
                if getattr(cleared, "exit_code", 1) != 0:
                    raise RuntimeError("the container was not cleared: "
                                       + (getattr(cleared, "stderr", "")
                                          or "")[-300:])
                return {
                    "ok": getattr(result, "exit_code", 1) == 0,
                    "stdout": (result.stdout or ""),
                    "stderr": (getattr(result, "stderr", "") or ""),
                    "exit_code": getattr(result, "exit_code", None),
                    "error": None,
                }
        except Exception as e:  # container/backend error → structured failure
            return {"ok": False, "stdout": "", "stderr": "",
                    "exit_code": None, "error": f"{type(e).__name__}: {e}"}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"ok": True})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/run":
            return self._send(404, {"error": "not found"})
        if not TOKEN or self.headers.get("Authorization", "") != f"Bearer {TOKEN}":
            return self._send(401, {"error": "unauthorized"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(n) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self._send(400, {"error": "bad json"})
        code = payload.get("code", "")
        if not isinstance(code, str) or not code.strip():
            return self._send(400, {"error": "missing code"})
        self._send(200, run_code(code, payload.get("context"),
                                 payload.get("timeout")))

    def log_message(self, *args):
        pass  # quiet


def open_pool():
    """The containers of this service, made when it starts."""
    if BACKEND == "apptainer":
        return ApptainerPool(IMAGE, PARALLEL,
                             POOL_CONFIG["acquisition_timeout"])
    return create_pool_manager(backend=SandboxBackend.PODMAN, lang="python",
                               image=IMAGE, keep_template=True,
                               runtime_configs=HARDENING,
                               config=PoolConfig(**POOL_CONFIG))


def wait_until_ready(pool, timeout: float, clock=time.monotonic,
                     sleep=time.sleep) -> None:
    """Back once every container of the pool stands idle. A run that came
    before would make a container of its own while podman is still starting,
    and failed so in a job."""
    deadline = clock() + timeout
    while pool.get_stats()["state_counts"]["idle"] < PARALLEL:
        if clock() > deadline:
            raise SystemExit(f"the sandbox did not make its {PARALLEL} "
                             f"container(s) in {timeout:.0f} s")
        sleep(1)


def main(argv=None) -> None:
    import argparse
    argparse.ArgumentParser(
        prog="docpipe sandbox",
        description="The service that runs code a model wrote, in a "
                    "container (podman: without a network; apptainer: "
                    "without the host's files). It takes no arguments: "
                    "where it listens and what a run may use are settings "
                    "(`docpipe config --stage sandbox`), and "
                    "KWP_SANDBOX_TOKEN has to be set.").parse_args(argv)
    if BACKEND not in ("podman", "apptainer"):
        raise SystemExit(f"KWP_SANDBOX_BACKEND is podman or apptainer, "
                         f"not {BACKEND!r}")
    if BACKEND == "podman" and create_pool_manager is None:
        raise SystemExit("the sandbox service needs llm-sandbox: "
                         "pip install 'docpipe[sandbox]'")
    if BACKEND == "apptainer" and shutil.which(APPTAINER) is None:
        raise SystemExit("KWP_SANDBOX_BACKEND=apptainer, and there is no "
                         "apptainer on the PATH")
    if not TOKEN:
        raise SystemExit("KWP_SANDBOX_TOKEN must be set")
    global POOL

    def stop(*_):
        raise SystemExit(0)

    # A job ends the service with SIGTERM; the containers go with it.
    signal.signal(signal.SIGTERM, stop)
    POOL = open_pool()
    wait_until_ready(POOL, READY_TIMEOUT)
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"kwp sandbox service listening on {HOST}:{PORT}, "
          f"{PARALLEL} container(s), {BACKEND}", flush=True)
    try:
        server.serve_forever()
    finally:
        POOL.close()


if __name__ == "__main__":
    main()
