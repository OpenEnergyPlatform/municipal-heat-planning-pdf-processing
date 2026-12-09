"""A thing threads share is seen only whole (owner request 2026-12-01, on
the scenarios pre-run that ended in its embedding step: "sorg dafür, dass
alle solche Stellen durch eine geeignete Code Struktur zusammengefasst und
allgemein gelöst werden").

Promises, each with a case that breaks it by construction:

1. A thing built once is built by one thread; a thread asking meanwhile
   waits and sees it only whole.
2. A build that fails leaves nothing behind: the next thread to ask builds
   again and meets the failure itself.
3. A build that asks for itself fails at once.
4. Things built per key: one build per key, other keys at the same time,
   and the bound on what is kept holds while threads ask, without an error;
   a bound of 0 keeps nothing, and dropped by use, a thing asked for again
   is dropped last. A thread waiting on a build that fails goes on and
   builds itself, and a long wait is said in the log.
5. State several threads change loses no change, and a reader gets a copy.
6. The library of steps is whole before a thread reads it: a thread asking
   for a box while another fills the library waits for it.
7. The flow and the rules of a profile read from many threads at once are
   read without an error.
"""
import threading
import time

import pytest

from docpipe import rules, shared
from docpipe.extraction import blocks
from docpipe.extraction import flow as flow_map

from conftest import THREAD_WAIT, joined

WAIT = THREAD_WAIT


def started(*targets):
    threads = [threading.Thread(target=one, daemon=True) for one in targets]
    for one in threads:
        one.start()
    return threads


class FlagFirst:
    """The pattern the library had until 2026-12-01: marked built before it
    is built, so that the case below can show what promise 1 rules out."""

    def __init__(self, build):
        self._build, self._built, self.value = build, False, None

    def get(self):
        if not self._built:
            self._built = True
            self.value = self._build()
        return self.value


def half_then_whole(release, began):
    def build():
        made = ["half"]
        began.set()
        release.wait(WAIT)
        made.append("whole")
        return made
    return build


# -- 1. built by one thread, seen whole ---------------------------------------

def test_a_thread_asking_while_another_builds_sees_the_thing_whole():
    release, began = threading.Event(), threading.Event()
    once = shared.Once(half_then_whole(release, began), "the test thing")
    seen = []
    builder = started(lambda: once.get())
    assert began.wait(WAIT)
    asker = started(lambda: seen.append(once.get()))
    time.sleep(0.2)
    assert seen == []           # it waits, it does not see the half
    release.set()
    joined(*builder, *asker)
    assert seen == [["half", "whole"]]


def test_the_pattern_marked_built_first_shows_the_half():
    release, began = threading.Event(), threading.Event()
    flag = FlagFirst(half_then_whole(release, began))
    seen = []
    builder = started(lambda: flag.get())
    assert began.wait(WAIT)
    seen.append(flag.get())     # does not wait: None, the half not even set
    release.set()
    joined(*builder)
    assert seen == [None]


def test_a_thing_is_built_once_however_many_threads_ask():
    builds = []
    gate = threading.Barrier(16)

    def build():
        builds.append(1)
        time.sleep(0.05)
        return object()

    once = shared.Once(build, "the test thing")
    got = []

    def ask():
        gate.wait(WAIT)
        got.append(once.get())

    joined(*started(*[ask] * 16))
    assert len(builds) == 1 and len({id(one) for one in got}) == 1


# -- 2. a failed build leaves nothing ------------------------------------------

def test_a_failed_build_leaves_nothing_and_the_next_ask_builds_again():
    tries = []

    def build():
        tries.append(1)
        if len(tries) == 1:
            raise OSError("the file is not there yet")
        return "built"

    once = shared.Once(build, "the test thing")
    with pytest.raises(OSError):
        once.get()
    assert not once.built() and once.peek() is None
    assert once.get() == "built" and len(tries) == 2


# -- 3. built from itself ---------------------------------------------------------

def test_a_build_that_asks_for_itself_fails_at_once():
    once = shared.Once(lambda: once.get(), "the test thing")
    done = []

    def ask():
        with pytest.raises(shared.BuiltFromItself):
            once.get()
        done.append(1)

    joined(*started(ask))
    assert done == [1]


