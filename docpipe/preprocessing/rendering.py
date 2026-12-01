"""
rendering.py: Renders the pages of a PDF as images, in this process or in
worker processes.

MuPDF is not thread-safe within a process: every fitz call that renders or
reads a page goes through FITZ_LOCK, and a page rendered here waits for it.
On 3,254 pages of the KWP corpus, one core took 0.125 s per page for Stage
1's text and Stage 2's two renders, 0.087 s of it the 300 dpi render for the
crops, while a whole page through Stage 1-3 took 0.150 s. A worker process
opens the PDF itself and renders whole pages exactly as `render_page_to_pil`
does, at the same resolutions, so the pages of a batch render side by side on
as many cores as the job has.

A worker imports only fitz and PIL, so it loads in a moment.
"""
from __future__ import annotations

import collections
import concurrent.futures as cf
import itertools
import multiprocessing as mp
import threading
from typing import Iterable, Iterator, Optional

import fitz
from PIL import Image

from docpipe import shared

# PyMuPDF is not thread-safe: one MuPDF context per document, and Stage 2's
# prefetch thread renders detection inputs from the same document its main
# thread renders crops and reads text from. Every fitz call on a page that
# another thread may use goes through this lock. It does not cost the overlap
# Stage 2 is after: the main thread holds it only while rendering or reading,
# never while a batch is on the GPU.
FITZ_LOCK = threading.Lock()


def render_page_to_pil(page: fitz.Page, dpi: int) -> Image.Image:
    """Renders a fitz.Page to a PIL RGB image in memory without any disk I/O."""
    zoom = dpi / 72.0
    mat  = fitz.Matrix(zoom, zoom)
    pix  = page.get_pixmap(matrix=mat, alpha=False)
    return Image.frombytes("RGB", (pix.w, pix.h), pix.samples)


def as_image(rendered: tuple) -> Image.Image:
    """A page `render_page` rendered in a worker, as `render_page_to_pil`
    returns it."""
    width, height, samples = rendered
    return Image.frombytes("RGB", (width, height), samples)

# In a worker: the one document it has open, by path.
_OPEN: dict = {}


def _document(path: str) -> fitz.Document:
    doc = _OPEN.get(path)
    if doc is None:
        for old in _OPEN.values():
            old.close()
        _OPEN.clear()
        doc = _OPEN[path] = fitz.open(path)
    return doc


def render_png(path: str, number: int, dpi: int, target: str) -> str:
    """Page *number* (from 0) of *path* at *dpi*, rendered as
    `render_page_to_pil` renders it and saved as a PNG at *target*: "" when
    it is saved, else the text of the error that stopped it. For the page
    index, which sends each page's PNG to the embedder."""
    try:
        page = _document(path)[number]
        zoom = dpi / 72.0
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        Image.frombytes("RGB", (pix.w, pix.h), pix.samples).save(target)
        return ""
    except Exception as e:                    # noqa: BLE001 — reported per page
        return f"{type(e).__name__}: {e}"


def render_page(path: str, number: int, dpis: tuple) -> dict | str:
    """{dpi: (width, height, RGB bytes)} of page *number* of *path* at each of
    *dpis*, or the text of the error that stopped it."""
    try:
        page = _document(path)[number]
        out = {}
        for dpi in dpis:
            zoom = dpi / 72.0
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            out[dpi] = (pix.w, pix.h, pix.samples)
        return out
    except Exception as e:                    # noqa: BLE001 — reported per page
        return f"{type(e).__name__}: {e}"


# The pool and its size: threads change it, so it goes through shared.
_POOL = shared.Shared({"pool": None, "size": 0}, "render pool")


def pool(size: int) -> cf.ProcessPoolExecutor:
    """The process's pool of *size* workers, kept for every later document.

    Started with spawn: a fork would copy the CUDA context and the locks of
    the model's threads. A spawned worker imports the main program again, as
    Python does for every start method but fork, so the main program must be
    importable without running: every `__main__.py` of docpipe is guarded,
    and a program read from stdin cannot start workers at all."""
    with _POOL.changing() as state:
        if state["pool"] is None or state["size"] != size:
            if state["pool"] is not None:
                state["pool"].shutdown()
            state["pool"] = cf.ProcessPoolExecutor(
                size, mp_context=mp.get_context("spawn"))
            state["size"] = size
        return state["pool"]


def batches(path: str, numbers: Iterable[list], dpis: tuple, size: int,
            depth: int) -> Iterator[list]:
    """For each list of page numbers in *numbers*, in order, the list of what
    `render_page` gave for its pages. While a batch is read, at most
    *depth* + 1 batches after it are rendering or held, as with the prefetch
    thread's queue of *depth* and the batch it renders."""
    ex = pool(size)
    pending: collections.deque = collections.deque()
    todo = iter(numbers)

    def submit(batch: list) -> None:
        pending.append([ex.submit(render_page, path, n, dpis) for n in batch])

    for batch in itertools.islice(todo, max(depth, 0) + 1):
        submit(batch)
    while pending:
        futures = pending.popleft()
        done = [f.result() for f in futures]
        following = next(todo, None)
        if following is not None:
            submit(following)
        yield done
