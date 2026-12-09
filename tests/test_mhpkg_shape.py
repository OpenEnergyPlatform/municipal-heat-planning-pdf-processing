"""The graph takes its terms from the MHPKG schema the last refresh pulled;
the strict graph holds only what the schema's shapes take."""

import copy
from typing import Optional

import pytest

from profiles.kwp import kg, mhpkg

SCHEMA = {
    "prefixes": {"oeo": "https://openenergyplatform.org/ontology/oeo/"},
    "slots": {"has_part": {"slot_uri": "obo:BFO_0000051"},
              "refers_to_energy_carrier": {"slot_uri": "oeo:OEO_00370001",
                                           "range": "CarrierEnum",
                                           "required": True},
              "refers_to_sector": {"slot_uri": "oeo:OEO_00020519",
                                   "range": "SectorEnum", "required": True},
              "covers_parameter": {"slot_uri": "mhpo:MHPO_00020028"}},
    "classes": {"Plan": {"class_uri": "mhpo:MHPO_00020003",
                         "slots": ["has_part"]},
                "Part": {"class_uri": "mhpo:MHPO_00020007",
                         "slots": ["covers_parameter"],
                         "slot_usage": {"covers_parameter": {"any_of": [
                             {"range": "Use"}, {"range": "Emission"}]}}},
                "Use": {"class_uri": "oeo:OEO_00050016",
                        "slots": ["refers_to_energy_carrier",
                                  "refers_to_sector"]},
                "Emission": {"class_uri": "oeo:OEO_00340065",
                             "slots": ["refers_to_energy_carrier",
                                       "refers_to_sector"],
                             "slot_usage": {"refers_to_energy_carrier": {
                                 "required": False}}}},
    "enums": {"CarrierEnum": {"permissible_values": {
                  "gas": {"meaning": "oeo:OEO_00000292"}}},
              "SectorEnum": {"permissible_values": {
                  "households": {"meaning": "oeo:OEO_00000214"}}}},
}
SHAPE = mhpkg.Shape(SCHEMA)


# -- reading the schema ---------------------------------------------------------

def test_a_class_uses_a_slot_as_its_slot_usage_says():
    assert SHAPE.required("Use") == {"refers_to_energy_carrier",
                                     "refers_to_sector"}
    assert SHAPE.required("Emission") == {"refers_to_sector"}
    assert SHAPE.value_classes("Part", "covers_parameter") == ["Use",
                                                               "Emission"]


def test_a_closed_slot_admits_its_list_and_nothing_else():
    assert SHAPE.admits("Use", "refers_to_energy_carrier", "oeo:OEO_00000292")
    assert not SHAPE.admits("Use", "refers_to_energy_carrier",
                            "oeo:OEO_00000132")
    assert SHAPE.admits("Plan", "has_part", "oeo:anything")   # no enum


def test_terms_the_pin_lacks_are_named_not_refused():
    terms = {"OEO_00370001": {}, "OEO_00050016": {}, "OEO_00340065": {},
             "OEO_00000292": {}, "OEO_00000214": {}, "MHPO_00020003": {},
             "MHPO_00020007": {}}
    assert mhpkg.missing_terms(SHAPE, terms) == ["mhpo:MHPO_00020028",
                                                 "oeo:OEO_00020519"]


# -- the graph the profile writes -------------------------------------------------

from types import SimpleNamespace   # noqa: E402



TOTAL = kg.totals(kg.drawing(), "value")
TABLE = kg._box("part").get("table") or {}


def row(**over):
    return {"parameter": "energy_consumption", "quantity": "OEO_00050016",
            "scenario": "target", "spatial_scope": "municipality",
            "carrier": "OEO_00000292", "sector": "OEO_00000214",
            "year": 2030, "aggregation": "OEO_00140070",
            "value_target": 241.0, **over}


def test_the_graph_writes_the_schema_s_predicates():
    """The drawing's arrows and boxes carry the schema's slots and
    classes."""
    assert kg._arrow("carrier", "value")["property"] \
        == kg.SHAPE.slot("refers_to_energy_carrier")
    assert kg._arrow("part", "value")["property"] \
        == kg.SHAPE.slot("covers_parameter")
    assert kg._box("plan")["class"] == kg.SHAPE.cls("MunicipalHeatPlan")


def test_a_total_sector_is_the_schema_s_parent_and_a_total_carrier_none():
    assert kg.written(row(sector="out:total"), "sector", TOTAL) \
        == "OEO_00000128"
    assert kg.written(row(carrier="out:total"), "carrier", TOTAL) is None
    assert kg.written(row(), "carrier", TOTAL) == "OEO_00000292"


def identity(one: dict, raw: Optional[dict] = None) -> str:
    """The coordinates a value's address is minted from (the parts of the
    drawing's address of a number, of *raw* where given), with a document
    that mints the coordinates themselves."""
    from docpipe.extraction import bricks, graphblocks
    from docpipe.extraction.graph import Drawing, Writer
    from docpipe.profile import load_profile
    drawing = Drawing(raw or kg.drawing())
    writer = Writer(drawing, spec=None, rules={},
                    bricks=bricks.registry(load_profile("kwp")))
    doc = SimpleNamespace(
        writer=SimpleNamespace(drawing=drawing, call=writer.call),
        address_of_answer=lambda box, answer: "plan",
        prefixes=drawing.prefixes, fold=str,
        mint=lambda folder, key, name: name)
    box = drawing.box["value"]
    return "|".join(graphblocks.parts_name(doc, box, box["address"]["from"],
                                           None, one))


