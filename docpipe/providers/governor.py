"""
governor.py: One gate per endpoint, closed while the API says to wait.

A hosted API answers a request over its rate with 429 and, most of the time,
with the seconds to wait. Each request loop of a stage waited on its own, so
a hundred threads learned the same thing a hundred times and came back
together. The gate is shared by every request to one endpoint: the first
answer that says wait closes it for all of them, and each request passes it
before it is sent.

Without a number from the API the wait doubles from `rate_hold_start_s` up
to `rate_hold_most_s` with every round of refusals, and starts over with the
first request that is served. A round is what finds the gate open: the requests
that were already under way when it closed come back refused too, and they
say nothing new.

The gate decides when a request is sent. It retries nothing: the refused
request raises as it did, and the loop that sent it asks again.

Author: Felix Vossel
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional

from docpipe import rules, shared

log = logging.getLogger(__name__)


def limited_statuses() -> tuple:
    """The statuses that mean "not now" rather than "not like this" (rule
    `rate_limited_statuses`)."""
    out = []
    for said in rules.get("rate_limited_statuses"):
        try:
            out.append(int(said))
        except ValueError:
            raise ValueError(f"rate_limited_statuses: {said!r} is no "
                             f"status, a whole number such as 429") from None
    return tuple(out)


def _streak_most(start: float, most: float) -> int:
    """Doublings counted: more of them would not lengthen a wait that
    `rate_hold_most_s` bounds."""
    count, hold = 1, max(start, 0.001)
    while hold < most and count < 64:
        hold, count = hold * 2, count + 1
    return count


class Gate:
    def __init__(self, name: str = "", *, clock: Callable = time.monotonic,
                 sleep: Callable = time.sleep):
        self.name = name
        self._clock, self._sleep = clock, sleep
        self._lock = threading.Lock()
        self._until = 0.0
        self._streak = 0
        self._listeners: list = []
        self.holds = 0                 # times the API said to wait
        self.last_limited: Optional[float] = None

    def listen(self, callback: Callable) -> None:
        """Call *callback()* whenever the API says to wait."""
        self._listeners.append(callback)

    def wait(self) -> None:
        """Return once the gate is open (at once where the rule `rate_gate`
        is off: each request then waits on its own)."""
        if not rules.get("rate_gate"):
            return
        while True:
            with self._lock:
                left = self._until - self._clock()
            if left <= 0:
                return
            self._sleep(left)

    def closed(self) -> bool:
        with self._lock:
            return self._until > self._clock()

    def limited(self, retry_after: Optional[float] = None) -> float:
        """The API said to wait; returns the seconds the gate stays closed."""
        start = rules.get("rate_hold_start_s")
        most = rules.get("rate_hold_most_s")
        with self._lock:
            now = self._clock()
            opened = self._until <= now
            if retry_after is not None:
                hold = min(max(0.0, retry_after),
                           most * rules.get("rate_hold_server_factor"))
            elif opened:
                hold = min(start * 2 ** self._streak, most)
            else:
                hold = 0.0          # one more of a round that already waits
            if opened:
                self._streak = min(self._streak + 1,
                                   _streak_most(start, most))
            self._until = max(self._until, now + hold)
            self.holds += 1
            self.last_limited = now
            left = self._until - now
            listeners = list(self._listeners)
        if opened:
            log.warning("%s: the API asked to wait, holding every request "
                        "for %.0f s", self.name or "provider", left)
        for callback in listeners:
            callback()
        return left

    def served(self) -> None:
        with self._lock:
            self._streak = 0


def status_of(exc: BaseException) -> Optional[int]:
    """The HTTP status behind a failed request, if it carries one."""
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    return status if isinstance(status, int) else None


def retry_after(exc: BaseException) -> Optional[float]:
    """The seconds a failed request was told to wait, if it was told."""
    said = getattr(exc, "retry_after", None)
    if isinstance(said, (int, float)):
        return float(said)
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if headers is None:
        return None
    try:
        text = headers.get("retry-after")
    except Exception:
        return None
    if text is None:
        return None
    try:
        return max(0.0, float(str(text).strip()))
    except ValueError:
        return None


class Governed:
    """A client whose requests pass *gate* and tell it what they were told."""

    def __init__(self, client, gate: Gate):
        self._client = client
        self.gate = gate

    def __getattr__(self, name):
        return getattr(self._client, name)

    @property
    def chat(self):
        from types import SimpleNamespace
        return SimpleNamespace(completions=SimpleNamespace(
            create=lambda **kwargs: self._ask(
                self._client.chat.completions.create, kwargs)))

    @property
    def embeddings(self):
        from types import SimpleNamespace
        return SimpleNamespace(create=lambda **kwargs: self._ask(
            self._client.embeddings.create, kwargs))

    def _ask(self, send: Callable, kwargs: dict):
        self.gate.wait()
        try:
            answer = send(**kwargs)
        except Exception as exc:
            if status_of(exc) in limited_statuses():
                self.gate.limited(retry_after(exc))
            raise
        self.gate.served()
        return answer


# One gate per endpoint, made once for every thread (`shared`).
_GATES = shared.PerKey("the gates of the endpoints")


def gate_for(provider: str, base_url: Optional[str]) -> Gate:
    """The one gate of an endpoint, shared by every client made for it."""
    key = (provider, base_url or "")
    return _GATES.get(key, lambda: Gate(provider if not base_url
                                        else f"{provider} {base_url}"))

