"""A test reads what a thread it started made only after the thread has
ended (`conftest.joined`): it waits for the end, AND it fails, naming the
thread, where the thread has not ended in time."""
import threading

import pytest

from conftest import joined


def test_a_thread_that_ends_is_waited_for():
    done = []
    one = threading.Thread(target=lambda: (done.append(1)))
    one.start()
    joined(one)
    assert done == [1] and not one.is_alive()


def test_a_thread_that_has_not_ended_fails_the_test_by_name():
    # By construction: the thread waits for what the test gives only after.
    go = threading.Event()
    one = threading.Thread(target=go.wait, name="held", daemon=True)
    one.start()
    with pytest.raises(AssertionError, match="held has not ended"):
        joined(one, seconds=0.2)
    go.set()
    joined(one)
