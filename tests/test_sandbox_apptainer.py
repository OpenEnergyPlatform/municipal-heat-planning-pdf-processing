"""The calculation sandbox on a machine with Apptainer and no podman (owner
decision 2026-12-05: "(b) Ja", a container without home and keys, with the
network; owner decision 2026-11-03: containers kept, cleared after each run).

The promise, in one sentence: with KWP_SANDBOX_BACKEND=apptainer the service
keeps KWP_SANDBOX_PARALLEL instances of the SIF for as long as it runs, AND a
run sees none of the host's bind paths, its home or the service's
environment, AND it gets its time limit and the data limit, AND nothing it
started is left when it ends, wherever it hid, AND a run ended by a signal is
reported as 128 plus its number, a run stopped at its time limit saying so,
AND what it left is cleared in its instance before that instance serves
again, an instance whose clearing failed started anew, AND the service's end
stops every instance and leaves nothing (owner decision 2026-12-08, on a
rehearsal: "Beides beheben"). Each part is a test of its own,
with a case that breaks it by construction.
"""
import os
import subprocess
import sys
import time
import tempfile
import threading
from pathlib import Path

import pytest

from docpipe.app import sandbox_service as sb


class Apptainer:
    """apptainer as the service calls it: every call kept with the content
    of the script it runs, each answered by *answer* (argv -> exit code)."""

    def __init__(self):
        self.calls: list = []
        self.answer = lambda argv: 0
        self.work: dict = {}                 # instance name -> its work dir

    def __call__(self, argv, env, timeout, cwd=None):
        call = {"argv": list(argv), "env": dict(env), "timeout": timeout}
        if argv[:2] == ["instance", "start"]:
            bound = argv[argv.index("--bind") + 1]
            self.work[argv[-1]] = Path(bound.rsplit(":/sandbox", 1)[0])
        elif argv[0] == "exec":
            name = next(a for a in argv if a.startswith("instance://"))
            call["instance"] = name[len("instance://"):]
            script = self.work[call["instance"]] / Path(argv[-1]).name
            call["script"] = script.read_text(encoding="utf-8")
        self.calls.append(call)
        return self.answer(argv), "", ""

    def of(self, kind: str) -> list:
        """The calls of one kind: start, stop, run or clear."""
        def kind_of(call):
            argv = call["argv"]
            if argv[0] == "instance":
                return argv[1]
            return "run" if is_run(argv) else "clear"
        return [c for c in self.calls if kind_of(c) == kind]


def is_run(argv) -> bool:
    """A run of code, in its wrapper; the clearing has none."""
    return sb.SUPERVISE in argv


@pytest.fixture
def apptainer(monkeypatch, tmp_path):
    fake = Apptainer()
    monkeypatch.setattr(sb, "_apptainer", fake)
    monkeypatch.setattr(sb, "BACKEND", "apptainer")
    monkeypatch.setattr(sb, "IMAGE", "/node/docpipe.sif")
    monkeypatch.setattr(sb, "PARALLEL", 2)
    monkeypatch.setattr(sb, "_LOCK", threading.BoundedSemaphore(2))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return fake


def opened(monkeypatch):
    pool = sb.open_pool()
    monkeypatch.setattr(sb, "POOL", pool)
    return pool


def test_the_instances_stand_while_the_service_runs(apptainer, monkeypatch):
    pool = opened(monkeypatch)
    sb.wait_until_ready(pool, 0)            # all stand before the first run
    for _ in range(5):
        assert sb.run_code("print(1)", None, 10)["ok"] is True
    assert len(apptainer.of("start")) == sb.PARALLEL == 2
    assert len(apptainer.of("run")) == 5 and not apptainer.of("stop")
    served = {c["instance"] for c in apptainer.of("run")}
    assert served <= set(pool.names)
    # the failure by construction: a pool that made a container per run
    # would have started one for each of the five
    assert len(apptainer.of("start")) != 2 + 5


def test_a_run_sees_nothing_of_the_host_but_its_work_dir(apptainer,
                                                          monkeypatch):
    # the job's environment, as a cluster job hands it to the service
    monkeypatch.setenv("APPTAINERENV_OEP_API_TOKEN", "the-key")
    monkeypatch.setenv("SINGULARITYENV_LLM_API_KEY", "the-other-key")
    monkeypatch.setenv("APPTAINER_BIND", "/workspace")
    monkeypatch.setenv("http_proxy", "http://proxy:80")
    pool = opened(monkeypatch)
    sb.run_code("print(1)", None, 10)
    for call in apptainer.calls:
        assert set(call["env"]) == {"PATH", "HOME", "LANG"}
        assert pool.base in Path(call["env"]["HOME"]).parents
        assert not {"the-key", "the-other-key", "http://proxy:80",
                    "/workspace"} & set(call["env"].values())
    for start in apptainer.of("start"):
        argv = start["argv"]
        assert {"--containall", "--no-home"} <= set(argv)
        assert argv[argv.index("--no-mount") + 1] == "bind-paths"
        binds = [argv[i + 1] for i, a in enumerate(argv) if a == "--bind"]
        work = apptainer.work[argv[-1]]
        assert binds == [f"{work}:/sandbox"] and pool.base in work.parents
    assert all("--cleanenv" in c["argv"] for c in apptainer.of("run"))
    # the failure by construction: the service's own environment holds the
    # keys and the bind list, so a call that passed it on would carry them
    assert os.environ["APPTAINERENV_OEP_API_TOKEN"] == "the-key"
    assert "APPTAINER_BIND" in os.environ


