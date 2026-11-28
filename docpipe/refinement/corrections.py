"""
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
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from docpipe import rules

# A placeholder stands for a table or figure that lives in its own file. Losing
# one silently detaches an image from the text that explains it.
PLACEHOLDER_RE = re.compile(r"\[p\d+_(?:img|tbl)\d+\]")

# An edit list is meant to fix artefacts, not to rewrite the section. Removing
# more than this much of it means the model is doing something other than what
# it was asked, and the section is safer untouched. The rule
# corrections_max_shrink says how much that is.


@dataclass
class CorrectionReport:
    applied: int = 0
    rejected: list = field(default_factory=list)   # (find, reason)

    @property
    def ok(self) -> bool:
        return not self.rejected


def _placeholders(text: str) -> list:
    return PLACEHOLDER_RE.findall(text or "")


# The characters a hyphen is printed as.
_HYPHENS = "-‐‑"


def _same() -> dict:
    """The characters that are one character, as the harvest compares its
    quotes by them (rule same_characters: the typographic quote marks and
    dashes, the narrow spaces, the soft hyphen that is none)."""
    return {ord(key): value
            for key, value in rules.get("same_characters").items()
            if len(key) == 1}


def _reading(text: str) -> tuple:
    """(form, places): *text* as a quote of it reads, and for each character
    of the form the index in *text* of the character it stands for.

    A character reads as the one the rule same_characters makes it (a soft
    hyphen as none). A hyphen between two letters, with or without
    whitespace beside it, is a word broken at the end of a line or a word
    joined by it, and the quote names the same place with or without it.
    Whitespace is not read, but between two digits, where it parts two
    numbers. Letters, digits and every other character are read as they
    are, in their order."""
    same = _same()
    chars = [(one, i) for i, ch in enumerate(text)
             for one in ch.translate(same)]

    def beside(k: int, step: int) -> str:
        k += step
        while 0 <= k < len(chars) and chars[k][0].isspace():
            k += step
        return chars[k][0] if 0 <= k < len(chars) else ""

    kept = [(ch, i) for k, (ch, i) in enumerate(chars)
            if not (ch in _HYPHENS and beside(k, -1).isalpha()
                    and beside(k, 1).isalpha())]
    form: list = []
    places: list = []
    k = 0
    while k < len(kept):
        ch, i = kept[k]
        if not ch.isspace():
            form.append(ch)
            places.append(i)
            k += 1
            continue
        end = k
        while end < len(kept) and kept[end][0].isspace():
            end += 1
        if form and form[-1].isdigit() and end < len(kept) \
                and kept[end][0].isdigit():
            form.append(" ")
            places.append(i)
        k = end
    return "".join(form), places


def locate(text: str, find: str) -> list:
    """The (start, end) spans of *text* where the quote *find* stands, each
    once: as it is written, else as it reads (`_reading`). A quote that
    begins or ends with whitespace takes the text's whitespace there with
    it. Empty where it stands nowhere."""
    if not isinstance(text, str) or not isinstance(find, str) or not find:
        return []
    spans = []
    at = text.find(find)
    while at >= 0:
        spans.append((at, at + len(find)))
        at = text.find(find, at + len(find))
    if spans:
        return spans
    form, places = _reading(text)
    wanted, _ = _reading(find)
    if not wanted:
        return []
    at = form.find(wanted)
    while at >= 0:
        start, end = places[at], places[at + len(wanted) - 1] + 1
        if find[0].isspace():
            while start > 0 and text[start - 1].isspace():
                start -= 1
        if find[-1].isspace():
            while end < len(text) and text[end].isspace():
                end += 1
        spans.append((start, end))
        at = form.find(wanted, at + len(wanted))
    return spans


def apply_corrections(original: str, edits) -> tuple:
    """(text, CorrectionReport). *original* is returned unchanged for any edit that
    fails its check — the caller decides what to do about a non-empty report."""
    report = CorrectionReport()
    if not isinstance(original, str):
        report.rejected.append((None, "section content is not text"))
        return original, report
    if not isinstance(edits, list):
        report.rejected.append((None, f"edits is {type(edits).__name__}, not a list"))
        return original, report

    located = []
    for edit in edits:
        if not isinstance(edit, dict):
            report.rejected.append((None, "edit is not an object"))
            continue
        find = edit.get("find")
        replace = edit.get("replace")
        if not isinstance(find, str) or not find:
            report.rejected.append((find, "empty find"))
            continue
        if replace is None:
            replace = ""
        if not isinstance(replace, str):
            report.rejected.append((find, "replace is not text"))
            continue

        spans = locate(original, find)
        if not spans:
            # The model quoted something the section does not contain, not
            # even as it reads (`locate`): an invention, or a place it
            # misremembered.
            report.rejected.append(
                (find, "not found in the section, absent even loosely"))
            continue
        if len(spans) > 1:
            report.rejected.append((find, f"ambiguous, {len(spans)} occurrences"))
            continue

        start, end = spans[0]
        quoted = original[start:end]
        lost = set(_placeholders(quoted)) - set(_placeholders(replace))
        gained = set(_placeholders(replace)) - set(_placeholders(quoted))
        if lost or gained:
            report.rejected.append(
                (find, f"touches placeholders (lost {sorted(lost)}, "
                       f"added {sorted(gained)})"))
            continue

        located.append((start, end, find, replace))

    # Longest first, so that when two corrections cover the same sentence the
    # one that quoted more of it survives. Its "replace" is that whole passage
    # as it should read, so it carries the shorter one's fix as well.
    located.sort(key=lambda span: (span[0] - span[1], span[0]))
    taken = []
    for start, end, find, replace in located:
        clash = next(((s, e) for s, e, _ in taken if start < e and s < end), None)
        if clash:
            report.rejected.append(
                (find, f"overlaps a longer correction to the same passage "
                       f"(chars {clash[0]}-{clash[1]})"))
            continue
        taken.append((start, end, replace))

    # Back to front: splicing from the end keeps every remaining offset valid.
    text = original
    for start, end, replace in sorted(taken, reverse=True):
        text = text[:start] + replace + text[end:]
        report.applied += 1

    if _placeholders(text) != _placeholders(original):
        report.rejected.append((None, "placeholder set changed overall"))
        return original, report

    max_shrink = rules.get("corrections_max_shrink")
    if original and len(text) < len(original) * (1 - max_shrink):
        report.rejected.append(
            (None, f"section shrank by "
                   f"{100 * (1 - len(text) / len(original)):.0f}%, over the "
                   f"{100 * max_shrink:.0f}% an edit pass may remove"))
        return original, report

    return text, report
