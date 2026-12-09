"""What the graph does with different numbers on one identity."""
from types import SimpleNamespace

import pytest

from docpipe.extraction import bricks, graphblocks, graphkit, readings
from docpipe.extraction.graph import Writer, load_drawing
from docpipe.graphfile import load as load_graph_file
from docpipe.profile import load_profile

PROFILE = load_profile("kwp")
DRAWING = load_drawing(PROFILE)
RULES = load_graph_file(PROFILE).rules
VALUE = DRAWING.box["value"]
# The graph's own folding of a name and the stand-in of a document that
# mints the coordinates themselves, as the parts of the address see them.
DOC = SimpleNamespace(
    writer=SimpleNamespace(drawing=DRAWING, call=Writer(
        DRAWING, spec=None, rules={},
        bricks=bricks.registry(PROFILE)).call),
    address_of_answer=lambda box, answer: "part",
    prefixes=DRAWING.prefixes,
    fold=lambda text: graphkit.normalise(str(text), DRAWING.legal_forms),
    mint=lambda folder, key, name: name)


def row(value, subject=None, quote=None, passage=None):
    found = {"quantity": "OEO_00050016", "year": 2045, "value": value,
             "value_target": float(value), "subject": subject,
             "quote": quote or f"| Zeile | {value} |", "scenario": "target",
             "tier": "text_located", "flags": []}
    if passage:
        found["provenance"] = {"owner_kind": passage[0], "owner_id": passage[1]}
    return found


def address(one, label=""):
    """The coordinates the drawing's address of a number is made of
    (its parts, `graphblocks.parts_name`), joined as the writer joins them."""
    return "|".join(graphblocks.parts_name(DOC, VALUE, VALUE["address"]["from"],
                                           None, one, label))


def settled(rows, keep_open=True):
    return readings.settle(
        address(rows[0]), rows, address, fold=DOC.fold,
        wording=tuple(VALUE["settle"]["wording"]),
        tolerance=float(RULES["rounding_tolerance"]),
        order=RULES["settle_order"],
        corroborate=RULES["corroborated_by_place"], keep_open=keep_open)


def test_the_subject_of_a_number_splits_two_rows_into_two_nodes():
    kept, _lost, marks = settled([row(53, "Bis 1918"), row(41, "Unbekannt")])
    assert sorted(r["value"] for r in kept.values()) == [41, 53]
    assert sorted(m["named"] for m in marks.values()) == ["Bis 1918", "Unbekannt"]


def test_one_number_on_two_subjects_is_one_node():
    kept, _lost, _marks = settled([row(53, "Bis 1918"), row(53, "bis 1918")])
    assert len(kept) == 1


def test_a_number_a_second_passage_prints_is_confirmed():
    # A table row beside a sentence, or beside another table: two places
    # (owner decision 2026-11-05).
    for second in (("section", 7), ("table", 9)):
        _kept, _lost, marks = settled([
            row(53, quote="| Zeile | 53 |", passage=("table", 8)),
            row(53, quote="Es sind 53 Gebäude.", passage=second)])
        assert next(iter(marks.values())).get("corroborated") is True


def test_one_passage_read_twice_confirms_nothing():
    # One place, whatever the extent of its quotes: a sentence and a clause
    # of it.
    _kept, lost, marks = settled([
        row(53, quote="Im Jahr 2045 sind es 53 Gebäude.", passage=("section", 7)),
        row(53, quote="sind es 53 Gebäude", passage=("section", 7))])
    assert not any(mark.get("corroborated") for mark in marks.values())
    assert lost["duplicate"] == 1


def test_what_still_disagrees_stays_marked_in_the_full_graph():
    kept, lost, marks = settled([row(100), row(40)])
    assert sorted(r["value"] for r in kept.values()) == [40, 100]
    assert all(m == {"conflict": True} for m in marks.values())
    assert lost["conflict:open"] == 2
    assert not lost["conflict"]


def test_what_still_disagrees_stays_out_of_the_strict_graph():
    kept, lost, _marks = settled([row(100), row(40)], keep_open=False)
    assert kept == {}
    assert lost["conflict"] == 2


def test_two_numbers_of_one_quote_stay_two_nodes():
    kept, _lost, _marks = settled([row(100, quote="| Zeile | 100 | 40 |"),
                                   row(40, quote="| Zeile | 100 | 40 |")])
    assert len(kept) == 2


@pytest.mark.parametrize("values, resolved", [((1000, 1001), "rounding")])
def test_a_rounded_reading_still_loses_before_anything_stays_open(values,
                                                                  resolved):
    kept, _lost, marks = settled([row(v) for v in values])
    assert len(kept) == 1
    assert next(iter(marks.values())).get("resolved") == resolved
