"""
inflight.py: How the code keeps a model server busy (owner request
2026-12-01: "mach die Optimierungen auch bei der regulären Pipeline, auch da
sollten wir keine Bottlenecks haben").

Where the server waited on the code (scenarios rebuild 13092454, 2026-11-11):

- The embedding sent 32 requests, waited for the slowest of them, wrote, and
  only then sent the next 32; the server stood at 0 running requests most of
  the time, 25,611 entries in 77 min.
- The page index rendered 8 pages one after another in one thread, sent
  them, and waited for all 8 before it rendered the next.
- Stage 5 took the documents in the order of their folders and each
  document's tables after its figures: 162 of 164 documents were done after
  47 min, and the two largest, last, ran 80 more with 1 or 2 requests open.
- Stage 4 ran its last 20 min with 2 to 5 requests open: each document had
  places of its own, and the last documents had nothing but theirs.
- The context sentences asked one document at a time.

Three rules, one place each:

1. `Places`: the requests of one model role share one count of places in a
   process, whatever document or thread sends them (`placed`, `places`). The
   count is what the documents side by side had together before, so the
   server never gets more at once than it got; but a document left alone at
   the end of a stage uses every place, not only its own share.
2. `largest_first`: the largest work starts first, so the end of a stage is
   not its largest document alone. Within a document, the longest chain of
   requests that wait for each other starts first for the same reason.
3. `each`: a stream of requests keeps its places open. The next request
   goes out the moment one is answered, never after the slowest of a batch,
   and while the caller writes what came back; the answers come in the order
   of the stream, each with the exception its request raised where it raised
   one, so one refused item costs that item alone. A list that is written
   back batch by batch goes out through `batches`, which streams it where
   the server takes each item as a request of its own: the embedding, the
   page index, the re-embedding and the index of the harvest's values.

None of this changes what is asked or what is read from an answer: the same
requests go out, earlier.

Author: Felix Vossel
"""
from __future__ import annotations

import collections
import contextvars
import itertools
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Iterable, Iterator, Optional, Sequence

from docpipe import shared
from docpipe.extraction.throttle import AdaptiveLimit

# The documents of a stage that run side by side, and so how many places
# each role has: as many documents as this, each with the requests its
# stage allows (LLM_NUM_PARALLEL, VLM_NUM_PARALLEL).
DOC_PARALLEL = int(os.environ.get("DOC_PARALLEL", "8"))


class Places(AdaptiveLimit):
    """The places the requests of one role share in a process: a request
    holds one while it is out (`with places:`). A fixed count; the counts of
    what is open (`in_flight`, `take_peak`) are the adaptive limit's, so a
    stage could be steered by its server's queue as the harvest is."""

    def __init__(self, count: int, role: str = ""):
        count = max(1, int(count))
        super().__init__(start=count, minimum=count, maximum=count)
        self.role = role

    @property
    def count(self) -> int:
        return self.limit


_PLACES = shared.PerKey("places of a model role")


def places(role: str, per_document: int,
           documents: Optional[int] = None) -> Places:
    """The places of *role* in this process: *documents* side by side
    (DOC_PARALLEL where None), each with *per_document* requests, as one
    count every document draws from. Built once per role and count."""
    count = max(1, int(per_document)) * max(1, int(
        DOC_PARALLEL if documents is None else documents))
    return _PLACES.get((role, count), lambda: Places(count, role))


class Placed:
    """A client whose `chat.completions.create` holds one of *places* while
    its request is out; everything else is the client's own."""

    def __init__(self, client, places_: Places):
        self._client = client
        self._places = places_
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self.create))

    def create(self, *args, **kwargs):
        with self._places:
            return self._client.chat.completions.create(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._client, name)


def placed(client, places_: Places):
    """*client* sending through *places_*, once."""
    if isinstance(client, Placed):
        return client
    return Placed(client, places_)


