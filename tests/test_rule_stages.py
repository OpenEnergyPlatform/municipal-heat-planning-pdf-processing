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
# a file that imports the module: a name `sentences` of its own (a list)
# is no call of it
IMPORTS = re.compile(r"^\s*from\s+(?:docpipe|\.+)\s+import\s+[^\n]*"
                     r"\bsentences\b(?!\s+as)", re.M)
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
    called = set(CALLED.findall(source)) if IMPORTS.search(source) else ()
    for name in called:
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


def own_stage_reads() -> dict:
    """{rule name: {stage}} of the rules of the tab "stages" that the code
    of a stage reads, from the files named for a stage alone: a file of the
    first package that counts for each of its stages says nothing about
    which of them reads a rule of one of them."""
    out: dict = {}
    for stage, pattern in STAGE_FILES:
        for path in ROOT.glob(pattern):
            for name in reads_of(path.read_text(encoding="utf-8")):
                one = rules.BY_NAME.get(name)
                if one is not None and one.tab == "stages":
                    out.setdefault(name, set()).add(stage)
    return out


def unsaid(found: dict, known) -> list:
    """(rule, stage) where the code of the stage reads the rule and a save
    of it does not name the stage (`stagespage.stages_reading`)."""
    by_name = {one.name: one for one in known}
    return sorted((name, stage) for name, stages in found.items()
                  for stage in stages
                  if stage not in stagespage.stages_reading(by_name[name]))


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


def test_every_rule_of_a_stage_another_stage_reads_names_that_stage():
    found = own_stage_reads()
    # stage 6 asks its context sentences as often as stage 4 asks, stage 3
    # reads the kinds of region of stage 2
    assert {4, 6} <= found["refine_max_attempts"]
    assert {2, 3} <= found["heading_classes"]
    assert unsaid(found, rules.RULES) == []
    # the failure by construction: the rule without the stage it names
    plain = [dataclasses.replace(one, stages=())
             if one.name == "refine_max_attempts" else one
             for one in rules.RULES]
    assert unsaid(found, plain) == [("refine_max_attempts", 6)]


def test_no_rule_names_a_stage_whose_code_does_not_read_it():
    found = {**stage_reads(), **own_stage_reads()}
    assert stale(found, rules.RULES) == []
    # the failure by construction: a stage named by a rule no stage reads
    made_up = [dataclasses.replace(one, stages=(5,))
               if one.name == "quote_min_chars" else one
               for one in rules.RULES]
    assert stale(found, made_up) == [("quote_min_chars", 5)]


def test_what_a_file_reads_is_found_in_its_text_and_its_calls():
    assert reads_of('x = rules.get("quote_min_chars")') == {"quote_min_chars"}
    use = "from .. import rules, sentences\n"
    assert reads_of(use + "sentences.closes(text)") == {
        "sentence_marks", "sentence_closers"}
    assert {"abbreviations", "sentence_starts"} \
        <= reads_of(use + "sentences.ends(text)")
    # a call of a function the test does not know fails instead of reading
    # nothing
    with pytest.raises(AssertionError, match="no sample call"):
        reads_of("from docpipe import sentences\nsentences.unknown(text)")
    # a list of its own named so is not the module
    assert reads_of("sentences = []\nsentences.append(x)") == set()


def test_the_stages_that_read_a_rule_are_its_own_and_those_it_names():
    reading = lambda name: stagespage.stages_reading(  # noqa: E731
        rules.BY_NAME[name])
    assert reading("sentence_marks") == [3, 4]
    assert reading("sentence_starts") == [4]
    assert reading("refine_max_attempts") == [4, 6]
    assert reading("column_layout") == [3]
    assert reading("quote_min_chars") == []
    # the failure by construction: the field is what makes the difference
    plain = dataclasses.replace(rules.BY_NAME["sentence_marks"], stages=())
    assert stagespage.stages_reading(plain) == []


