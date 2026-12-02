"""
A text layer whose words mostly hold a character no working font map gives
is no text layer (owner decision 2026-12-02, "Beides bauen"): Stage 1 drops
the page's text and the model reads the page, as it reads a page without
text; Stage 2 reads nothing from its layer; registration keeps the file. The
grade used to count letters alone, and refused tables of figures as garbage.

The promises, each with a case that breaks it by construction:

1. A word is broken when it holds a control character, the replacement
   character or a (cid:N), and a page is garbled when more than the rule's
   share of its words are. A table of figures, a page of dots and a page with
   a few ligatures without their entry are not garbled; a map shifted by the
   font's glyph numbers, a page of replacement characters and one of (cid:N)
   are.
2. Stage 1 drops the text of a garbled page and marks it, so that it is a
   page without text, which the model is asked to read; a page that reads
   well keeps its blocks and no mark.
3. Stage 2 reads nothing from the layer of a garbled page, and from the layer
   of any other page what lies in the box.
4. The mark survives the pages cache; a cache written before it reads as a
   page that is not garbled.
5. The grade of a file counts its garbled pages and lists a garbled file with
   the scans, and registration keeps it; only a file that cannot be read is
   refused; a file of tables of figures is usable.
"""
import sqlite3

import fitz
import pytest

from docpipe import rules
from docpipe.ingest import pdf_quality
from docpipe.ingest import pipeline as ingest_pipeline
from docpipe.ingest.models import SourceDoc, UnusablePDF
from docpipe.preprocessing import page_text
from docpipe.preprocessing import page_text_without_layer as ptwl
from docpipe.preprocessing.config import broken_word_share, garbled
from docpipe.preprocessing.layout_blocks import layer_reader
from docpipe.preprocessing.models import PageData
from docpipe.store import schema as store_schema


def shifted(text):
    """*text* as a glyph map shifted by the font's glyph numbers gives it:
    every character 29 code points down, a space and a digit a control
    character."""
    return "".join(chr(ord(c) - 29) for c in text)


TABLE = ("City and Borough of Juneau 2021 Cruise Ship Passenger Numbers Large "
         "Ships 2018 2019 2021 April 3,176 3,100 0 -2.4% May 164,249 201,495 0 "
         "22.7% -100.0% June 256,062 285,892 0 11.6% -100.0%")
DOTS = ("Program funding ........ 139 ........ 2,451.7 ........ 12.5 "
        "........ (4.2) ........ 17.0")
PROSE = ("Die Wärmeplanung der Gemeinde zeigt, wie die Wärmeversorgung bis "
         "2045 ohne fossile Brennstoffe gelingen kann und welche Gebiete sich "
         "für ein Wärmenetz eignen.")
LIGATURE = PROSE + " Die Ö�entlichkeit wurde beteiligt."
# A budget page of 1,768 characters, an eighth of them letters: the letter
# count refused a file of two of them as garbled.
BUDGET = ("Department FY 15 Budget Reductions Board Proposed Budget Difference "
          "% Change\n" + "\n".join([
              "Fairfield 1,736,414 $ 1,882,267 $ (62,538) $ 1,819,729 $ "
              "83,314 $ 4.80%",
              "Young 1,952,373 $ 2,128,642 $ (127,512) $ 2,001,130 $ 48,757 "
              "$ 2.50%"] * 12))


# -- 1: broken words and garbled pages ----------------------------------------

def test_figures_dots_and_a_few_lost_ligatures_are_text():
    assert broken_word_share(TABLE) == 0.0 and not garbled(TABLE)
    assert broken_word_share(DOTS) == 0.0 and not garbled(DOTS)
    assert 0 < broken_word_share(LIGATURE) < 0.1 and not garbled(LIGATURE)


def test_a_shifted_map_replacement_characters_and_cids_are_garbled():
    assert garbled(shifted("FINAL ACCOUNTING 2015 Receipts and Disbursements"))
    assert garbled("��� �� ����")
    assert garbled("(cid:12)(cid:7) (cid:3)(cid:44) (cid:9)")
    # a control character is a lost glyph, never a space between two words
    assert broken_word_share("ab\x1ccd ef") == 0.5


def test_the_rules_share_decides():
    half = "eins zwei drei \x03vier \x03fünf \x03sechs"
    assert broken_word_share(half) == 0.5
    assert not garbled(half)                       # more than half, not half
    with rules.overlaid(garbled_word_share=0.4):
        assert garbled(half)
    with rules.overlaid(garbled_word_share=0.0):
        assert garbled(PROSE + " \x03")
    with rules.overlaid(garbled_word_share=1.0):
        assert not garbled("\x03\x04 \x05")
    assert broken_word_share("") == 0.0 and not garbled("  ")


# -- 2: stage 1 ---------------------------------------------------------------

class _Page:
    """What stage 1 asks of a PyMuPDF page: its size and its rawdict, one
    block per line."""

    def __init__(self, *lines):
        self.rect = fitz.Rect(0, 0, 600, 800)
        self.lines = lines

    def get_text(self, kind, flags=0):
        assert kind == "rawdict"
        return {"blocks": [
            {"type": 0, "bbox": (50, 50 + 20 * i, 550, 65 + 20 * i),
             "lines": [{"spans": [{"size": 10.0, "flags": 0, "font": "F",
                                   "chars": [{"c": c} for c in line]}]}]}
            for i, line in enumerate(self.lines)]}