def threads_for(work: int, places_: Places) -> int:
    """How many threads a document runs its *work* items with: as many as it
    has items, up to every place of its role, so that a document alone may
    use them all and the places, not the threads, bound the requests."""
    return max(1, min(int(work), places_.count))


def largest_first(folders: Iterable[Path], *names: str) -> list:
    """*folders* (one document each) the largest first, by the bytes of the
    first of *names* each holds: what its stage reads, and so about how much
    it asks. Ties, and folders that hold none of them, keep their order."""
    def size(folder: Path) -> int:
        for name in names:
            try:
                return (Path(folder) / name).stat().st_size
            except OSError:
                continue
        return 0
    folders = list(folders)
    order = {id(folder): at for at, folder in enumerate(folders)}
    return sorted(folders, key=lambda folder: (-size(folder),
                                               order[id(folder)]))


def longest_first(chains: Sequence[Sequence]) -> list:
    """*chains* of requests that wait for each other, the longest first,
    equal ones in their order: the longest chain is the shortest time a
    stage can end in, and it can only end then where it starts first."""
    return [chain for _at, chain in sorted(
        enumerate(chains), key=lambda pair: (-len(pair[1]), pair[0]))]


def each(items: Iterable, send: Callable, keep: int, *,
         name: str = "requests") -> Iterator[tuple]:
    """(item, answer) for every item of *items*, in their order: the answer
    is send(item), or the exception it raised.

    At most *keep* sends are open at once, and the next item goes out the
    moment one is answered, whatever the caller does with the answers
    meanwhile: up to *keep* answers more are held ahead of the one the caller
    reads, so a slow item at the head does not stop the others. Each send
    runs in a copy of the caller's context (`contextvars`): what it reads is
    what the step that asks reads. A caller that stops reading early sends
    nothing more: what has not gone out by then is not sent.
    """
    keep = max(1, int(keep))
    source = iter(items)
    context = contextvars.copy_context()

    def call(item):
        try:
            return send(item)
        except Exception as exc:              # the item's own answer
            return exc

    window: collections.deque = collections.deque()
    pool = ThreadPoolExecutor(max_workers=keep,
                              thread_name_prefix=f"inflight-{name}"[:30])

    def submit() -> None:
        for item in source:
            window.append((item, pool.submit(context.copy().run, call, item)))
            return

    try:
        for _ in range(2 * keep):
            submit()
        while window:
            item, future = window.popleft()
            answer = future.result()
            submit()
            yield item, answer
    finally:
        for _item, future in window:
            future.cancel()
        pool.shutdown(wait=True)


def batches(items: Sequence, size: int, *, one: Optional[Callable] = None,
            whole: Optional[Callable] = None, keep: Optional[int] = None,
            name: str = "requests") -> Iterator[tuple]:
    """(the first item's place, the batch, what came back) for each run of
    *size* items of *items*, in their order: a list sent to a server and
    written back batch by batch.

    Where the server takes each item as a request of its own (*one*: item ->
    its answer), the items go out as one stream (`each`) that keeps *keep*
    requests open (*size* where None): what came back for a batch is each
    item's answer or the exception its request raised, and the items of the
    next batches are out while the caller writes this one, never only after
    the slowest of it. Otherwise *whole(batch)* sends a batch at once, and
    what came back is what it returned, or the exception that failed it."""
    items = list(items)
    size = max(1, int(size))
    starts = range(0, len(items), size)
    if one is not None:
        stream = each(items, one, size if keep is None else keep, name=name)
        try:
            for start in starts:
                batch = items[start:start + size]
                yield start, batch, [answer for _item, answer in
                                     itertools.islice(stream, len(batch))]
        finally:
            stream.close()
        return
    if whole is None:
        raise ValueError("batches: neither one nor whole sends the items")
    for start in starts:
        batch = items[start:start + size]
        try:
            got = whole(batch)
        except Exception as exc:              # the batch's own answer
            got = exc
        yield start, batch, got
