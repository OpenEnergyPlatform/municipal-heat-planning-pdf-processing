"""
code_exec.py: Client for the sandboxed code execution service.

The module posts LLM-written Python to `sandbox_service.py` at the
address `CODE_EXEC_URL` names. It never raises: a sandbox outage
degrades to no calculation rather than breaking a query. The feature
stays off unless `CODE_EXEC_URL` is set, which `is_enabled()` reports.
"""
from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Optional

from docpipe import rules

from . import config

log = logging.getLogger(__name__)


def is_enabled() -> bool:
    """True iff a sandbox endpoint is configured."""
    return bool(config.CODE_EXEC_URL)


def disabled() -> dict:
    """What `run_code` answers where no sandbox is set up."""
    return {"ok": False, "stdout": "", "stderr": "", "exit_code": None,
            "error": "code-exec disabled", "sandbox": True}


def run_code(code: str, context: Optional[dict] = None,
             timeout: Optional[float] = None) -> dict:
    """
    Execute `code` in the sandbox with `context` injected as variables.

    The time limit is *timeout*, else the rule `code_timeout_s`: it is sent
    with the code, and the client waits that long and the rule
    `code_answer_wait_s` more for the answer (the sandbox answers after the
    code ran and it was cleared); a run that failed is sent again as often
    as the rule `code_resend` says, each time for the same time.

    Returns {"ok": bool, "stdout": str, "stderr": str, "exit_code": int|None,
    "error": str|None}. Never raises: a disabled sandbox or any transport/HTTP
    problem comes back as ok=False with an `error` and `sandbox` True, a
    failure of the sandbox and not of the code. Only such a failure is sent
    again: code that failed fails the same way the next time.
    """
    if not config.CODE_EXEC_URL:
        return disabled()
    waits = float(timeout or rules.get("code_timeout_s"))
    out = _send(code, context, waits)
    for _ in range(int(rules.get("code_resend"))):
        if not out.get("sandbox"):
            break
        out = _send(code, context, waits)
    return out


def _note_lowered(asked: float, applied) -> None:
    """One line where the service ran with a smaller limit than the rule
    `code_timeout_s` asked for (its own maximum)."""
    if isinstance(applied, (int, float)) and not isinstance(applied, bool) \
            and applied < int(asked):
        log.warning("code-exec: the service ran this calculation for at most "
                    "%s s, not the %s s of the rule code_timeout_s (its own "
                    "maximum)", applied, asked)


def _send(code: str, context: Optional[dict], timeout: float) -> dict:
    """One attempt: the code posted to the sandbox, its answer or why it
    gave none."""
    # The limit goes with the code: the service runs for as long as this
    # says, up to its own maximum, so the limit the page shows holds where
    # the code runs.
    body = json.dumps({"code": code, "context": context or {},
                       "timeout": timeout}).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if config.CODE_EXEC_TOKEN:
        headers["Authorization"] = f"Bearer {config.CODE_EXEC_TOKEN}"
    req = urllib.request.Request(config.CODE_EXEC_URL, data=body, method="POST",
                                 headers=headers)
    try:
        waits = timeout + float(rules.get("code_answer_wait_s"))
        with urllib.request.urlopen(req, timeout=waits) as resp:
            out = json.loads(resp.read() or b"{}")
        if not isinstance(out, dict):
            return {"ok": False, "stdout": "", "stderr": "", "exit_code": None,
                    "error": "malformed response", "sandbox": True}
        out.setdefault("ok", False)
        out.setdefault("stdout", "")
        out.setdefault("stderr", "")
        _note_lowered(timeout, out.get("timeout_s"))
        return out
    except urllib.error.HTTPError as e:
        log.warning("code-exec HTTP %s", e.code)
        return {"ok": False, "stdout": "", "stderr": "", "exit_code": None,
                "error": f"HTTP {e.code}", "sandbox": True}
    except Exception as e:  # timeout / connection / json
        log.warning("code-exec call failed: %s", e)
        return {"ok": False, "stdout": "", "stderr": "", "exit_code": None,
                "error": f"{type(e).__name__}: {e}", "sandbox": True}
