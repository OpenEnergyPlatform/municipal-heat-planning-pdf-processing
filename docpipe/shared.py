"""What threads share: a thing built once, values built once per key, and
state several threads change.

Every stage works on documents in threads: refinement and the visuals stage
on several documents at a time, chunking builds the inputs of several
documents at once, embedding sends several requests at once, the harvest
reads documents and asks questions in pools. A thing built the first time it
is asked for (a client, the library of steps with the presets of the
profiles, a flow read from its files, the rules of a profile) is asked for by
several of these threads at once. Built without care, a second thread sees
it before it is whole. That happened twice: on 2026-11-25 a thread of Stage 4
found the module httpx half imported, and on 2026-12-01 the embedding of the
scenarios pre-run found the library of steps marked as loaded before the
presets of the scenario profile were in it ("there is no preset 'works'"),
and the job ended after five stages had run. Every such thing is built here,
by one rule:

1. A thing built once is built by one thread. Every other thread that asks
   for it meanwhile waits, and sees it only when it is whole.
2. A build that fails leaves nothing behind: the next thread to ask builds it
   again and meets the failure itself, rather than a half-made thing.
3. A build that asks for itself fails at once, rather than seeing itself half
   made or waiting for itself.
4. State several threads change is changed under one lock, and a reader gets
   a copy taken under that lock, never the state while another thread
   changes it.
5. A library a thread uses is imported with the module that uses it, at the
   top of that module, not inside the function a thread runs: a thread that
   imports a library first can meet it half imported by another thread
   (httpx on 2026-11-25).

`Once` holds one thing, `PerKey` one thing per key (with a bound on how many
it keeps, the oldest dropped first), `Locks` one lock per key (a file, a
document) and `Shared` state that threads change. A module keeps its thing
in one of them at module level, created at import, so that no `global`
statement and no flag decides whether it is built.
"""
from __future__ import annotations

import copy
import logging
import threading
from contextlib import contextmanager
from typing import Any, Callable, Dict, Generic, Hashable, Iterator, \
    Optional, TypeVar

log = logging.getLogger(__name__)

T = TypeVar("T")

_NOT_BUILT = object()

# How long a thread waits for the build of another before the log says so,
# and again each time as long: a build that does not end shows itself in the
# log, with what is built and the thread building it.
WAIT_SAID = 300.0


def _said_waiting(what: str, waited: float, builder) -> None:
    log.warning("%s: waited %.0f s for its build in thread %s", what, waited,
                getattr(builder, "name", "(gone)"))


class BuiltFromItself(RuntimeError):
    """A build asked, in its own thread, for the thing it builds."""


class Once(Generic[T]):
    """One thing, built the first time a thread asks for it (`get`), by
    that thread alone; every other thread asking meanwhile waits for it to
    be whole. A build that raises leaves nothing behind."""

    def __init__(self, build: Callable[[], T], name: str):
        self._build = build
        self.name = name
        self._value: Any = _NOT_BUILT
        self._lock = threading.Lock()
        self._builder: Optional[threading.Thread] = None

    def get(self) -> T:
        """The thing, built now if no thread has built it yet."""
        value = self._value
        if value is not _NOT_BUILT:
            return value
        if self._builder is threading.current_thread():
            raise BuiltFromItself(f"{self.name} is asked for while it is "
                                  f"built, by its own build")
        waited = 0.0
        while not self._lock.acquire(timeout=WAIT_SAID):
            waited += WAIT_SAID
            _said_waiting(self.name, waited, self._builder)
        try:
            if self._value is _NOT_BUILT:
                self._builder = threading.current_thread()
                try:
                    value = self._build()
                finally:
                    self._builder = None
                self._value = value
            return self._value
        finally:
            self._lock.release()

    def built(self) -> bool:
        """Is the thing built (and whole)?"""
        return self._value is not _NOT_BUILT

    def peek(self, default: Any = None) -> Any:
        """The thing where it is built, else *default*; never builds."""
        value = self._value
        return default if value is _NOT_BUILT else value

    def reset(self) -> None:
        """Forget the thing, so that the next `get` builds it anew (for
        tests, and where what it is built from has changed). Waits for a
        build another thread is running."""
        if self._builder is threading.current_thread():
            raise BuiltFromItself(f"{self.name} is forgotten by its own "
                                  f"build")
        with self._lock:
            self._value = _NOT_BUILT


class _Slot:
    """A key some thread is building: who, and when it is done."""

    __slots__ = ("thread", "done")

    def __init__(self):
        self.thread = threading.current_thread()
        self.done = threading.Event()


def _wait(slot: _Slot, what: str) -> None:
    """Wait for the build of *slot*, said in the log while it lasts."""
    waited = 0.0
    while not slot.done.wait(WAIT_SAID):
        waited += WAIT_SAID
        _said_waiting(what, waited, slot.thread)


