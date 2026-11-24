"""
What the words of an answer may leave out of the line they are taken from
(owner decision 2026-11-24: "Die eigentlichen Werte sollen nicht erfunden
sein aber sinnvoll extrahiert sein, also ohne Artefakte"; asked how far, he
chose that whole words may be left out too; and "Auch KWP umstellen": for
every profile), and the example a request shows of its field.

The promises, each part a test of its own with a case that breaks it by
construction:

1. Under "words" the words of an answer stand in a line where every one of
   them stands there, in their order, whatever the line prints between two
   of them, AND inside a word nothing but characters that are neither
   letters nor digits may be missing; under "marks" the line prints no
   letter between two words either; under "nothing" no answer is read so.
   AND under no choice a letter or a digit is added, changed or put in
   another order, AND a number of an answer is a whole number of the line,
   with every sign the answer prints between its digits and with its sign,
   AND words without a letter, a number alone, stand in the line as they
   are or not at all, AND a letter the line prints right at a word (a
   footnote mark, a lost space) does not keep the word from being found.
2. The reading (`addressed.resolve`), the check of a value
   (`verify.value_in_quote`), of a coordinate (`pipeline.answer_in_quote`),
   of a print without an entry (`pipeline._print_read`) and of the plan's
   word for a year (`pipeline.named_year`) read an answer's own words alike
   (`verify.said_in`), AND the name of a list's entry is looked for as it
   is, in the review too (`review.backed`), AND a longer entry at the place
   of a wording still wins.
3. A value that left something out of its line carries the line's wording
   of it beside it (`value_raw`), AND a value that stands in its line as it
   is carries none.
4. A request shows the example of its field, as a part of its own, where
   the rule `field_example` says so, a value of a list as its words and the
   name of its entry, AND shows none where the rule is off, AND is told
   what the example is only where it carries one.
"""
import pytest

from docpipe import prompts, rules
from docpipe.extraction import (addressed, fields, pipeline, review, shows,
                                thread)
from docpipe.extraction.pipeline import Row, Source, merge_field
from docpipe.extraction.verify import (flat, left_out, said_in,
                                       value_in_quote)
from docpipe.profile import load_profile

from test_addressed import (ENERGY, SCENARIOS, SLOTS, SPEC, Model, plan_of,
                            reader_of)

AUTHOR = SCENARIOS.by_uri["publication_author"]
SECTOR = SCENARIOS.by_uri["study_sector"]
LINE = "Keywan Riahi1,2*, Shinichiro 15 Fujimori3 and Elmar Kriegler4"
BROKEN = "The work was done within the CD- LINKS project."
# An accent the text layer tore off its letter, a footnote mark that is a
# letter right at the name, and two words without the space between them.
TORN = "Jos ́e G ́omeza,b and Detlef P. vanVuuren3"


@pytest.fixture(autouse=True)
def words():
    """Every test reads with the choice "words", the standard of every
    profile, whatever the profile of the test run says; a test of another
    choice lays it over."""
    rules.reset()
    with rules.overlaid(answer_leaves_out="words"):
        yield
    rules.reset()


def choice(*labels) -> fields.Slot:
    """A coordinate that chooses among entries of these names."""
    return fields.Slot(name="choice", kind=fields.CHOICE, options=tuple(
        fields.Option(label=label, uri=f"x:{i}")
        for i, label in enumerate(labels)))


def stretch(words, text):
    found = left_out(words, text)
    return None if found is None else flat(text)[found[0]:found[1]]


# -- 1: what may be left out ---------------------------------------------------

def test_words_leave_out_marks_inside_a_word_and_words_between_two():
    assert stretch("Shinichiro Fujimori", LINE) == "Shinichiro 15 Fujimori"
    assert stretch("CD-LINKS", BROKEN) == "CD- LINKS"
    # an accent the text layer tore off its letter
    assert left_out("Développement", "Agence de D ́eveloppement")
    # whole words between two of the answer's
    assert stretch("Riahi Kriegler", LINE) == (
        "Riahi1,2*, Shinichiro 15 Fujimori3 and Elmar Kriegler")


def test_a_letter_right_at_a_word_does_not_keep_it_from_being_found():
    # a footnote mark that is a letter, glued to the name it marks
    assert stretch("José Gómez", TORN) == "Jos ́e G ́omez"
    # the space between two words lost
    assert stretch("Detlef van Vuuren", TORN) == "Detlef P. vanVuuren"
    # the failure by construction: a letter of the word itself is none
    assert left_out("José Gomes", TORN) is None
    assert left_out("Detlef von Vuuren", TORN) is None


