"""Stage 4 applies a correction where its quote stands in what the model was
shown (owner request 2026-11-28, on the refusals of the scenarios run of
2026-11-27: "Da mit Leerzeichen und Bindestrich. Das kann man doch sicherlich
besser machen!!").

Promises, each with a case that breaks it by construction:

1. A quote stands in its section as it reads: whitespace, a word broken at
   the end of a line (with its line break, one letter off, a soft hyphen) and
   the characters the rule same_characters makes one (a curly quote mark) do
   not part it from its text; a letter does, whitespace between two digits
   does, and a quote that reads the same in two places is refused as
   ambiguous.
2. The handle of a section stands first in the request, before its text, as
   the prompt shows a section.
3. A correction that names another section of the window than the one whose
   text it quotes is applied where it quotes, where that is one place; one
   that stands in two other sections is applied nowhere.
4. A correction that quotes a title or a caption, which the reply gives in
   fields of its own, is no correction of the text and no refusal.
5. A correction that quotes only the section before the window stays refused,
   and the log says that section is shown for reading only.
"""
import logging

from docpipe import rules
from docpipe.refinement import corrections, refine


def one(original, find, replace):
    return corrections.apply_corrections(original,
                                         [{"find": find, "replace": replace}])


# -- 1. as it reads ---------------------------------------------------------------

def test_a_word_quoted_with_its_line_break_is_found_in_its_text():
    text, report = one("the environ- mental impact", "environ-\nmental",
                       "environmental")
    assert report.ok and text == "the environmental impact"


def test_a_word_broken_one_letter_off_is_found_in_its_text():
    text, report = one("on landscape struc- ture and habitat", "struct- ure",
                       "structure")
    assert report.ok and text == "on landscape structure and habitat"


def test_a_soft_hyphen_and_a_curly_quote_do_not_part_a_quote_from_its_text():
    text, report = one("to gradu­ ally reduce", "gradually reduce",
                       "gradually cut")
    assert report.ok and text == "to gradually cut"
    text, report = one("see O’Neill et al. 2012", "O'Neill et al.",
                       "O'Neill et al.")
    assert report.ok and text == "see O'Neill et al. 2012"


def test_the_characters_that_are_one_are_those_of_the_rule():
    text = "see O’Neill et al. 2012"
    assert corrections.locate(text, "O'Neill et al.") == [(4, 18)]
    with rules.overlaid(same_characters={}):
        assert corrections.locate(text, "O'Neill et al.") == []


def test_a_letter_parts_a_quote_from_the_text():
    text, report = one("on landscape structure", "struktur", "structure")
    assert text == "on landscape structure"
    assert report.rejected == [("struktur",
                                "not found in the section, absent even loosely")]


def test_whitespace_between_two_digits_parts_two_numbers():
    text, report = one("row 11 55 end", "1155", "1,155")
    assert text == "row 11 55 end" and not report.ok
    text, report = one("row 2013. 275 end", "2013.275", "2013.")
    assert report.ok and text == "row 2013. end"


def test_a_quote_that_reads_the_same_in_two_places_is_ambiguous():
    text, report = one("effi- ciency and efficiency", "effi-\nciency",
                       "efficiency")
    assert text == "effi- ciency and efficiency"
    assert report.rejected == [("effi-\nciency", "ambiguous, 2 occurrences")]


def test_a_quote_as_it_is_written_is_found_as_before():
    text, report = one("a b  c", "b  c", "b c")
    assert report.ok and text == "a b c"
    assert corrections.locate("x environ- mental y", "environ-\nmental") \
        == [(2, 17)]


# -- 2. the handle first --------------------------------------------------------------

def test_the_index_of_a_section_stands_before_its_text():
    window = [{"title": "A", "content": "a", "tables": [], "figures": []},
              {"index": 7, "title": "B", "content": "b", "tables": [],
               "figures": []}]
    with rules.overlaid(refine_return_corrections=True):
        shown = refine._stripped(window)
    assert [list(sec)[0] for sec in shown] == ["index", "index"]
    assert [sec["index"] for sec in shown] == [0, 1]


# -- 3. the window -------------------------------------------------------------------

def window_of(*texts):
    return [{"title": f"S{i}", "content": text, "tables": [], "figures": []}
            for i, text in enumerate(texts)]


def test_a_correction_naming_another_section_is_applied_where_it_quotes():
    window = window_of("alpha text", "the MES- SAGE model")
    reply = [{"index": 0, "corrections": [{"find": "MES- SAGE",
                                            "replace": "MESSAGE"}]}]
    built = refine._materialise_corrections(reply, window)
    assert [s["content"] for s in built] == ["alpha text", "the MESSAGE model"]


def test_a_quote_in_two_other_sections_is_applied_nowhere(caplog):
    window = window_of("alpha text", "the MES- SAGE model", "MES- SAGE again")
    reply = [{"index": 0, "corrections": [{"find": "MES- SAGE",
                                            "replace": "MESSAGE"}]}]
    with caplog.at_level(logging.WARNING):
        built = refine._materialise_corrections(reply, window)
    assert [s["content"] for s in built] == [
        "alpha text", "the MES- SAGE model", "MES- SAGE again"]
    assert "absent even loosely" in caplog.text


# -- 4. titles and captions ------------------------------------------------------------

def test_a_correction_quoting_a_title_is_no_refusal(caplog):
    window = [{"title": "11.3.1.2 \nFinal Energy Demand",
               "content": "Demand grows.", "tables": [],
               "figures": [{"id": "p2_img0", "caption": "Fig. 2 Demand"}]}]
    reply = [{"index": 0, "title": "Final Energy Demand",
              "captions": {"p2_img0": "Demand"},
              "corrections": [
                  {"find": "11.3.1.2\nFinal Energy Demand",
                   "replace": "Final Energy Demand"},
                  {"find": "Fig. 2 Demand", "replace": "Demand"}]}]
    with caplog.at_level(logging.INFO):
        built = refine._materialise_corrections(reply, window)
    assert built[0]["content"] == "Demand grows."
    assert built[0]["title"] == "Final Energy Demand"
    assert "refused" not in caplog.text
    assert "2 correction(s) quote a title or a caption" in caplog.text


# -- 5. the section before ----------------------------------------------------------------

def test_a_quote_of_the_section_before_stays_refused(caplog):
    window = window_of("alpha text")
    before = {"title": "Before", "content": "the MERGE- ETL model"}
    reply = [{"index": 0, "corrections": [{"find": "MERGE- ETL",
                                            "replace": "MERGE-ETL"}]}]
    with caplog.at_level(logging.WARNING):
        built = refine._materialise_corrections(reply, window, before)
    assert built[0]["content"] == "alpha text"
    assert "shown for reading only" in caplog.text
    # the same quote without the section before is refused as not found
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        refine._materialise_corrections(reply, window)
    assert "absent even loosely" in caplog.text