class PerKey(Generic[T]):
    """Things built once per key: the first thread asking for a key builds
    it, every other thread asking for the same key meanwhile waits for it,
    and threads asking for other keys build theirs at the same time. At most
    *kept* things are kept, the oldest dropped first (None: all; 0: none, so
    every thread builds its own); oldest by when it was built, or with
    *by_use* by when it was last asked for. A build that raises leaves
    nothing behind for its key."""

    def __init__(self, name: str, kept: Optional[int] = None,
                 by_use: bool = False):
        self.name = name
        self.kept = kept
        self.by_use = by_use
        self._values: Dict[Hashable, Any] = {}
        self._building: Dict[Hashable, _Slot] = {}
        self._lock = threading.Lock()

    @property
    def kept(self) -> Optional[int]:
        """How many things are kept at most (None: all)."""
        return self._kept

    @kept.setter
    def kept(self, kept: Optional[int]) -> None:
        if kept is not None and (isinstance(kept, bool) or int(kept) != kept
                                 or kept < 0):
            raise ValueError(f"{self.name}: keeps a whole number of things "
                             f"from 0 up, or all (None), not {kept!r}")
        self._kept = None if kept is None else int(kept)

    def _keep(self, key: Hashable, value: Any) -> None:
        """Keep *value* for *key*, the oldest dropped first past the bound
        (the caller holds the lock)."""
        kept = self._kept
        if kept == 0:
            return
        if key not in self._values:
            while kept is not None and self._values \
                    and len(self._values) >= kept:
                del self._values[next(iter(self._values))]
        self._values[key] = value

    def get(self, key: Hashable, build: Callable[[], T]) -> T:
        """The thing for *key*, built now with *build* if no thread has
        built it yet. A thing kept is read without the lock where things
        are dropped by when they were built: it is whole when it is kept,
        and reading it changes nothing."""
        if not self.by_use:
            value = self._values.get(key, _NOT_BUILT)
            if value is not _NOT_BUILT:
                return value
        while True:
            with self._lock:
                if key in self._values:
                    return self._hit(key)
                slot = self._building.get(key)
                if slot is None:
                    slot = self._building[key] = _Slot()
                    break
                if slot.thread is threading.current_thread():
                    raise BuiltFromItself(f"{self.name}: {key!r} is asked "
                                          f"for while it is built, by its "
                                          f"own build")
            _wait(slot, f"{self.name}: {key!r}")
        try:
            value = build()
            with self._lock:
                self._keep(key, value)
            return value
        finally:
            # Whatever happened, the slot goes and the threads waiting on it
            # go on: a value kept is theirs, a failure they meet themselves.
            with self._lock:
                if self._building.get(key) is slot:
                    del self._building[key]
            slot.done.set()

    def _hit(self, key: Hashable) -> Any:
        """The thing kept for *key*, the newest from now on where things
        are dropped by use (the caller holds the lock)."""
        if self.by_use:
            self._values[key] = self._values.pop(key)
        return self._values[key]

    def peek(self, key: Hashable, default: Any = None) -> Any:
        """The thing for *key* where it is built, else *default*; never
        builds. Read without the lock where things are dropped by when they
        were built, as `get` reads them."""
        if not self.by_use:
            value = self._values.get(key, _NOT_BUILT)
            return default if value is _NOT_BUILT else value
        with self._lock:
            return self._hit(key) if key in self._values else default

    def put(self, key: Hashable, value: T) -> T:
        """Keep *value* as the thing for *key* (a value computed elsewhere,
        whole when it is put)."""
        with self._lock:
            self._keep(key, value)
        return value

    def forget(self, key: Hashable) -> None:
        """Drop the thing for *key*, if it is kept."""
        with self._lock:
            self._values.pop(key, None)

    def clear(self) -> None:
        """Drop every thing kept (builds running in other threads still
        finish and keep theirs)."""
        with self._lock:
            self._values.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._values)

    def __contains__(self, key: Hashable) -> bool:
        with self._lock:
            return key in self._values

    def keys(self) -> list:
        """The keys kept, oldest first (a copy)."""
        with self._lock:
            return list(self._values)

    def items(self) -> list:
        """(key, thing) of everything kept, oldest first (a copy)."""
        with self._lock:
            return list(self._values.items())


class Locks:
    """One lock per key, made the first time the key is asked for: what two
    threads must not do at once for the same key (write the same file, ask
    the same question of the same document), they do one after the other,
    and for different keys at the same time."""

    def __init__(self, name: str):
        self.name = name
        self._locks: Dict[Hashable, threading.RLock] = {}
        self._lock = threading.Lock()

    def of(self, key: Hashable):
        """The lock of *key* (the same one for every thread)."""
        with self._lock:
            held = self._locks.get(key)
            if held is None:
                held = self._locks[key] = threading.RLock()
            return held

    @contextmanager
    def held(self, key: Hashable) -> Iterator[None]:
        """Hold the lock of *key* until the block ends."""
        with self.of(key):
            yield


class Shared(Generic[T]):
    """State several threads change: each change is made under one lock
    (`changing`), and a reader gets a copy taken under it (`copy`), never
    the state while another thread changes it."""

    def __init__(self, value: T, name: str):
        self.name = name
        self._value = value
        self._lock = threading.RLock()

    @contextmanager
    def changing(self) -> Iterator[T]:
        """The state, held for this thread alone until the block ends."""
        with self._lock:
            yield self._value

    def copy(self, deep: bool = False) -> T:
        """A copy of the state as it is between two changes."""
        with self._lock:
            return copy.deepcopy(self._value) if deep \
                else copy.copy(self._value)

    def set(self, value: T) -> T:
        """Put *value* in place of the state; the state before returned."""
        with self._lock:
            before, self._value = self._value, value
            return before
