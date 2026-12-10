"""
chunker.py – Pack ranked retrieval hits into token-budgeted chunks, each fed to
the LLM as one QA attempt.

Author: Felix Vossel
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Optional

from .. import providers, shared
from . import wording
from .config import LLM_TOKENIZER_ID

log = logging.getLogger(__name__)

def _load_tokenizer(tokenizer_id: str = LLM_TOKENIZER_ID):
    try:
        from transformers import AutoTokenizer
        # A tokenizer that is code of the model's repository only where the
        # setting allows it, as for the run (runner.start_counting).
        return AutoTokenizer.from_pretrained(
            tokenizer_id, trust_remote_code=providers.trust_remote_code())
    except Exception as e:
        log.warning("Tokenizer '%s' unavailable, using char/4 heuristic: %s", tokenizer_id, e)
        return None


# The tokenizer (None where it cannot be loaded): built once, whole before
# any thread sees it. A failed load is kept as None, as it was.
_TOKENIZER = shared.Once(_load_tokenizer, "chat tokenizer")
# A fast tokenizer raises "Already borrowed" when two threads use it.
_TOKENIZER_LOCK = threading.Lock()


@dataclass
class Chunk:
    """One LLM QA attempt: a list of source-tagged content items."""
    items: list[dict] = field(default_factory=list)


def get_tokenizer(tokenizer_id: str = LLM_TOKENIZER_ID):
    """
    Lazily load the LLM tokenizer, cached across calls. None if it cannot be
    loaded (offline, gated repo, missing dependency) → char/4 heuristic.
    """
    return _TOKENIZER.get()


def count_tokens(text: str, tokenizer=None) -> int:
    """Token count via the tokenizer if given, else a char/4 estimate."""
    if tokenizer is not None:
        # A fast tokenizer raises "Already borrowed" when two threads use it.
        with _TOKENIZER_LOCK:
            return len(tokenizer.encode(text, add_special_tokens=False))
    return max(1, len(text) // 4)


def citation_label(hit: dict) -> str:
    """Human-readable source label for a retrieval hit.

    Goes both ways: the user reads it under the answer and the model reads it
    as the excerpt's `source`. So the words are the profile's, only the shape
    is ours.
    """
    w = wording.phrases()
    lq, rq = w["citation_quotes"]
    # The page of the piece the search found best, where the index has
    # pieces (owner decision 2026-11-17), else the passage's first page.
    page = (hit.get("piece") or {}).get("page") or hit.get("page_number")
    page_str = (w["citation_page"].format(page=page) if page is not None
                else w["citation_page_unknown"])
    sec_title = hit.get("section_title")
    kind = hit.get("owner_kind")
    section = w["citation_section"]

    # Over the whole corpus a source says whose it is, in front: the model
    # must not put two documents' numbers into one sentence unnamed, and
    # the reader has to know which PDF to open.
    whose = hit.get("document_label")
    whose = f"{whose}: " if whose else ""

    if kind == "section":
        name = sec_title or section
        return f'{whose}{section} {lq}{name}{rq}, {page_str}'
    in_sec = f' ({section} {lq}{sec_title}{rq})' if sec_title else ''
    if kind == "table":
        cap = hit.get("title") or w["citation_table"]
        return f'{whose}{w["citation_table"]} {lq}{cap}{rq}{in_sec}, {page_str}'
    if kind == "figure":
        cap = hit.get("title") or w["citation_figure"]
        return f'{whose}{w["citation_figure"]} {lq}{cap}{rq}{in_sec}, {page_str}'
    return f"{whose}{page_str}"


def format_hit(index: int, hit: dict) -> dict:
    """Build the per-item dict embedded in a chunk (with source + text)."""
    title = hit.get("title")
    body = hit.get("text") or ""
    text = f"{title}\n{body}" if title else body
    return {
        "index": index,
        "source": citation_label(hit),
        "text": text.strip(),
    }


def pack_chunks(hits: list[dict], token_budget: int, tokenizer=None) -> list[Chunk]:
    """
    Greedily pack score-ranked hits into chunks under `token_budget` each.

    A single hit larger than the whole budget gets its own OVERSIZED chunk —
    content is never truncated, so a chunk can exceed the budget.
    """
    chunks: list[Chunk] = []
    current: list[dict] = []
    current_tokens = 0

    for i, hit in enumerate(hits):
        item = format_hit(i, hit)
        t = count_tokens(item["text"], tokenizer)
        if current and current_tokens + t > token_budget:
            chunks.append(Chunk(items=current))
            current, current_tokens = [], 0
        current.append(item)
        current_tokens += t

    if current:
        chunks.append(Chunk(items=current))
    return chunks