def test_a_run_gets_its_time_limit_and_the_data_limit(apptainer, monkeypatch):
    monkeypatch.setattr(sb, "MEM", "2g")
    opened(monkeypatch)
    sb.run_code("print(1)", None, 12)
    sb.run_code("print(1)", None, 500)
    first, second = apptainer.of("run")
    limits = first["argv"][first["argv"].index(sb.SUPERVISE) + 1:]
    assert limits[:2] == [str(2 * 1024 * 1024), "12"]
    assert first["script"] == "print(1)"
    assert first["timeout"] == 12 + sb.APPTAINER_SLACK
    assert second["argv"][second["argv"].index(sb.SUPERVISE) + 2] \
        == str(sb.MAX_TIMEOUT)
    assert [sb.data_limit_kb(s) for s in ("512m", "1G", "524288k",
                                          "536870912")] \
        == [524288, 1024 ** 2, 524288, 524288]
    # the failure by construction: a run ended by SIGKILL is reported as
    # such, and only the wrapper, which stopped it, says it was its limit
    apptainer.answer = lambda argv: 137 if is_run(argv) else 0
    killed = sb.run_code("import os; os.kill(os.getpid(), 9)", None, 12)
    assert killed["ok"] is False and killed["exit_code"] == 137
    assert "time limit" not in killed["stderr"]


# -- the wrapper of a run, from the very text an instance is handed ---------------

def supervisor() -> dict:
    found = {"__name__": "supervise"}
    exec(sb.SUPERVISE, found)
    return found


class Run:
    """A run as the wrapper starts it: it ends with *code*, or outlasts its
    limit (None) until it is killed."""

    def __init__(self, code):
        self.code, self.killed = code, False

    def wait(self, timeout=None):
        if self.killed:
            return -9
        if self.code is None:
            raise subprocess.TimeoutExpired("run", timeout)
        return self.code

    def kill(self):
        self.killed = True


def wrapped(code, capsys):
    """(exit status, stderr, what was done) of the wrapper around a run."""
    done = []
    run = Run(code)

    def popen(argv, preexec_fn):
        done.append(("start", argv[1:]))
        return run

    status = supervisor()["main"](
        ["524288", "12", "/sandbox/run_1.py"], popen=popen,
        subreaper=lambda: done.append("subreaper"),
        reap=lambda me: done.append(("reap", run.killed)))
    return status, capsys.readouterr().err, done


def test_the_wrapper_reports_a_run_as_a_shell_does(capsys):
    status, err, done = wrapped(0, capsys)
    assert status == 0 and err == ""
    assert done == ["subreaper", ("start", ["-I", "/sandbox/run_1.py"]),
                    ("reap", False)]
    assert wrapped(3, capsys)[0] == 3
    status, err, done = wrapped(None, capsys)
    assert status == 137 and done[-1] == ("reap", True)
    assert err.strip() == "the run was stopped at its time limit of 12 s"
    exit_status = supervisor()["exit_status"]
    assert [exit_status(c) for c in (-9, -15)] == [137, 143]
    # the failure by construction: a run that ended by SIGKILL itself was
    # not stopped at its limit, and says nothing of one
    status, err, _ = wrapped(-9, capsys)
    assert status == 137 and err == ""


def test_the_wrapper_leaves_nothing_the_run_started():
    wrapper = supervisor()
    alive = {2: 1, 3: 2}            # pid -> parent; 1 is the wrapper
    ended: list = []

    def children(me):
        return [pid for pid, parent in alive.items() if parent == me]

    def kill(pid, sig):
        assert sig == wrapper["SIGKILL"]
        for child in children(pid):
            alive[child] = 1        # back to the subreaper
        ended.append((pid, alive.pop(pid)))

    def wait(pid, options):
        for item in ended:
            if item[1] == 1:
                ended.remove(item)
                return item[0], 9
        if children(1):
            raise AssertionError("waits for a process nobody killed")
        raise ChildProcessError

    # the failure by construction: the run's grandchild is no child of the
    # wrapper until its parent ends, so one pass over the children leaves it
    assert children(1) == [2]
    wrapper["clear"](1, kill=kill, wait=wait, children=children)
    assert alive == {} and ended == []
    text = "7 (a) b (c) S 99 7 7"           # a command name with brackets
    assert wrapper["parent_in_stat"](text) == 99 and text.split()[3] != "99"


