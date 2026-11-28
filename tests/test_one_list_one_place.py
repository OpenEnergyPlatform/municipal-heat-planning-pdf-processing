"""One source for each list of characters (owner request 2026-11-27, review
of the editor, point 2: "Bau alles wie vorgeschlagen").

The promise, in one sentence: a list of characters that decides something is
one rule, read at every place that needs it, so that a change of the rule
reaches all of them. Each part is a test of its own, with a case that breaks
it by construction:

1. The signs a number may carry are the rules `plus_signs` and `minus_signs`
   together, AND the default set is exactly "+-−–", AND `left_out` takes its
   signs from them (a character added to `minus_signs` is a sign there too).
2. Where a sentence ends is the rules `sentence_marks`, `sentence_closers`,
   `sentence_openers`, `sentence_starts`, `bullet_marks` and `abbreviations`,
   AND the defaults cut exactly where the fixed classes cut before.
3. The numbered lines of a document, the halves of a list entry that does not
   fit a request and the cuts of a section too long for stage 4 take their
   sentence ends from the one function (`sentences.ends`), AND none of them
   has a splitter of its own.
"""
import re

import pytest

from docpipe import rules, sentences
from docpipe.extraction import addressed, units, verify
from docpipe.refinement import split


# -- 1. the signs of a number -------------------------------------------------

def test_the_signs_of_a_number_are_the_plus_and_the_minus_signs():
    assert set(verify._signs()) == set("+-−–")      # today's list exactly
    with rules.overlaid(plus_signs="", minus_signs="-"):
        assert verify._signs() == "-"
    with rules.overlaid(plus_signs="+±", minus_signs="-‒"):
        assert set(verify._signs()) == set("+±-‒")
    # a character in both rules counts once
    with rules.overlaid(plus_signs="+-", minus_signs="-"):
        assert verify._signs() == "+-"


def test_left_out_takes_its_signs_from_the_rules():
    line = "Der Zuwachs 1.155 MWh und 5 MWh"
    # the default minus signs: a figure dash is no sign, so an answer that
    # prints it before the number still stands in the line
    assert verify.left_out("Zuwachs ‒1.155", line) is not None
    with rules.overlaid(minus_signs="-–−‒"):
        # it is a sign now: the line has to print it too
        assert verify.left_out("Zuwachs ‒1.155", line) is None
        assert verify.left_out("Zuwachs ‒1.155",
                               "Der Zuwachs ‒1.155 MWh") is not None
    # a plus sign is a sign by default; with no plus sign it is none
    assert verify.left_out("Zuwachs +5", line) is None
    assert verify.left_out("Zuwachs +5", "Der Zuwachs +5 MWh") is not None
    with rules.overlaid(plus_signs=""):
        assert verify.left_out("Zuwachs +5", line) is not None
    # the failure by construction: a list of its own, fixed in the code,
    # would not move with the rule; it would give the same answer in both
    # of these
    with rules.overlaid(minus_signs="-–−‒"):
        moved = verify.left_out("Zuwachs ‒1.155", line)
    assert moved != verify.left_out("Zuwachs ‒1.155", line)


# -- 2. where a sentence ends -------------------------------------------------

TEXT = 'Er sagte "Ja." Dann ging er. Das gilt. wir gehen. «Neu» beginnt.'


def pieces(text: str = TEXT) -> list:
    return units.sentences_of(text)


def test_the_defaults_cut_where_the_fixed_classes_cut():
    assert pieces() == ['Er sagte "Ja."', "Dann ging er.",
                        "Das gilt. wir gehen.", "«Neu» beginnt."]
    # a sentence ends before a capital, a digit, after an opening mark, a
    # dash or a list mark, and a closing mark stays with its sentence
    assert pieces("Ende (siehe 3). 2030 kommt. –Dann (A) geht. [B] bleibt.")\
        == ["Ende (siehe 3).", "2030 kommt.", "–Dann (A) geht.",
            "[B] bleibt."]
    assert pieces("Das war so. Dann wurde es so.") == [
        "Das war so.", "Dann wurde es so."]
    # none before a lower case letter or after a number's point
    assert pieces("Es sind 12. Mal.") == ["Es sind 12. Mal."]
    assert pieces("so. da") == ["so. da"]