@pytest.mark.parametrize("way", ["words", "marks"])
def test_no_letter_or_digit_is_added_changed_or_put_in_another_order(way):
    with rules.overlaid(answer_leaves_out=way):
        assert left_out("Shinichiro Fujimoto", LINE) is None
        assert left_out("Shinichiro Fujimori Junior", LINE) is None
        assert left_out("Fujimori Shinichiro", LINE) is None
        assert left_out("SSP5", "the SSP2 baseline") is None
        # inside a word no letter may be missing
        assert left_out("Shinchiro", LINE) is None


@pytest.mark.parametrize("way", ["words", "marks"])
def test_a_number_of_an_answer_is_a_whole_number_of_the_line(way):
    with rules.overlaid(answer_leaves_out=way):
        # what a line end did to a name with a number in it
        assert stretch("RCP 4.5", "the RCP- 4.5 pathway") == "RCP- 4.5"
        assert stretch("SSP2", "the SSP- 2 baseline") == "SSP- 2"
        assert stretch("Net-Zero 2050",
                       "the Net- Zero1 2050 case") == "Net- Zero1 2050"
        # a hyphen after a letter joins two parts of a name and is no sign
        assert stretch("Net-Zero-2050", "Net- Zero 2050") == "Net- Zero 2050"
        # the failures by construction: digits of two numbers are no number
        assert left_out("Wert 12", "Wert: 1.155,2 MWh") is None
        assert left_out("Jahr 2050", "Jahr mit 12.0, 5.0 und 3") is None
        # a sign between two digits is neither left out nor added
        assert left_out("RCP 45", "the RCP- 4.5 pathway") is None
        assert left_out("RCP 4.5", "the RCP- 45 pathway") is None
        # a piece of a longer number is not that number
        assert left_out("Table 2", "Table- 12") is None
        assert left_out("Table 2", "Table- 2.5") is None
        assert left_out("Table 5", "Table- 2.5") is None
        # the sign a number is told with is printed by the line as well
        assert stretch("Saldo -5", "Saldo: -5 MWh") == "Saldo: -5"
        assert left_out("Saldo -5", "Saldo: 5 MWh") is None


@pytest.mark.parametrize("way", ["words", "marks"])
def test_a_number_alone_stands_in_its_line_as_it_is_or_not_at_all(way):
    with rules.overlaid(answer_leaves_out=way):
        for number, line in (("-5", "Verbrauch 5 MWh"),
                             ("20 30", "Wert 20 und 30"),
                             ("1155", "Verbrauch 1.155 MWh"),
                             ("12", "Verbrauch 1.155,2 MWh"),
                             ("2030 2050", "von 2030 bis 2050")):
            assert left_out(number, line) is None, number
            # the reading refuses it as it does with the rule off
            assert resolved(number, line=line).why == \
                addressed.WORDS_NOT_IN_LINE, number
        assert resolved("1.155", line="Verbrauch 1.155 MWh").why is None
    # the failure by construction: the same numbers with a word are words,
    # each a whole number of the line
    assert stretch("von 2030 2050", "von 2030 bis 2050") == \
        "von 2030 bis 2050"


def test_marks_lets_no_word_be_left_out_and_nothing_reads_no_answer_so():
    with rules.overlaid(answer_leaves_out="marks"):
        assert stretch("Shinichiro Fujimori", LINE) == \
            "Shinichiro 15 Fujimori"
        assert left_out("Riahi Kriegler", LINE) is None
        # a later place of the first word is tried where an earlier one has
        # a letter after it
        assert stretch("Elmar Kriegler", "Elmar and Elmar 7 Kriegler") == \
            "Elmar 7 Kriegler"
        # many places of a number and the last word missing: found out at
        # once (one pattern over all the words tried every way to split the
        # digits and did not end)
        assert left_out("a 1 1 1 2", "a " + "1 " * 400) is None
    with rules.overlaid(answer_leaves_out="nothing"):
        assert left_out("Shinichiro Fujimori", LINE) is None
        assert left_out("CD-LINKS", BROKEN) is None


# -- 2: the places that read an answer's own words read alike ------------------

def resolved(words, line=LINE, **values):
    text = Source("section", 9, line, {"document_id": 7, "page": 1})
    plan = plan_of(text)
    shown, _ = addressed.show_value(
        plan, {"at": {"owner": ["section", 9], "line": 1}, "value": "x"})
    with rules.overlaid(**values):
        return addressed.resolve(shown, {"at": "1", "words": words},
                                 plan.passages)


