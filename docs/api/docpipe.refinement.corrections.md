# docpipe.refinement.corrections

`docpipe/refinement/corrections.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

corrections.py: Applies a model's edit list to a section and refuses
the edits that do not hold up.

Refinement used to have the model return the whole section, which is
mostly retyping: measured over 60 scenarios documents, 28% of sections came
back byte-identical, the median similarity was 99%, and only 166 of
4887 sections were real conversions, so the stage spent the expensive
part of the call, the tokens it writes, on copying its own input.

Asking for the changes instead is cheap, and unsafe unless every one
of them is checked against the original first: a find or replace the
model half-remembered would otherwise rewrite a sentence nobody asked
it to touch, or match in two places and change the wrong one. Nothing
here is applied on trust. The text to find must be present, exactly
once, in the section as the model received it, the only text it can
honestly be quoting. Present as it reads, not byte for byte (`locate`):
a quote may differ from the text in whitespace, in a word broken at the
end of a line ("environ- mental", "struc- ture", a soft hyphen) and in
the characters the rule same_characters makes one (the typographic quote
marks and dashes the harvest compares its quotes by), never in a letter,
a digit or the order of either, and whitespace between two digits parts
two numbers. Replayed on the 36,337 corrections of the scenarios run of
2026-11-27, 1,000 of the 6,154 refused ones stood in their section as
it reads, most of them a word broken at a line end, quoted with its
line break or broken one letter off. Where two corrections cover the same passage,
the longer one wins and the other is reported as overlapping. An
edit may not add, drop or alter a [pN_tblM] or [pN_imgM] placeholder.
The edits together may not remove more than the rule
corrections_max_shrink of the section.

The first two rules used to be one: each find was looked up in the
text left by its predecessors. That punished the model for following
the instruction to quote whole sentences, since two fixes to one
sentence then overlap by construction, and the second was reported as
quoting text absent from the document when the text had in fact been
edited away moments earlier by the first. Of 4828 corrections checked
this way on one book, 1144 were refused for that reason.

A rejected edit is dropped and reported, never guessed at. If the
caller finds anything in the returned report, keeping the original
section is the safe choice, since the model's picture of it evidently
did not match.

Author: Felix Vossel

## Classes

### CorrectionReport

```python
@dataclass
class CorrectionReport
```

Fields:

- `applied: int = 0`
- `rejected: list = field(default_factory=list)`: (find, reason)

#### CorrectionReport.ok

```python
@property
def ok(self) -> bool
```

## Functions

### locate

```python
def locate(text: str, find: str) -> list
```

The (start, end) spans of *text* where the quote *find* stands, each
once: as it is written, else as it reads (`_reading`). A quote that
begins or ends with whitespace takes the text's whitespace there with
it. Empty where it stands nowhere.

### apply_corrections

```python
def apply_corrections(original: str, edits) -> tuple
```

(text, CorrectionReport). *original* is returned unchanged for any edit that
fails its check — the caller decides what to do about a non-empty report.

[Back to the index](../README.md)
