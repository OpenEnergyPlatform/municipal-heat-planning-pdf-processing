"""
page_text.py: Stage 1. Extracts the text of every page with PyMuPDF, as
rawdict.

Text blocks are extracted per page and returned as PageData. Paragraphs are
deliberately not merged: Stage 2 suppression needs block boundaries precise
enough to match model-predicted boxes. Bboxes are [x0, y0, x1, y1] in points,
origin top-left, stored without coordinate flipping.

Author: Felix Vossel
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Optional

import fitz

from .. import rules
from .config import garbled, strip_private_use
from .models import Block, PageData

log = logging.getLogger(__name__)


def hyphen_exceptions():
    """Words that must not be pulled across a line-ending hyphen.

    "Wärme-" + "und Kälteversorgung" is one construction, not one word, and so
    is "short-" + "and long-term". Which words do that is a property of the
    language, so the profile says so (the rule `hyphen_exceptions`); the core
    would silently glue the wrong corpus together.
    """
    return rules.derived("stage_text:hyphen_exceptions", lambda: re.compile(
        r"^(?:" + "|".join(re.escape(w) for w in
                           rules.get("hyphen_exceptions")) + r")\b",
        re.IGNORECASE))


def _rect_to_bbox(rect: fitz.Rect) -> list[float]:
    return [round(rect.x0, 2), round(rect.y0, 2), round(rect.x1, 2), round(rect.y1, 2)]


# Counts private-use glyphs dropped while extracting one document, so a
# document typeset with symbol fonts is visible in the log rather than silently
# thinned out.
_PRIVATE_USE_DROPPED = [0]


def _spans_to_text(block: dict) -> str:
    """Text of a rawdict block, with hyphenation across line breaks resolved."""
    lines_text: list[str] = []

    for line in block.get("lines", []):
        line_chars: list[str] = []
        for span in line.get("spans", []):
            for char in span.get("chars", []):
                c = char.get("c", "")
                if c:
                    line_chars.append(c)
        line_str, dropped = strip_private_use("".join(line_chars))
        if dropped:
            _PRIVATE_USE_DROPPED[0] += dropped
        line_str = line_str.strip()
        if line_str:
            lines_text.append(line_str)

    result: list[str] = []
    keep_the_hyphen = hyphen_exceptions()
    join_words = rules.get("join_hyphenated_words")

    for line in lines_text:
        if not result:
            result.append(line)
            continue

        prev = result[-1]

        if prev.endswith("-") and line:
            before_dash = prev[-2] if len(prev) >= 2 else ""
            after_dash  = line[0]

            exception_match = keep_the_hyphen.match(line)

            if (
                join_words
                and before_dash.isalpha()
                and before_dash.islower()
                and after_dash.isalpha()
                and after_dash.islower()
                and not exception_match
            ):
                result[-1] = prev[:-1] + line
                continue

        result.append(" " + line)

    return "".join(result)


def _dominant_font(block: dict) -> tuple[Optional[float], bool]:
    """(char-weighted dominant font size, bold-majority flag) of a rawdict text
    block. Size is None when the block has no chars."""
    sizes: dict[float, int] = {}
    bold_chars = 0
    total_chars = 0
    for line in block.get("lines", []):
        for span in line.get("spans", []):
            n = len(span.get("chars", []))
            if n == 0:
                continue
            size = round(float(span.get("size", 0.0)), 1)
            sizes[size] = sizes.get(size, 0) + n
            flags = int(span.get("flags", 0))
            font = str(span.get("font", ""))
            if (flags & 16) or "bold" in font.lower():  # bit 4 = bold
                bold_chars += n
            total_chars += n
    if total_chars == 0:
        return None, False
    dominant_size = max(sizes, key=sizes.get)
    return dominant_size, bold_chars >= total_chars * rules.get(
        "bold_block_share")


def _is_valid_text_block(text: str) -> bool:
    """Returns True if the text block contains enough content to be useful."""
    stripped = text.strip()
    if len(stripped) < rules.get("text_block_min_chars"):
        return False
    if not any(c.isalnum() for c in stripped):
        return False
    return True


def _extract_page_text(page: fitz.Page, page_index: int) -> PageData:
    """Extracts text blocks from a single fitz.Page via rawdict."""
    page_num  = page_index + 1
    rect      = page.rect
    page_data = PageData(
        page_number=page_num,
        width_pt=round(rect.width,  2),
        height_pt=round(rect.height, 2),
    )

    prefix       = f"p{page_index}"
    text_counter = 0

    raw = page.get_text("rawdict", flags=0)
    layer: list[str] = []               # the text of every block, kept or not

    for block in raw.get("blocks", []):
        if block.get("type") != 0:      # non-text (type 1 = image): Stage 2 detects those
            continue

        bbox = _rect_to_bbox(fitz.Rect(block["bbox"]))
        text = _spans_to_text(block)
        layer.append(text)

        if not _is_valid_text_block(text):
            continue

        font_size, font_bold = _dominant_font(block)
        block_id = f"{prefix}_t{text_counter}"
        page_data.blocks.append(
            Block(id=block_id, type="text", bbox=bbox, content=text,
                  font_size=font_size, font_bold=font_bold)
        )
        text_counter += 1

    # A page on which most words hold a character no working font map gives
    # has no text layer to read (config.garbled): its text is dropped, and it
    # is a page without text, which the model reads from its picture; Stage 2
    # reads nothing from its layer either. The words are counted over every
    # block of the layer, those too that the test above drops for holding no
    # letter or digit: a font without a map gives U+FFFD for every glyph, so
    # its blocks hold nothing else and are dropped one by one, and the few
    # left in a working font (a footer, a heading) passed for the page's text
    # while the page itself was never read.
    if layer and garbled(" ".join(layer)):
        page_data.blocks = []
        page_data.text_garbled = True

    page_data.blocks.sort(key=lambda b: (b.bbox[1], b.bbox[0]))

    log.debug(f"Page {page_num}: {len(page_data.blocks)} text blocks extracted")
    return page_data


def extract_all_pages(
    pdf_path: str | Path,
    page_range: Optional[tuple[int, int]] = None,
) -> tuple[list[PageData], list[fitz.Page], fitz.Document, int]:
    """
    Extracts text and returns (pages, fitz_pages, fitz_doc, n_failed), where
    fitz_pages is index-aligned with pages and n_failed counts pages that were
    skipped. *page_range* is (start, end), 0-indexed and end-exclusive.

    The caller MUST close fitz_doc once Stage 2 is done: the returned
    fitz.Page objects are only valid while their parent document is open.
    """
    pdf_path = Path(pdf_path)
    doc      = fitz.open(str(pdf_path))
    total    = len(doc)

    start = 0
    end   = total
    if page_range:
        start, end = page_range
        end = min(end, total)

    page_indices = list(range(start, end))

    log.info(
        f"Stage 1: '{pdf_path.name}' – {len(page_indices)} pages (text extraction)"
    )

    pages:      list[PageData]  = []
    fitz_pages: list[fitz.Page] = []
    n_failed = 0
    _PRIVATE_USE_DROPPED[0] = 0

    for i, page_index in enumerate(page_indices):
        try:
            fitz_page = doc[page_index]
            # Build before appending: a failure must not leave the two lists at
            # mismatched lengths.
            page_data = _extract_page_text(fitz_page, page_index)
            pages.append(page_data)
            fitz_pages.append(fitz_page)
        except Exception as e:
            n_failed += 1
            log.error(f"Page {page_index + 1} failed: {e}")

        done = i + 1
        if done % 20 == 0 or done == len(page_indices):
            log.info(f"Stage 1: {done}/{len(page_indices)} pages done")

    if n_failed:
        log.warning(
            f"Stage 1: {n_failed}/{len(page_indices)} page(s) FAILED – "
            f"extraction is incomplete"
        )
    if _PRIVATE_USE_DROPPED[0]:
        log.warning(
            f"Stage 1: dropped {_PRIVATE_USE_DROPPED[0]} private-use glyph(s) – "
            f"'{pdf_path.name}' uses a symbol font whose characters carry no "
            f"Unicode meaning"
        )
    garbled_pages = sum(1 for p in pages if p.text_garbled)
    if garbled_pages:
        log.warning(
            f"Stage 1: {garbled_pages}/{len(pages)} page(s) of "
            f"'{pdf_path.name}' have a garbled text layer – their text is "
            f"dropped, and they count as pages without text, which "
            f"--transcribe-missing-text has the model read"
        )
    log.info(f"Stage 1: done – {len(pages)}/{len(page_indices)} pages")
    return pages, fitz_pages, doc, n_failed