def test_the_reading_takes_words_that_leave_something_out():
    assert resolved("Shinichiro Fujimori").why is None
    assert resolved("Riahi Kriegler").why is None
    # the failures by construction: a changed letter, and the rule off
    assert resolved("Shinichiro Fujimoto").why == addressed.WORDS_NOT_IN_LINE
    assert resolved("Shinichiro Fujimori", answer_leaves_out="nothing").why \
        == addressed.WORDS_NOT_IN_LINE
    assert resolved("Riahi Kriegler", answer_leaves_out="marks").why \
        == addressed.WORDS_NOT_IN_LINE
    # the check of the answer in its quote off: the words are taken as given
    assert resolved("Shinichiro Fujimoto",
                    check_answer_in_quote=False).why is None


def test_a_value_is_checked_as_it_was_read():
    assert value_in_quote({"value": "Shinichiro Fujimori"}, AUTHOR, LINE)
    assert not value_in_quote({"value": "Shinichiro Fujimoto"}, AUTHOR, LINE)
    with rules.overlaid(answer_leaves_out="nothing"):
        assert not value_in_quote({"value": "Shinichiro Fujimori"}, AUTHOR,
                                  LINE)
        assert value_in_quote({"value": "Elmar Kriegler"}, AUTHOR, LINE)


def test_the_name_of_a_lists_entry_is_looked_for_as_it_is():
    label = next(label for labels in SECTOR.vocabulary.values()
                 for label in labels[:1] if len(label.split()) > 1)
    first, *rest = label.split()
    quote = f"The study covers {first} and many other {' '.join(rest)}."
    assert label.casefold() not in quote.casefold()
    # the entry's own name, its words standing apart in the quote: no
    assert not value_in_quote({"value": label}, SECTOR, quote)
    # the answer's own wording of it may leave the words between out
    assert value_in_quote({"value": label, "value_raw": label}, SECTOR,
                          quote)
    with rules.overlaid(answer_leaves_out="nothing"):
        assert not value_in_quote({"value": label, "value_raw": label},
                                  SECTOR, quote)
    # the review holds an answer to the same: an entry without a wording is
    # its name, a wording is the answer's own words
    shown = [Source("section", 1, quote)]
    assert not review.backed(SECTOR, label, None, quote, shown)
    assert review.backed(SECTOR, label, label, quote, shown)


def test_a_coordinate_is_checked_as_it_was_read():
    free = fields.Slot(name="subject", kind=fields.TEXT)
    assert pipeline.answer_in_quote(free, "CD-LINKS", None, BROKEN)
    assert not pipeline.answer_in_quote(free, "CD-LINKED", None, BROKEN)
    with rules.overlaid(answer_leaves_out="nothing"):
        assert not pipeline.answer_in_quote(free, "CD-LINKS", None, BROKEN)
    # a choice: its wording may leave something out, its name may not
    slot = choice("Net Zero", "Reference")
    quote = "the Net- Zero1 pathway"
    assert pipeline.answer_in_quote(slot, "Net Zero", "Net-Zero", quote)
    assert not pipeline.answer_in_quote(slot, "Net Zero", None, quote)


def test_a_print_without_an_entry_and_the_plans_word_are_checked_alike():
    assert said_in("Kilo-Joule je Kopf", "bei 12 Kilo- Joule je Kopf im Jahr")
    assert not said_in("Kilo-Joule je Tag", "bei 12 Kilo- Joule je Kopf")
    # a unit no entry of its list fits, as the plan prints it over a line end
    quote = "Der Verbrauch lag bei 12 Kilo- Joule je Kopf im Jahr 2020."
    answer = {"value": None, "value_raw": "Kilo-Joule je Kopf",
              "quote": quote}

    unit = fields.unit_slot(SPEC, ENERGY)

    def unit_read():
        row = Row("R1", 0, {})
        merge_field([row], [Source("section", 1, quote)], unit,
                    {"answers": {"R1": answer}})
        return row.claim.get("unit_state"), row.claim.get("unit_raw")
    assert unit_read() == (fields.READ, "Kilo-Joule je Kopf")
    # the plan's word for its own year, split by a line end
    named = [{"axis": "year", "year": 2022, "state": "base"}]
    broken = "Im Basis- jahr sank der Verbrauch."

    def year_read():
        return pipeline.named_year(SLOTS["year"], 2022, "Basisjahr", broken,
                                   named)
    assert year_read() == named[0]
    # the failures by construction: with the rule off both stand as they
    # are or not at all
    with rules.overlaid(answer_leaves_out="nothing"):
        assert unit_read()[0] != fields.READ
        assert year_read() is None


