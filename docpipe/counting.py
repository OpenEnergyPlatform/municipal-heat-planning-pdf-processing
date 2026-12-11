"""
counting.py: Counts the tokens of texts in worker processes, for a tokenizer
that counts one text at a time in a process.

A tokenizer of transformers without a fast part (a slow one, such as
Qwen4-35B-A3B's, which is program code of its model's repository) is not safe
to share between threads that encode at once, and it holds the interpreter
lock while its Python part runs, so the threads of a run that share it count
one prompt after the other. Each worker here loads the tokenizer once and
counts whole texts; a thread hands its text over and waits only for its own
count. With 16 threads, Qwen4's tokenizer counted 107 search prompts of 3,000
tokens a second under one lock, against 1,758 for a fast tokenizer of the same
words (owner decision 2026-12-11, "Eigene Prozesse").

The workers are spawned, not forked: a fork would copy the locks the run's
threads hold. A spawned worker imports the main program again, as Python does
for every start method but fork; every `__main__.py` of docpipe is guarded,
and a program read from stdin cannot start workers at all (as in
`preprocessing.rendering`). A worker imports this module and what its loader
needs, nothing of the run.
"""
from __future__ import annotations

import concurrent.futures as cf
import multiprocessing as mp
import os
from typing import Callable, Optional

# The tokenizer of this worker process, loaded once by `_start`.
_TOKENIZER = None


def _start(load: Callable) -> None:
    global _TOKENIZER
    _TOKENIZER = load()


def _count(text: str) -> int:
    return len(_TOKENIZER.encode(text, add_special_tokens=False))


def pretrained(name: str, trust_remote_code: bool):
    """The tokenizer of the model *name* from the local model cache, loaded
    with its repository's code only where *trust_remote_code* allows it."""
    from transformers import AutoTokenizer
    return AutoTokenizer.from_pretrained(
        name, trust_remote_code=trust_remote_code)


def cores() -> int:
    """The cores this process may run on, as the job's cgroup grants them."""
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:                     # no affinity on Windows, macOS
        return os.cpu_count() or 1


class Workers:
    """Worker processes that count with the tokenizer *load* returns, as many
    as *processes*, or as the job has cores but two, one at least. A worker
    starts when a text finds none idle and stays for every later text."""

    def __init__(self, load: Callable, processes: Optional[int] = None):
        self.processes = processes or max(1, cores() - 2)
        self._pool = cf.ProcessPoolExecutor(
            self.processes, mp_context=mp.get_context("spawn"),
            initializer=_start, initargs=(load,))

    def count(self, text: str) -> int:
        """The tokens of *text*, counted by a worker."""
        return self._pool.submit(_count, text).result()

    def close(self) -> None:
        """Ends the workers; a count still waiting is cancelled."""
        self._pool.shutdown(wait=True, cancel_futures=True)