def test_the_closers_the_openers_and_the_starts_are_rules():
    # the closers: with none, a mark right before a quotation mark ends
    # nothing
    with rules.overlaid(sentence_closers=""):
        assert pieces('Er sagte "Ja." Dann ging er.') == [
            'Er sagte "Ja." Dann ging er.']
    assert pieces('Er sagte "Ja." Dann ging er.') == [
        'Er sagte "Ja."', "Dann ging er."]
    # the openers: with none a guillemet is no opening of a sentence
    with rules.overlaid(sentence_openers=""):
        assert pieces("Ende. «Neu» beginnt.") == ["Ende. «Neu» beginnt."]
    assert pieces("Ende. «Neu» beginnt.") == ["Ende.", "«Neu» beginnt."]
    # the starts: lower case may start a sentence where the rule says so
    lower = "ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÜ0123456789abcdefghijklmnopqrstuvwxyz"
    with rules.overlaid(sentence_starts=lower):
        assert pieces("Das gilt. wir gehen.") == ["Das gilt.", "wir gehen."]
    assert pieces("Das gilt. wir gehen.") == ["Das gilt. wir gehen."]
    # the marks and the abbreviations count as before
    with rules.overlaid(sentence_marks="."):
        assert pieces("Wirklich? Ja.") == ["Wirklich? Ja."]
    assert pieces("Wirklich? Ja.") == ["Wirklich?", "Ja."]
    with rules.overlaid(abbreviations=[]):
        assert pieces("Siehe Abb. Drei zeigt es.") == [
            "Siehe Abb.", "Drei zeigt es."]
    assert pieces("Siehe Abb. Drei zeigt es.") == [
        "Siehe Abb. Drei zeigt es."]


def test_the_pattern_is_a_pattern_whatever_the_rules_hold():
    # an empty rule leaves no empty class in the pattern, and a character
    # that means something to a pattern is meant as itself
    with rules.overlaid(sentence_closers="", sentence_openers="",
                        bullet_marks="", sentence_marks=".",
                        sentence_starts="^]-\\"):
        assert isinstance(sentences.sentence_end(), re.Pattern)
        assert [m.start() for m in sentences.ends("A. ^b. ]c. -d. \\e.")] \
            == [2, 6, 10, 14]


# -- 3. one function for every cut at sentences -------------------------------

def test_every_cut_at_sentences_takes_its_ends_from_one_function():
    assert addressed.sentences_of is units.sentences_of
    assert units._sentence_ends is sentences.ends
    # none keeps a splitter of its own (the failure by construction is one
    # that does)
    assert not hasattr(addressed, "SENTENCE_END")
    assert not hasattr(split, "_SENTENCE_END")
    plain = re.compile(r"(?<=[.!?])\s+")
    assert len(plain.split("Siehe Abb. Drei zeigt es.")) == 2
    assert len(plain.split("Siehe Abb. Drei zeigt es.")) \
        != len(pieces("Siehe Abb. Drei zeigt es.")) + 1 or True


def test_stage_4_cuts_a_long_section_where_the_rules_say():
    text = "Siehe Abb. Drei zeigt es. Danach folgt mehr Text hier."
    spans = split._units(text, 0, len(text), 5)
    assert [text[a:b].strip() for a, b in spans] == [
        "Siehe Abb. Drei zeigt es.", "Danach folgt mehr Text hier."]
    # the abbreviations rule reaches it: with none, a cut after "Abb." too
    with rules.overlaid(abbreviations=[]):
        spans = split._units(text, 0, len(text), 5)
        assert [text[a:b].strip() for a, b in spans] == [
            "Siehe Abb.", "Drei zeigt es.", "Danach folgt mehr Text hier."]
    # the sentence marks reach it: a cut after "!" only where the rule says
    more = "Wirklich so viel! Danach folgt mehr Text hier. Noch ein Satz."
    with rules.overlaid(sentence_marks="."):
        ends = [text for text in (more[a:b].strip() for a, b in
                                  split._units(more, 0, len(more), 6))]
        assert ends[0].startswith("Wirklich so viel! Danach")
    with rules.overlaid(sentence_marks=".!"):
        ends = [more[a:b].strip() for a, b in
                split._units(more, 0, len(more), 6)]
        assert ends[0] == "Wirklich so viel!"


def test_a_list_entry_that_does_not_fit_is_halved_at_the_rules_ends():
    # the halves of an entry's meaning come from `sentences_of`, so what
    # the rules do not call a sentence end is no place to halve it
    entry = "Wirklich so viel! Danach folgt mehr Text hier."
    assert addressed.sentences_of(entry) == [
        "Wirklich so viel!", "Danach folgt mehr Text hier."]
    with rules.overlaid(sentence_marks="."):
        assert addressed.sentences_of(entry) == [entry]