def test_a_build_per_key_that_asks_for_its_key_fails_at_once():
    things = shared.PerKey("the test things")
    with pytest.raises(shared.BuiltFromItself):
        things.get("a", lambda: things.get("a", lambda: 1))
    assert things.get("a", lambda: 2) == 2


# -- 4. per key ---------------------------------------------------------------------

def test_one_build_per_key_and_other_keys_at_the_same_time():
    both = threading.Barrier(2)
    builds = []

    def build(key):
        def made():
            builds.append(key)
            both.wait(WAIT)     # both keys are built at the same time
            return key.upper()
        return made

    things = shared.PerKey("the test things")
    got = []
    joined(*started(*[lambda key=key: got.append(things.get(key, build(key)))
                     for key in ("a", "b", "a", "b")]))
    assert sorted(builds) == ["a", "b"]
    assert sorted(got) == ["A", "A", "B", "B"]


def test_the_bound_holds_while_threads_ask_without_an_error():
    things = shared.PerKey("the test things", kept=4)
    errors = []
    gate = threading.Barrier(32)

    def ask(n):
        gate.wait(WAIT)
        try:
            for i in range(200):
                key = (n + i) % 40
                assert things.get(key, lambda key=key: key * 10) == key * 10
        except Exception as exc:     # noqa: BLE001 - the test counts them
            errors.append(repr(exc))

    joined(*started(*[lambda n=n: ask(n) for n in range(32)]))
    assert errors == [] and len(things) <= 4


def test_the_eviction_without_a_lock_raises_or_loses_under_threads():
    """What promise 4 rules out: the flow's and the rules' caches dropped
    their oldest entry with `cache.pop(next(iter(cache)))`, which two
    threads can run on the same entry."""
    cache = {key: key for key in range(4)}
    first = next(iter(cache))
    cache.pop(first)
    with pytest.raises(KeyError):
        cache.pop(first)        # the second thread pops the same entry


def test_a_bound_of_zero_keeps_nothing_and_every_ask_builds():
    builds = []
    things = shared.PerKey("the test things", kept=0)
    for _ in range(2):
        assert things.get("k", lambda: builds.append(1) or "built") \
            == "built"
    assert len(builds) == 2 and len(things) == 0
    # broken by construction: the old eviction, run on an empty table
    cache: dict = {}
    with pytest.raises(StopIteration):
        while len(cache) >= 0:
            cache.pop(next(iter(cache)))


def test_a_bound_is_a_whole_number_from_zero_up():
    for wrong in (-1, 2.5, True):
        with pytest.raises(ValueError):
            shared.PerKey("the test things", kept=wrong)


def test_by_use_a_thing_asked_for_again_is_dropped_last():
    for by_use, dropped in ((True, "b"), (False, "a")):   # False: the control
        things = shared.PerKey("the test things", kept=2, by_use=by_use)
        things.get("a", lambda: 1)
        things.get("b", lambda: 2)
        assert things.get("a", lambda: 99) == 1            # asked again
        things.get("c", lambda: 3)
        assert dropped not in things and "c" in things, by_use


def test_a_thread_waiting_on_a_build_that_fails_goes_on_and_builds():
    things = shared.PerKey("the test things")
    building, fail = threading.Event(), threading.Event()
    got, errors = [], []

    def first():
        def build():
            building.set()
            fail.wait(WAIT)
            raise OSError("the file is not there yet")
        try:
            things.get("k", build)
        except OSError as exc:
            errors.append(exc)

    def second():
        building.wait(WAIT)
        got.append(things.get("k", lambda: "built"))

    threads = started(first, second)
    time.sleep(0.2)
    assert got == []                    # it waits for the first build
    fail.set()
    joined(*threads)
    assert got == ["built"] and len(errors) == 1
    # broken by construction: a build whose end is never said keeps its
    # waiter waiting
    assert shared._Slot().done.wait(0.1) is False