def test_stage_one_drops_the_text_of_a_garbled_page_and_the_model_reads_it(tmp_path):
    page = page_text._extract_page_text(_Page(
        shifted("Receipts and Disbursements of the estate"),
        shifted("Date Source of Receipt Amount 6/18/2015")), 0)
    assert page.blocks == [] and page.text_garbled
    asked = []

    def read(image, number):
        asked.append(number)
        return "Receipts and Disbursements"
    report = ptwl.fill_missing_page_text([page], lambda n: tmp_path / "p.png",
                                         read)
    assert asked == [1] and report["pages_transcribed"] == 1
    assert [b.content for b in page.blocks] == ["Receipts and Disbursements"]


def test_a_page_is_judged_over_every_block_of_its_layer():
    # A font without a map gives U+FFFD for every glyph: its blocks hold no
    # letter or digit and are dropped one by one, and the footer in a working
    # font must not pass for the page's text.
    lost = "�" * 12
    page = page_text._extract_page_text(_Page(
        *[f"{lost} {lost} {lost}"] * 6, "Estate of Kathryn Corinne Kennedy"), 0)
    assert page.blocks == [] and page.text_garbled
    assert ptwl.needs_transcription(page)


def test_a_page_that_reads_well_keeps_its_blocks_and_no_mark():
    page = page_text._extract_page_text(_Page(TABLE, LIGATURE), 0)
    assert len(page.blocks) == 2 and not page.text_garbled
    assert not ptwl.needs_transcription(page)


# -- 3: stage 2 ---------------------------------------------------------------

class _Layer:
    def get_text(self, kind, clip=None):
        return "  Title of the page  "


def test_stage_two_reads_nothing_from_the_layer_of_a_garbled_page():
    marked = PageData(page_number=1, width_pt=600.0, height_pt=800.0,
                      text_garbled=True)
    assert layer_reader(marked, _Layer())([0, 0, 10, 10]) == ""
    readable = PageData(page_number=1, width_pt=600.0, height_pt=800.0)
    assert layer_reader(readable, _Layer())([0, 0, 10, 10]) == "Title of the page"


# -- 4: the pages cache -------------------------------------------------------

def test_the_mark_survives_the_cache_and_an_older_cache_is_unmarked():
    page = PageData(page_number=3, width_pt=600.0, height_pt=800.0,
                    text_garbled=True)
    assert PageData.from_dict(page.to_dict()).text_garbled
    older = {"page_number": 3, "width_pt": 600.0, "height_pt": 800.0,
             "blocks": []}
    assert not PageData.from_dict(older).text_garbled
    assert "text_garbled" not in PageData(3, 600.0, 800.0).to_dict()


# -- 5: the grade and the registration ----------------------------------------

def _sampled(monkeypatch, *texts):
    monkeypatch.setattr(pdf_quality, "_sampled_texts",
                        lambda path, limit: (len(texts), list(texts)))


def test_a_file_of_tables_of_figures_is_usable(monkeypatch):
    assert sum(c.isalpha() for c in BUDGET) / len(BUDGET) < 0.2
    _sampled(monkeypatch, BUDGET, BUDGET)
    assert pdf_quality.check("any.pdf") == (True, "")
    _sampled(monkeypatch, TABLE, DOTS)
    assert pdf_quality.check("any.pdf") == (True, "")


def test_a_garbled_file_is_counted_and_listed_with_the_scans(monkeypatch):
    _sampled(monkeypatch, TABLE, shifted(PROSE), "")
    m = pdf_quality.inspect("any.pdf")
    assert (m["sampled"], m["empty"], m["garbled"]) == (3, 1, 1)
    usable, reason = pdf_quality.check("any.pdf")
    assert not usable and pdf_quality.is_missing_text_layer(reason)
    assert reason.startswith(pdf_quality.GARBLED)
    _sampled(monkeypatch, "", "", "")
    usable, reason = pdf_quality.check("any.pdf")
    assert reason.startswith(pdf_quality.NO_TEXT)
    assert pdf_quality.is_missing_text_layer(reason)
    assert not pdf_quality.is_missing_text_layer("UNREADABLE: no pages")


def test_registration_keeps_a_garbled_file_and_refuses_an_unreadable_one(
        tmp_path, monkeypatch):
    doc = fitz.open()
    doc.new_page()
    doc.save(tmp_path / "plan.pdf")
    doc.close()
    (tmp_path / "broken.pdf").write_bytes(b"%PDF-")
    verdicts = {"plan.pdf": (False, f"{pdf_quality.GARBLED}: 1/1 sampled pages"),
                "broken.pdf": (False, "UNREADABLE: cannot open")}
    monkeypatch.setattr(pdf_quality, "check", lambda path: verdicts[path.name])
    scans: dict = {}
    with sqlite3.connect(tmp_path / "corpus.db") as conn:
        store_schema.apply(conn)
        assert ingest_pipeline.register(SourceDoc("plan", "plan.pdf"), conn,
                                        tmp_path, scans=scans)
        with pytest.raises(UnusablePDF):
            ingest_pipeline.register(SourceDoc("broken", "broken.pdf"), conn,
                                     tmp_path, scans=scans)
        registered = [row[0] for row in
                      conn.execute("SELECT filename FROM Documents")]
    assert registered == ["plan.pdf"]
    assert scans == {"plan.pdf": verdicts["plan.pdf"][1]}
