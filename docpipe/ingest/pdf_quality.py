"""
pdf_quality.py: Grades what a source PDF's text layer is worth.

Stage 1 reads text with PyMuPDF, never OCR. A PDF with no text layer at all
yields nothing. A PDF with a broken glyph map yields characters no text
holds, and a page on which most words hold one has no text layer to read
either (`docpipe.preprocessing.config.garbled`, the rule `garbled_word_share`):
Stage 1 drops its text. Both are made good by preprocessing
--transcribe-missing-text, which renders each page without text and has the
model read it (page_text_without_layer).

`check()` reports the fact and nothing more. What to do about it is policy, and
lives in the ingest pipeline: a file that cannot be read is refused, a scan or
a garbled file is registered and put on a worklist. Keeping the two apart is
the point. This module used to decide both, and its verdict on a scan cost the
corpus eleven complete plans. It also took tables of figures for garbage: it
counted letters alone, and a budget of digits and dots has few of them. Ten of
the eleven files a benchmark's corpus lost to that verdict were readable.
"""
from __future__ import annotations

from pathlib import Path

import fitz

from docpipe.preprocessing.config import garbled

SAMPLE_PAGES = 40          # pages sampled evenly across the document
EMPTY_PAGE_CHARS = 50      # a page below this counts as "no text"
MAX_EMPTY_FRACTION = 0.8   # more empty than this → scan without OCR

# Verdict prefixes. Neither is fatal: the document is readable, just not by
# PyMuPDF alone.
NO_TEXT = "NO_TEXT"
GARBLED = "BROKEN_ENCODING"


def is_missing_text_layer(reason: str) -> bool:
    """True if check() withheld a file only because it carries no text layer
    the pipeline can read: none at all (a scan) or a garbled one.

    Such a file belongs in the corpus: Stage 1 drops garbled text, and
    preprocessing renders each page without text and the model transcribes
    it. Anything else check() reports is a file nothing downstream can read.
    """
    return str(reason).startswith((NO_TEXT, GARBLED))


def _sample_page_numbers(page_count: int, limit: int = SAMPLE_PAGES) -> list[int]:
    """Evenly spread page indices, so a text cover page cannot mask a scanned body."""
    if page_count <= limit:
        return list(range(page_count))
    step = page_count / limit
    return [min(page_count - 1, int(i * step)) for i in range(limit)]


def _sampled_texts(pdf_path: Path, limit: int) -> tuple[int, list]:
    """(page count, the text of each sampled page, None where a page could
    not be read). Raises on an unreadable PDF."""
    doc = fitz.open(str(pdf_path))
    try:
        texts: list = []
        for pno in _sample_page_numbers(doc.page_count, limit):
            try:
                texts.append(doc.load_page(pno).get_text())
            except Exception:
                texts.append(None)
        return doc.page_count, texts
    finally:
        doc.close()


def inspect(pdf_path: Path, limit: int = SAMPLE_PAGES) -> dict:
    """Text-layer metrics over a page sample. Raises on an unreadable PDF.

    A page that could not be read or holds under EMPTY_PAGE_CHARS characters
    is empty; one with text is garbled where most of its words hold a
    character no working glyph map gives (`garbled`)."""
    page_count, texts = _sampled_texts(pdf_path, limit)
    m = {"page_count": page_count, "sampled": len(texts), "empty": 0,
         "chars": 0, "garbled": 0}
    for t in texts:
        if t is None or len(t.strip()) < EMPTY_PAGE_CHARS:
            m["empty"] += 1
            continue
        m["chars"] += len(t)
        m["garbled"] += garbled(t)
    return m


def check(pdf_path: Path, limit: int = SAMPLE_PAGES) -> tuple[bool, str]:
    """
    (usable, reason). `usable` is False when the PDF cannot be read, has no
    text layer or a garbled one; `reason` is a short diagnosis for the log.
    """
    try:
        m = inspect(pdf_path, limit)
    except Exception as e:
        return False, f"UNREADABLE: {type(e).__name__}: {e}"

    if m["sampled"] == 0:
        return False, "UNREADABLE: no pages"

    empty_frac = m["empty"] / m["sampled"]
    if empty_frac > MAX_EMPTY_FRACTION:
        return False, (f"{NO_TEXT}: {m['empty']}/{m['sampled']} sampled pages empty "
                       f"({empty_frac:.0%}) – scan without OCR")

    if m["garbled"]:
        return False, (f"{GARBLED}: {m['garbled']}/{m['sampled']} sampled pages "
                       f"garbled – most of their words hold a character no "
                       f"working glyph map gives")

    return True, ""