def test_what_a_run_left_is_cleared_before_its_instance_serves_again(
        apptainer, monkeypatch):
    opened(monkeypatch)
    sb.run_code("print(1)", None, 10)
    run, clear = apptainer.calls[-2:]
    assert run in apptainer.of("run") and clear in apptainer.of("clear")
    assert clear["instance"] == run["instance"]
    assert clear["script"] == sb.CLEAR and not is_run(clear["argv"])
    # the failure by construction: a clearing that fails
    apptainer.answer = lambda argv: 1 if argv[0] == "exec" \
        and not is_run(argv) else 0
    broken = sb.run_code("print(1)", None, 10)
    assert broken["ok"] is False and "not cleared" in broken["error"]
    assert apptainer.of("run")[-1]["instance"] \
        == apptainer.of("clear")[-1]["instance"]
    name = apptainer.of("clear")[-1]["instance"]
    stop, start = apptainer.calls[-2:]
    assert stop["argv"] == ["instance", "stop", name]
    assert start["argv"][:2] == ["instance", "start"] \
        and start["argv"][-1] == name
    # started anew, the instance serves again
    apptainer.answer = lambda argv: 0
    for _ in range(4):
        assert sb.run_code("print(1)", None, 10)["ok"] is True
    assert name in {c["instance"] for c in apptainer.of("run")[-4:]}


def test_the_end_of_the_service_stops_every_instance(apptainer, monkeypatch):
    pool = opened(monkeypatch)
    pool.close()
    assert sorted(c["argv"][2] for c in apptainer.of("stop")) \
        == sorted(pool.names)
    assert not pool.base.exists()
    # the failure by construction: the second of two starts fails, and the
    # first stands; nothing of it may be left
    apptainer.calls.clear()
    apptainer.answer = lambda argv: 255 if argv[-1].endswith("-1") else 0
    with pytest.raises(RuntimeError, match="could not start"):
        sb.open_pool()
    started = apptainer.of("start")[0]["argv"][-1]
    assert ["instance", "stop", started] in [c["argv"] for c in apptainer.calls]
    assert not list(Path(tempfile.tempdir).glob("kwp-sandbox-*"))


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="process groups")
def test_a_call_that_hangs_is_killed_with_its_children(monkeypatch):
    monkeypatch.setattr(sb, "APPTAINER", sys.executable)
    env = dict(os.environ)
    assert sb._apptainer(["-c", "print(6 * 7)"], env, 30) == (0, "42\n", "")
    hang = ("import subprocess, sys, time; "
            "subprocess.Popen([sys.executable, '-c', 'import time; "
            "time.sleep(60)']); time.sleep(60)")
    code, _, _ = sb._apptainer(["-c", hang], env, 1)
    assert code is None
    # the failure by construction: a child that left the call's process
    # group and holds its output; the call ends all the same
    monkeypatch.setattr(sb, "PIPE_WAIT", 1)
    hidden = ("import subprocess, sys, time; "
              "subprocess.Popen([sys.executable, '-c', 'import time; "
              "time.sleep(30)'], start_new_session=True); time.sleep(60)")
    began = time.monotonic()
    code, _, _ = sb._apptainer(["-c", hidden], env, 1)
    assert code is None and time.monotonic() - began < 15
    killed = "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"
    assert sb._apptainer(["-c", killed], env, 30)[0] == 137


@pytest.mark.skipif(not os.path.isdir("/proc"), reason="needs /proc")
def test_the_wrapper_kills_what_a_real_run_left(tmp_path):
    left = tmp_path / "left.py"
    left.write_text("import subprocess, sys\n"
                    "p = subprocess.Popen([sys.executable, '-c', "
                    "'import time; time.sleep(120)'], start_new_session=True)\n"
                    "print(p.pid)\n", encoding="utf-8")
    began = time.monotonic()
    done = subprocess.run([sys.executable, "-I", "-c", sb.SUPERVISE,
                           "1048576", "20", str(left)],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and time.monotonic() - began < 15
    assert not os.path.exists(f"/proc/{int(done.stdout.split()[0])}")
    slow = tmp_path / "slow.py"
    slow.write_text("import time; time.sleep(60)\n", encoding="utf-8")
    done = subprocess.run([sys.executable, "-I", "-c", sb.SUPERVISE,
                           "1048576", "1", str(slow)],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 137 and "time limit of 1 s" in done.stderr
