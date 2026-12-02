# docpipe.ingest.pdf_quality

`docpipe/ingest/pdf_quality.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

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

## Functions

### is_missing_text_layer

```python
def is_missing_text_layer(reason: str) -> bool
```

True if check() withheld a file only because it carries no text layer
the pipeline can read: none at all (a scan) or a garbled one.

Such a file belongs in the corpus: Stage 1 drops garbled text, and
preprocessing renders each page without text and the model transcribes
it. Anything else check() reports is a file nothing downstream can read.

### inspect

```python
def inspect(pdf_path: Path, limit: int = SAMPLE_PAGES) -> dict
```

Text-layer metrics over a page sample. Raises on an unreadable PDF.

A page that could not be read or holds under EMPTY_PAGE_CHARS characters
is empty; one with text is garbled where most of its words hold a
character no working glyph map gives (`garbled`).

### check

```python
def check(pdf_path: Path, limit: int = SAMPLE_PAGES) -> tuple[bool, str]
```

(usable, reason). `usable` is False when the PDF cannot be read, has no
text layer or a garbled one; `reason` is a short diagnosis for the log.

[Back to the index](../README.md)