def test_a_long_wait_for_a_build_is_said_in_the_log(monkeypatch, caplog):
    for said_after, said in ((0.05, True), (WAIT, False)):  # WAIT: control
        monkeypatch.setattr(shared, "WAIT_SAID", said_after)
        caplog.clear()
        once = shared.Once(lambda: time.sleep(0.4) or "built", "slow thing")
        with caplog.at_level("WARNING", logger="docpipe.shared"):
            joined(*started(once.get, once.get))
        assert any("slow thing: waited" in r.getMessage()
                   for r in caplog.records) is said, said_after


# -- 5. state threads change ------------------------------------------------------------

def test_state_threads_change_loses_no_change_and_reads_a_copy():
    counts = shared.Shared({"asked": 0}, "the test counts")
    gate = threading.Barrier(16)

    def add():
        gate.wait(WAIT)
        for _ in range(1000):
            with counts.changing() as held:
                held["asked"] = held["asked"] + 1

    joined(*started(*[add] * 16))
    copied = counts.copy()
    copied["asked"] = -1
    assert counts.copy() == {"asked": 16000}


# -- 6. the library of steps --------------------------------------------------------------

class SlowProfile:
    """A profile whose boxes are handed out only when *release* is set."""

    name = "slow"

    def __init__(self, release, began):
        self.release, self.began = release, began

    def own(self, module, name):
        if name != "BOXES":
            return ()
        self.began.set()
        self.release.wait(WAIT)
        return (blocks.Box("slow_box", "A box of the slow profile", "test",
                           "", "", "", ""),)


def test_a_thread_asking_while_the_library_fills_waits_for_it(monkeypatch):
    import docpipe.profile as profile_module
    release, began = threading.Event(), threading.Event()
    slow = SlowProfile(release, began)
    monkeypatch.setattr(profile_module, "available_profiles", lambda: ["slow"])
    monkeypatch.setattr(profile_module, "load_profile", lambda name: slow)
    library = blocks._Library()
    seen = []
    filler = started(lambda: library.get("ask"))
    assert began.wait(WAIT)
    asker = started(lambda: seen.append(library.get("slow_box")))
    time.sleep(0.2)
    assert seen == []           # it waits for the library to be whole
    release.set()
    joined(*filler, *asker)
    assert seen and seen[0] is not None and seen[0].profile == "slow"


# -- 7. the flow and the rules from many threads ---------------------------------------

def test_the_flow_and_the_rules_read_from_many_threads_at_once():
    from docpipe.profile import load_profile
    profile = load_profile("scenarios")
    flow_map._loaded.clear()
    rules.reset()
    gate = threading.Barrier(16)
    errors = []

    def read():
        gate.wait(WAIT)
        try:
            assert flow_map.load(profile).numbers["piece_lines"]
            rules.load(profile)
        except Exception as exc:     # noqa: BLE001 - the test counts them
            errors.append(repr(exc))

    joined(*started(*[read] * 16))
    assert errors == []


# A thing kept is read without waiting for the lock where things are dropped
# by when they were built (owner decision 2026-12-08, "Nicht immer messen,
# einfach schneller machen"), whether it is asked for (`get`) or looked at
# (`peek`; the reranker's window, looked at for every pair, made the threads
# of a node check wait a fifth of their time, 2026-12-09): it is whole when it
# is kept, and reading it changes nothing. Where things are dropped by use, a
# read moves the thing, so it waits for the lock: the control by
# construction.

def test_a_thing_kept_is_read_while_another_thread_holds_the_lock():
    reads = (lambda things: things.get("k", lambda: "again"),
             lambda things: things.peek("k"))
    for read in reads:
        for by_use in (False, True):
            things = shared.PerKey("the test things", by_use=by_use)
            things.get("k", lambda: "built")
            got = []
            reader = threading.Thread(target=lambda: got.append(read(things)))
            with things._lock:                   # another thread holds it
                reader.start()
                if by_use:
                    reader.join(0.5)             # it waits for the lock
                    assert got == [], by_use
                else:
                    joined(reader)               # it reads without it
            joined(reader)
            assert got == ["built"], by_use
