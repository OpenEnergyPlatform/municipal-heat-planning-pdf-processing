"""
sentences.py: where a sentence ends, defined once.

A mark of the rule `sentence_marks`, the characters that may close the
sentence (`sentence_closers`), a space, and a capital letter or a digit
(`sentence_starts`) after the characters that may open the next sentence
(`sentence_openers`, and a list mark of `bullet_marks`) end a sentence,
unless the text before the mark ends in an abbreviation (rule
`abbreviations`) or an ordinal (`split_ordinals`). Every place that cuts
text at its sentence ends takes the cuts from `ends`: the numbered lines of
a document (`extraction/units.py`), the halves of a list entry that does not
fit a request (`extraction/addressed.py`) and the cuts of a section that is
too long for one request of stage 4 (`refinement/split.py`). Whether a text
ends a sentence where nothing of what follows is known, the end of a page's
text before a footnote of stage 3 (`preprocessing/sections.py`), is
`closes`, with the same marks and closers (owner request 2026-11-28).

Nothing here imports the extraction or the refinement at load time, so both
may import it.

Author: Felix Vossel
"""
from __future__ import annotations

import re

from . import rules


def _flat(text: str) -> str:
    # Lazy: the extraction package is not loaded where only this module is.
    from .extraction.verify import flat
    return flat(text)


def _abbreviation_ends() -> tuple:
    """The abbreviations whose point ends no sentence (rule
    `abbreviations`, case folded), longest first, matched at the end of the
    case folded text before a break."""
    return rules.derived("sentences.abbreviations", lambda: tuple(sorted(
        {_flat(a).casefold() for a in rules.get("abbreviations")}, key=len,
        reverse=True)))


def _ordinal():
    """An ordinal or a numbered heading before a point: "3." "12." ends
    nothing (rule `ordinal_max_digits` digits at most), None where the rule
    `split_ordinals` says such a point ends a sentence like any other."""
    def made():
        if rules.get("split_ordinals"):
            return None
        return re.compile(r"(?:^|\s)\d{1,%d}\.$"
                          % rules.get("ordinal_max_digits"))
    return rules.derived("sentences.ordinal", made)


def sentence_end():
    """A mark that ends a sentence (rule `sentence_marks`) with what closes
    it (`sentence_closers`), a space, and what may begin the next one: the
    characters of `sentence_openers` and a list mark of the rule
    `bullet_marks` may stand before a character of `sentence_starts`."""
    def made():
        closers = rules.get("sentence_closers")
        before = rules.get("sentence_openers") + rules.get("bullet_marks")
        return re.compile(
            r"(?<=[" + re.escape(rules.get("sentence_marks")) + r"])"
            + (r"([" + re.escape(closers) + r"]*)" if closers else r"()")
            + r"\s+(?=" + (r"[" + re.escape(before) + r"]?" if before else "")
            + r"[" + re.escape(rules.get("sentence_starts")) + r"])")
    return rules.derived("sentences.end", made)


def closing():
    """The end of a text that ends a sentence: a mark of the rule
    `sentence_marks`, then only characters of `sentence_closers`."""
    def made():
        closers = rules.get("sentence_closers")
        return re.compile(
            r"[" + re.escape(rules.get("sentence_marks")) + r"]"
            + (r"[" + re.escape(closers) + r"]*" if closers else "")
            + r"$")
    return rules.derived("sentences.closing", made)


def closes(text: str) -> bool:
    """Does *text* end a sentence: does it end, but for spaces, with a mark
    that ends a sentence and after it only characters that close one?
    What follows the text is not known here, so neither the start of the
    next sentence nor an abbreviation counts. Stage 3 sets a footnote
    after the text of its page only where it does
    (`preprocessing/sections.py`)."""
    return bool(closing().search((text or "").rstrip()))


def ends_abbreviated(text: str, after: str = "") -> bool:
    """Does *text* end with an abbreviation or an ordinal, whose point ends
    no sentence? *after* is what follows the break, which completes an
    abbreviation of two parts ("z." and "B."). Case does not count."""
    tail = _flat(text).casefold()
    ordinal = _ordinal()
    if ordinal is not None and ordinal.search(tail):
        return True
    word = _flat(after).casefold().split(" ", 1)[0] if after else ""
    for abbreviation in _abbreviation_ends():
        whole = tail
        if word and " " in abbreviation \
                and abbreviation.rsplit(" ", 1)[1] == word:
            # The break stands inside it: its first part ends *text*.
            whole = f"{tail} {word}"
        if whole.endswith(abbreviation):
            before = whole[:-len(abbreviation)]
            if not before or not before[-1].isalnum():
                return True
    return False


def ends(text: str, start: int = 0, end: int = None) -> list:
    """The matches of `sentence_end` in *text*[start:end] where a sentence
    really ends, in order: each one's `start()` is where the sentence's
    mark ends, `group(1)` the characters that close it and `end()` where
    the next sentence begins."""
    end = len(text) if end is None else end
    ahead = rules.get("abbreviation_lookahead_chars")
    found: list = []
    begin = start
    for match in sentence_end().finditer(text, start, end):
        if ends_abbreviated(text[begin:match.start()],
                            text[match.end():min(match.end() + ahead, end)]):
            continue
        found.append(match)
        begin = match.end()
    return found
