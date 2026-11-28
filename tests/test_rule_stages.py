"""A rule names every stage that reads it (owner request 2026-11-28, "Ja
mach das": stage 3 reads the sentence rules of the flow instead of a rule of
its own).

The promise, in one sentence: every rule of a tab other than "stages" that
the code of a stage reads names that stage (`Rule.stages`), AND it names no
stage whose code does not read it, AND the stages that read a rule are its
own stage and those it names (`editor.stagespage.stages_reading`, what a
save says it does). Each part has a case that breaks it by construction.

What the code of a stage reads is found in its files: every rule a file
names in `rules.get` or `rules.derived`, and every rule a function of
`sentences.py` reads that the file calls, read while it runs.
"""
import dataclasses
import re
from pathlib import Path

import pytest

from docpipe import rules, sentences
from docpipe.editor import stagespage

ROOT = Path(__file__).resolve().parents[1] / "docpipe"
NAMED = re.compile(r"""rules\.(?:get|derived)\(\s*["']([a-z0-9_]+)["']""")
CALLED = re.compile(r"\bsentences\.(\w+)\(")
# the files of each stage; a file of the first package that no stage names
# here counts for each of its stages
STAGE_FILES = (
    (1, "preprocessing/page_text*.py"),
    (2, "preprocessing/layout*.py"), (2, "preprocessing/headings.py"),
    (3, "preprocessing/sections.py"), (3, "preprocessing/columns.py"),
    (3, "captions.py"),
    (4, "refinement/*.py"), (5, "visuals/*.py"),
    (6, "chunking/*.py"), (6, "embedding/*.py"))
SHARED = ((1, 2, 3), "preprocessing/*.py")
# what each function of sentences.py is called with to see what it reads
SAMPLES = {"closes": ("Ende.",), "closing": (),
           "ends": ("Siehe Abb. Drei zeigt es. Neu beginnt.",),
           "sentence_end": (), "ends_abbreviated": ("z.", "B.")}


def files_of_stages() -> dict:
    """{path: {stage}} of every file of the stages."""
    out: dict = {}
    for stage, pattern in STAGE_FILES:
        for path in ROOT.glob(pattern):
            out.setdefault(path, set()).add(stage)
    stages, pattern = SHARED
    for path in ROOT.glob(pattern):
        out.setdefault(path, set(stages))
    return out


def read_while_called(name: str) -> set:
    """The rules the function *name* of sentences.py reads when it runs."""
    seen: set = set()
    real = rules.get

    def spy(rule, *more, **named):
        seen.add(rule)
        return real(rule, *more, **named)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(rules, "get", spy)
        with rules.overlaid():          # made anew, so every rule is read
            getattr(sentences, name)(*SAMPLES[name])
    return seen


def reads_of(source: str) -> set:
    """The rules a file with the text *source* reads: those it names and
    those of the functions of sentences.py it calls."""
    found = set(NAMED.findall(source))
    for name in set(CALLED.findall(source)):
        assert name in SAMPLES, f"sentences.{name} has no sample call here"
        found |= read_while_called(name)
    return found


def stage_reads() -> dict:
    """{rule name: {stage}} of the rules of another tab than "stages" that
    the code of a stage reads."""
    out: dict = {}
    for path, stages in files_of_stages().items():
        for name in reads_of(path.read_text(encoding="utf-8")):
            one = rules.BY_NAME.get(name)
            if one is not None and one.tab != "stages":
                out.setdefault(name, set()).update(stages)
    return out


def missing(found: dict, known) -> list:
    """(rule, stage) where the code of the stage reads the rule and the rule
    does not name the stage."""
    by_name = {one.name: one for one in known}
    return sorted((name, stage) for name, stages in found.items()
                  for stage in stages if stage not in by_name[name].stages)


def stale(found: dict, known) -> list:
    """(rule, stage) where the rule names a stage whose code does not read
    it."""
    return sorted((one.name, stage) for one in known for stage in one.stages
                  if stage not in found.get(one.name, set()))


def test_every_rule_of_another_tab_a_stage_reads_names_that_stage():
    found = stage_reads()
    # the sentence rules: stage 3 asks whether a page's text ends a
    # sentence, stage 4 cuts a long section at its sentence ends
    assert found["sentence_marks"] == found["sentence_closers"] == {3, 4}
    assert found["abbreviations"] == {4}
    assert missing(found, rules.RULES) == []
    # the failure by construction: a rule that leaves out a stage that
    # reads it, and a file of a stage that reads a rule nobody named
    left_out = [dataclasses.replace(one, stages=(4,))
                if one.name == "sentence_closers" else one
                for one in rules.RULES]
    assert missing(found, left_out) == [("sentence_closers", 3)]
    more = {**found, "quote_min_chars": {6}}
    assert missing(more, rules.RULES) == [("quote_min_chars", 6)]


def test_no_rule_names_a_stage_whose_code_does_not_read_it():
    found = stage_reads()
    assert stale(found, rules.RULES) == []
    # the failure by construction: a stage named by a rule no stage reads
    made_up = [dataclasses.replace(one, stages=(5,))
               if one.name == "quote_min_chars" else one
               for one in rules.RULES]
    assert stale(found, made_up) == [("quote_min_chars", 5)]


def test_what_a_file_reads_is_found_in_its_text_and_its_calls():
    assert reads_of('x = rules.get("quote_min_chars")') == {"quote_min_chars"}
    assert reads_of("sentences.closes(text)") == {"sentence_marks",
                                                  "sentence_closers"}
    assert {"abbreviations", "sentence_starts"} \
        <= reads_of("sentences.ends(text)")
    # a call of a function the test does not know fails instead of reading
    # nothing
    with pytest.raises(AssertionError, match="no sample call"):
        reads_of("sentences.unknown(text)")


def test_the_stages_that_read_a_rule_are_its_own_and_those_it_names():
    reading = lambda name: stagespage.stages_reading(  # noqa: E731
        rules.BY_NAME[name])
    assert reading("sentence_marks") == [3, 4]
    assert reading("sentence_starts") == [4]
    assert reading("refine_max_attempts") == [4]
    assert reading("column_layout") == [3]
    assert reading("quote_min_chars") == []
    # the failure by construction: the field is what makes the difference
    plain = dataclasses.replace(rules.BY_NAME["sentence_marks"], stages=())
    assert stagespage.stages_reading(plain) == []