def test_a_value_without_technology_keeps_its_iri():
    plain = identity(row())
    assert identity(row(technology=None)) == plain
    assert identity(row(technology="OEO_00020486")) != plain
    assert identity(row(technology="out:total")) == plain


def test_a_share_has_no_aggregation_field_in_its_identity():
    share = row(parameter="share", quantity="OEO_00140127",
                aggregation=None)
    assert identity(share) == "|".join([
        "plan", kg.OEO + "OEO_00020423", kg.OEO + "OEO_00000292",
        kg.OEO + "OEO_00000214", "2030", "", ""])


def indicator(one: dict, raw: Optional[dict] = None) -> str:
    """The class a value's address is minted from."""
    return identity(one, raw).split("|")[1]


SHARE = {"parameter": "share", "aggregation": None}


@pytest.mark.parametrize("over, minted", [
    (dict(SHARE, quantity="OEO_00140127"), "OEO_00020423"),
    (dict(SHARE, quantity="OEO_00020255"), "OEO_00020423"),
    ({"parameter": "emission", "quantity": "OEO_00340066"}, "OEO_00340065"),
    ({}, "OEO_00050016"),
    # No value class of the schema: a share outside the target scenario, a
    # potential, a value of the trend scenario.
    (dict(SHARE, quantity="OEO_00140127", scenario="status_quo"),
     "OEO_00140127"),
    ({"quantity": "OEO_00140056"}, "OEO_00140056"),
    ({"parameter": "emission", "quantity": "OEO_00340066",
      "scenario": "trend"}, "OEO_00340066"),
])
def test_a_value_is_minted_with_the_value_class_the_schema_gives_it(
        over, minted):
    """The class field of a value's address is the value class the MHPKG
    schema gives it in its part, as the schema's mint_slice.py mints it
    (owner decision 2026-12-09); where it gives none, the class read."""
    assert indicator(row(**over)) == kg.OEO + minted


def test_without_its_block_the_address_takes_the_class_read():
    raw = copy.deepcopy(kg.drawing())
    box = next(one for one in raw["boxes"] if one["id"] == "value")
    for part in box["address"]["from"]:
        if isinstance(part, dict):
            part.pop("turn", None)
    share = row(**SHARE, quantity="OEO_00140127")
    assert indicator(share, raw) == kg.OEO + "OEO_00140127"
    assert indicator(share) == kg.OEO + "OEO_00020423"


def test_the_strict_graph_takes_what_the_schema_s_lists_hold():
    assert kg.strict_refusal(row(), TABLE, TOTAL) is None


@pytest.mark.parametrize("over, why", [
    ({"carrier": "OEO_00000132"}, "off_list:refers_to_energy_carrier"),
    ({"sector": "OEO_00000405"}, "off_list:refers_to_sector"),
    ({"carrier": "out:total"}, "missing:refers_to_energy_carrier"),
    ({"scenario": "trend"}, "class"),
    ({"spatial_scope": "sub_area"}, "area"),
    ({"quantity": "OEO_00050018"}, "class"),
    ({"year": 2023}, "out_of_range:has_scenario_year_value"),
])
def test_the_strict_graph_leaves_out_what_its_shapes_refuse(over, why):
    assert kg.strict_refusal(row(**over), TABLE, TOTAL) == why


def test_a_target_value_is_for_2024_or_later_an_inventory_value_any_year():
    """The context shape TargetScenarioLooksForward bounds the year of a
    value inside a target scenario (owner decision 2026-12-09: out of the
    strict graph only); the inventory analysis is bounded by none."""
    assert kg.strict_refusal(row(year=2024), TABLE, TOTAL) is None
    assert kg.strict_refusal(row(year=2020, scenario="status_quo"), TABLE,
                             TOTAL) is None
    # A property the graph does not write is no business of the reading.
    assert kg.out_of_bounds(row(year=2020), "TargetScenario", {}) is None
    assert kg.out_of_bounds(row(year=2020), "TargetScenario",
                            kg.slot_keys(kg.drawing(), "value")) \
        == "out_of_range:has_scenario_year_value"


def test_the_bound_is_the_one_the_context_shapes_set(tmp_path):
    moved = tmp_path / "context.ttl"
    moved.write_text(mhpkg.CONTEXT_PATH.read_text(encoding="utf-8").replace(
        "sh:minInclusive 2024", "sh:minInclusive 2030"), encoding="utf-8")
    target = kg.SHAPE.iri(kg.SHAPE.cls("TargetScenario"))
    year = kg.SHAPE.iri(kg.SHAPE.slot("has_scenario_year_value"))
    assert [(steps[-1], bound, limit) for steps, bound, limit
            in mhpkg.bounds(target)] == [(year, "minInclusive", 2024)]
    assert [(steps[-1], bound, limit) for steps, bound, limit
            in mhpkg.bounds(target, moved)] == [(year, "minInclusive", 2030)]


def test_an_emission_needs_no_carrier_in_the_strict_graph():
    emission = row(parameter="emission", quantity="OEO_00340066",
                   carrier=None, sector=None)
    assert kg.schema_class_of(emission, TABLE) \
        == "GreenhouseGasEmissionValue"
    assert kg.strict_refusal(emission, TABLE, TOTAL) is None


# -- an optional coordinate is read where the value stands ---------------------------