# -- the harvest (owner request 2026-11-28, "Bau die zwei bemerkten Punkte
# auch noch") --------------------------------------------------------------
# The promise, in one sentence: a save names the harvest for every rule the
# code of the harvest reads, AND for no rule that only the code of the
# stages reads (`stagespage.harvest_reads`).
#
# The code of the harvest: the extraction, the search and the reranker, and
# the client the harvest embeds its search sentences with, which stage 6
# embeds the corpus with too.
HARVEST_FILES = ("extraction/**/*.py", "inference/*.py", "embedding/*.py")
# code that is neither a stage nor the harvest, but that holds, shows or
# estimates the rules: it reads every rule and decides nothing of a run
NEITHER = ("editor/", "ruleset/", "rules.py", "estimate.py")


def reads_in(paths) -> dict:
    """{rule name: {file}} of the rules the files *paths* read."""
    out: dict = {}
    for path in paths:
        for name in reads_of(path.read_text(encoding="utf-8")):
            out.setdefault(name, set()).add(path)
    return out


def harvest_reads() -> set:
    """The rules the code of the harvest reads."""
    return set(reads_in({path for pattern in HARVEST_FILES
                         for path in ROOT.glob(pattern)}))


def stages_alone() -> set:
    """The rules the code of a stage reads and no other code does."""
    stage = set(files_of_stages())
    harvest = {path for pattern in HARVEST_FILES
               for path in ROOT.glob(pattern)}
    other = {path for path in ROOT.rglob("*.py")
             if "node_modules" not in path.parts
             and (path not in stage or path in harvest)
             and not path.relative_to(ROOT).as_posix().startswith(NEITHER)}
    return set(reads_in(stage)) - set(reads_in(other))


def unnamed(read: set, known) -> list:
    """The rules the harvest reads whose save does not name it."""
    return sorted(one.name for one in known
                  if one.name in read and not stagespage.harvest_reads(one))


def named_alone(alone: set, known) -> list:
    """The rules only a stage reads whose save names the harvest."""
    return sorted(one.name for one in known
                  if one.name in alone and stagespage.harvest_reads(one))


def test_a_save_names_the_harvest_for_every_rule_its_code_reads():
    read = harvest_reads()
    # the search of the harvest counts a picture by the size of stage 6
    # and embeds its sentences under the instruction of stage 6
    assert {"embed_picture_max_pixels", "embed_instruction"} <= read
    assert unnamed(read, rules.RULES) == []
    # the failure by construction: the rule without its word falls back to
    # its tab, which says no harvest for a rule of the stages
    plain = [dataclasses.replace(one, harvest=None)
             if one.name == "embed_picture_max_pixels" else one
             for one in rules.RULES]
    assert unnamed(read, plain) == ["embed_picture_max_pixels"]


def test_a_save_names_no_harvest_for_a_rule_only_a_stage_reads():
    alone = stages_alone()
    assert "context_sentence" in alone
    # the embedding client is the harvest's too: its time limit is no
    # stage's alone
    assert "embed_timeout_s" not in alone
    assert named_alone(alone, rules.RULES) == []
    # the failure by construction: a rule of another tab without its word
    # is the harvest's by its tab
    plain = [dataclasses.replace(one, harvest=None)
             if one.name == "context_sentence" else one
             for one in rules.RULES]
    assert named_alone(alone, plain) == ["context_sentence"]


def test_a_rule_says_the_harvest_only_where_its_tab_would_say_otherwise():
    # a word that repeats the tab is no word: it would hide a rule whose
    # code moved
    assert [one.name for one in rules.RULES if one.harvest is not None
            and one.harvest == (one.tab != "stages")] == []
    reads = lambda one: stagespage.harvest_reads(one)  # noqa: E731
    assert reads(rules.BY_NAME["quote_min_chars"]) is True
    assert reads(rules.BY_NAME["refine_max_attempts"]) is False
    assert reads(rules.BY_NAME["context_sentence"]) is False
    assert reads(rules.BY_NAME["embed_picture_max_pixels"]) is True
