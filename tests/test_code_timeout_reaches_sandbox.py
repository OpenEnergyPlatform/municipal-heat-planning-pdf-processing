"""The time limit of a calculation holds where the code runs (owner request
2026-11-27, review of the editor, point 1: "Bau alles wie vorgeschlagen").

The promise, in one sentence: the limit the page shows for a calculation
(rule `code_timeout_s`) is sent with the code and the sandbox service runs
it for that long, up to its own maximum, which stays its operator's. Each
part is a test of its own, with a case that breaks it by construction:

1. The client sends the limit with every calculation: the rule's, else the
   caller's.
2. The service gives a run the smaller of the limit asked for and its own
   maximum, its own default where none is asked, AND hands that limit to
   the container.
3. The service answers with the limit it applied, AND the client logs one
   line where that is less than it asked for, AND none where it is not.
"""
import json
import logging
from types import SimpleNamespace

from docpipe import rules
from docpipe.app import sandbox_service
from docpipe.inference import code_exec


def post(monkeypatch, answers: list) -> list:
    """The client's requests to a service that answers with *answers*, in
    turn; each body it sent is kept."""
    bodies: list = []

    def urlopen(request, timeout=None):
        bodies.append(json.loads(request.data))

        class Reply:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return json.dumps(answers.pop(0)).encode()
        return Reply()
    monkeypatch.setattr(code_exec.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(code_exec.config, "CODE_EXEC_URL", "http://sb/run")
    return bodies


def test_the_limit_of_the_rule_goes_with_the_code(monkeypatch):
    bodies = post(monkeypatch, [{"ok": True}] * 3)
    code_exec.run_code("1")
    assert bodies[-1]["timeout"] == rules.get("code_timeout_s") == 45
    with rules.overlaid(code_timeout_s=9):
        code_exec.run_code("1")
    assert bodies[-1]["timeout"] == 9
    code_exec.run_code("1", timeout=3)
    assert bodies[-1]["timeout"] == 3                  # the caller's wins
    # the failure by construction: a body without the limit is what the
    # service answered to before, with its own default of 20 seconds
    assert sandbox_service.applied_timeout(
        {"code": "1"}.get("timeout")) == sandbox_service.DEFAULT_TIMEOUT != 45


def test_the_service_gives_the_smaller_of_the_limit_asked_and_its_maximum():
    low, high = 10, 45
    assert sandbox_service.MAX_TIMEOUT < high
    assert sandbox_service.applied_timeout(low) == low
    assert sandbox_service.applied_timeout(high) == sandbox_service.MAX_TIMEOUT
    # none asked, or one that is no number: the service's own default
    for none in (None, 0, "", "soon", -4):
        assert sandbox_service.applied_timeout(none) \
            == sandbox_service.DEFAULT_TIMEOUT, none
    # the failure by construction: a service that took the asked limit
    # whatever its maximum would give 45, and one that took its default
    # whatever was asked would give the same for 10 as for 45
    assert sandbox_service.applied_timeout(high) != high
    assert sandbox_service.applied_timeout(low) != \
        sandbox_service.applied_timeout(high)


def test_the_container_gets_the_limit_the_service_applied(monkeypatch):
    limits: list = []

    class Session:
        def __init__(self, pool_manager):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def run(self, code, timeout):
            limits.append(timeout)
            return SimpleNamespace(exit_code=0, stdout="1\n", stderr="")
    monkeypatch.setattr(sandbox_service, "POOL", "the pool")
    monkeypatch.setattr(sandbox_service, "PooledSandboxSession", Session)
    got = sandbox_service.run_code("print(1)", None, 12)
    got_more = sandbox_service.run_code("print(1)", None, 500)
    # the run of the code gets the limit; its clearing keeps its own
    assert limits[0] == 12 and limits[2] == sandbox_service.MAX_TIMEOUT
    assert limits[1] == limits[3] == sandbox_service.CLEAR_TIMEOUT
    assert got["timeout_s"] == 12
    assert got_more["timeout_s"] == sandbox_service.MAX_TIMEOUT
    # a run that failed says what limit it had, too
    monkeypatch.setattr(sandbox_service, "PooledSandboxSession", None)
    failed = sandbox_service.run_code("print(1)", None, 7)
    assert failed["ok"] is False and failed["timeout_s"] == 7


def test_the_client_logs_one_line_where_the_service_lowered_the_limit(
        monkeypatch, caplog):
    post(monkeypatch, [{"ok": True, "timeout_s": 30},
                       {"ok": True, "timeout_s": 45},
                       {"ok": True}])
    with caplog.at_level(logging.WARNING, logger=code_exec.log.name):
        code_exec.run_code("1")                     # asked 45, got 30
    lowered = [r for r in caplog.records if "code_timeout_s" in r.getMessage()]
    assert len(lowered) == 1 and "30" in lowered[0].getMessage()
    # the failures by construction: the limit given as asked, and an answer
    # that says nothing of a limit, are said nothing of
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=code_exec.log.name):
        code_exec.run_code("1")
        code_exec.run_code("1")
    assert not [r for r in caplog.records
                if "code_timeout_s" in r.getMessage()]


def test_the_rule_says_that_the_service_has_a_maximum():
    help_ = rules.BY_NAME["code_timeout_s"].help
    assert "maximum" in help_ and "30" in help_
    # the failure by construction: the rule's help before this change did
    # not say so
    assert "maximum" not in "The seconds the run waits for one calculation "        "of the sandbox. A larger number lets longer calculations finish."