def test_a_longer_entry_at_the_place_of_a_wording_still_wins():
    slot = choice("MWh", "MWh/a")
    # the wording stands in the quote as it is, under the longer entry
    assert not pipeline.answer_in_quote(slot, "MWh", "MWh", "450 MWh/a")
    assert pipeline.answer_in_quote(slot, "MWh", "MWh", "450 MWh")
    # and a wording that leaves something out of the quote is looked for
    # as the quote prints it, under the longer entry as well
    assert not pipeline.answer_in_quote(slot, "MWh", "M-Wh", "450 MWh/a")
    assert pipeline.answer_in_quote(slot, "MWh", "M-Wh", "450 MWh")


# -- 3: the line's wording beside a value that left something out --------------

def authors_read(line: str, *words) -> list:
    """The claims of the authors a model names in *line*, each by its
    words."""
    page = Source("section", 1, "A study of islands\n" + line,
                  {"document_id": 7, "page": 1})

    def docfield(payload, noted):
        shown = list(payload.get("title_page") or []) + [
            one for block in (payload.get("passages") or {}).values()
            for one in block["lines"]]
        at = next((one.split(" ", 1)[0] for one in shown
                   if line[:12] in one), None)
        if at is None:
            return {"found": []}
        return {"found": [{"at": at, "words": one} for one in words]}
    reads = reader_of(Model(docfield=docfield), spec=SCENARIOS)(
        plan_of(page), [AUTHOR])
    return [claim for read in reads for claim in read.claims]


def test_a_value_that_left_something_out_carries_the_lines_wording():
    line = "Jane Doe*,1, John Smi- th2 and Tom Kober"
    claims = {claim["value"]: claim for claim in authors_read(
        line, "Jane Doe", "John Smith", "Tom Kober")}
    assert set(claims) == {"Jane Doe", "John Smith", "Tom Kober"}
    assert claims["John Smith"]["value_raw"] == "John Smi- th"
    # the failure by construction: a value the line prints as it is has no
    # second wording, whatever marks stand right at it
    assert "value_raw" not in claims["Jane Doe"]
    assert "value_raw" not in claims["Tom Kober"]
    assert all(line in claim["quote"] for claim in claims.values())
    # an invented name is no value of the line
    assert not authors_read(line, "Jane Roe")


# -- 4: the example of a field -------------------------------------------------

def test_the_example_of_a_field_is_its_own_part_where_the_rule_is_on():
    with rules.overlaid(field_example=True):
        author = shows._field_example(None, AUTHOR, {})
        sector = shows._field_example(None, SECTOR, {})
    assert author["line"] == AUTHOR.example["source"]
    assert author["values"] == [one["value"]
                                for one in AUTHOR.example["tuples"]]
    assert all(isinstance(one, dict) and set(one) == {"words", "entry_name"}
               for one in sector["values"])
    # the failure by construction: the rule off, the standard
    assert shows._field_example(None, AUTHOR, {}) is shows.OMIT
    with rules.overlaid(field_example=False):
        assert shows._field_example(None, SECTOR, {}) is shows.OMIT
    # the field itself is its name and its meaning, with the rule on too
    with rules.overlaid(field_example=True):
        assert set(addressed.field_shown(AUTHOR, True)) == {"name", "means"}


@pytest.mark.parametrize("profile_name", ["scenarios", "kwp"])
def test_only_a_request_that_carries_an_example_is_told_what_it_is(
        profile_name):
    parts = thread.cut(prompts.load("extraction/docfield",
                                    load_profile(profile_name)))
    told = parts.system(["field", "example"]).text
    assert '"example"' in told and '"entry_name"' in told
    # the failure by construction: a request that carries none is told of
    # none
    assert '"example"' not in parts.system(["field"]).text


def test_the_scenario_profile_shows_it_with_the_fields_asked_once():
    from docpipe.extraction import flow

    def step(node, ident):
        if isinstance(node, dict):
            if node.get("id") == ident:
                return node
            node = list(node.values())
        if isinstance(node, list):
            for one in node:
                found = step(one, ident)
                if found is not None:
                    return found
        return None
    drawn = flow.load(load_profile("scenarios")).tree
    assert step(drawn, "document_fields")["rules"]["field_example"] is True
    # the profile it extends leaves it off
    assert "field_example" not in step(
        flow.load(load_profile("kwp")).tree, "document_fields")["rules"]
