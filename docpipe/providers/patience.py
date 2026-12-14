"""When a failed request is asked again, and how long it waits: one rule for
every request a stage sends to a model server (owner decisions 2026-11-09 and
2026-11-12; 2026-12-14, "Überall gleich", for the stages beside the harvest).

A failure that is the server's (`server_side`: no reply, a broken
connection, a timeout, a 429, a 5xx) says nothing about the request: the
server recovers and answers the same request then. It is asked again without
a limit (`until_served`), on the long wait (`retry_wait`). A request the
server refuses (`refused`, any other 4xx) and a fault of our own code are
the caller's: each step keeps its own handling of them. An index rebuild
lost 3 of 1,076,321 embeddings to a connection reset each, asked
once, and ended failed after 14 hours.
"""
from __future__ import annotations

import logging
import time
from typing import Callable, Optional

from docpipe import providers
from docpipe import rules
from docpipe.providers.governor import status_of

log = logging.getLogger(__name__)


def retry_wait(attempt: int, transport: bool = False) -> float:
    """Seconds to wait before attempt *attempt* + 1.

    *transport* is the request that never reached the server: no HTTP status,
    no refusal, nothing to read. Doubling from 15 seconds gives a restarting
    vLLM 225 seconds over five attempts, which is what a model server needs
    to come back; the model's own mistakes keep the short curve, because
    waiting longer for those buys nothing.
    """
    if providers.replaying():
        return 0.0          # nothing comes back that is waited for
    growth = rules.get("retry_wait_growth")
    doubling = growth == "doubling" or (growth == "by_cause" and transport)
    steps = 2 ** max(0, attempt - 1) if doubling else attempt
    if transport:
        return min(rules.get("transport_wait_s") * steps,
                   rules.get("transport_wait_most_s"))
    return min(rules.get("retry_wait_s") * steps,
               rules.get("retry_wait_most_s"))


def failure_statuses() -> tuple:
    """((first, last) of each status range, whether a timeout counts) of the
    rule `server_failure_statuses`: the answers that mean the server did not
    do the work. Refused where an entry is none of 429, 500-599, timeout."""
    ranges, timeout = [], False
    for said in rules.get("server_failure_statuses"):
        if said == "timeout":
            timeout = True
            continue
        low, _, high = said.partition("-")
        try:
            ranges.append((int(low), int(high or low)))
        except ValueError:
            raise ValueError(
                f"server_failure_statuses: {said!r} is no status (429), "
                f"no range (500-599) and not timeout") from None
    return tuple(ranges), timeout


def unserved(exc: BaseException) -> bool:
    """A 429, a 5xx or a timeout: the server was asked and did not do the work
    (the statuses of the rule `server_failure_statuses`).

    None says anything about the request. A rate limit lifts and a server
    recovers, and the same request is answered then. A request that timed out
    was never answered either: a server whose engine stopped taking requests
    kept its connections open until every one of them timed out, and their
    documents were stamped with the coordinates never read. Every other 4xx
    refuses the request itself (`refused`). The status is read as the
    providers read it (`governor.status_of`): the client's own or that of
    its response, the reranker's.
    """
    status = status_of(exc)
    ranges, timeout = failure_statuses()
    if status is not None:
        return any(low <= status <= high for low, high in ranges)
    return timeout and providers.timed_out(exc)


def server_side(exc: BaseException) -> bool:
    """Whether a failure is the server's: no reply came at all (no
    connection, one that broke off, a timeout: `providers.no_reply`), or the
    server said it did not do the work (`unserved`).

    These wait on the long curve and count towards the dead-server streak. A
    429 retried after two seconds is the same 429. Any other failure without
    a status is a fault of our own code (owner decision 2026-11-12: only the
    server's error codes are asked again without a limit): asked again, the
    same request runs through the same code.
    """
    return unserved(exc) or (status_of(exc) is None
                             and providers.no_reply(exc))


def refused(exc: BaseException) -> bool:
    """A 4xx that is not the server's failure (429): the server refused the
    request itself, such as one too long for the model or one our code built
    wrong ("System message must be at the beginning."). It is asked again
    `refusal_retry_most` times at most, and a request refused to the end
    leaves its document unfinished (owner decision 2026-11-09): a later run
    reads it again, and nothing is lost without a word."""
    status = status_of(exc)
    return (status is not None and 400 <= status < 500
            and not unserved(exc))


def until_served(call: Callable, what: str, *,
                 halted: Optional[Callable[[], bool]] = None,
                 wait: Optional[Callable[[float], None]] = None,
                 again: Callable[[BaseException], bool] = None):
    """*call*() asked again after every failure that is the server's
    (`server_side`) until it answers: without a limit, or as often as the
    rule `server_retry_most` says where it is above 0, or until *halted*()
    says the process stops. Each failure is logged as *what* and waited for
    on the long curve (`retry_wait`). Any other failure is raised at once,
    to the caller's own handling of a refusal or of a fault in our code.
    *again* narrows which failures of the server are asked again here: a
    step whose next attempt differs after one of them (a transcription asks
    with a repetition penalty after a timeout) keeps that one for itself."""
    if again is None:
        again = server_side
    failures = 0
    while True:
        try:
            return call()
        except Exception as exc:
            if not again(exc) or (halted is not None and halted()):
                raise
            failures += 1
            most = rules.get("server_retry_most")
            if most and failures > most:
                log.error("%s: the server failed %d time(s), given up: %s",
                          what, failures, exc)
                raise
            pause = retry_wait(failures, True)
            log.warning("%s: the server failed (%d), asked again in %.0f s: "
                        "%s", what, failures, pause, exc)
            (wait or time.sleep)(pause)
