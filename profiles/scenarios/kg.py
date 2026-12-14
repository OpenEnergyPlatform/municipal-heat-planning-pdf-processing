"""
kg.py: The bricks only the scenarios profile's graph needs.

How the harvest of a publication becomes the OEKG graph is the drawing in
graph.json beside this file (`map`), written by the core's program
(`docpipe/extraction/graph.py`). Here are the pieces of it that only this
profile has: which scenarios a row names, the short name of a scenario, the
regions a region answer stands for, the names of the nodes the graph points
at without making them, the cross-check against the crawl, and `study`, the
same decisions as plain data for the OEKG API body (`oekg_api.py`).

The passages of every value are Turtle comments above the triple by default
(the shapes are sh:closed); the rule `evidence_as` of graph.json writes one
`oekgprov:ExtractionEvidence` node per value instead, linked with
`oekgprov:hasEvidence`, knowingly ahead of the shapes.

Author: Felix Vossel
"""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

from docpipe import graphfile, shared
from docpipe.extraction import fields as field_kit
from docpipe.extraction.addressed import SEVERAL, THIS_PUBLICATION
from docpipe.extraction.bricks import in_graph
from docpipe.extraction.graphkit import NOT_IN_GRAPH
from docpipe.extraction.readings import in_order
from docpipe.extraction.spec import expanded
from docpipe.extraction.shapemodel import Model, SchemaError, \
    snapshot_ancestors

log = logging.getLogger(__name__)

OEO_BASE = "https://openenergyplatform.org/ontology/oeo/"

# Where the names of the nodes this graph points at without making them
# are, as the last refresh wrote them (vocabulary.py).
REGION_NAMES_PATH = Path(__file__).with_name("region_names.json")
SNAPSHOT_PATH = Path(__file__).with_name("vocabulary.json")

# A chosen group of countries: the world, a region of the IAM models, of the
# UN or of the World Bank (vocabulary.aggregates). The OEKG holds countries
# only.
AGGREGATE = "aggregate:"

# The two entries a region answer takes where the list holds no class for
# the region the document names (`beside` of scenario_region in the spec): a
# group none of the groups carries, and any other region. Such a region is
# its own study region node, named as the document prints it (owner
# decision 2026-11-07).
UNLISTED_REGION = ("out:multiregion", "out:other")
# The value of the graph rule `region_outside_list` that makes such a region
# a node only where the model said its words name a place.
NAMED_PLACE = "named_place"


def node_names(regions: Path = REGION_NAMES_PATH,
               snapshot: Path = SNAPSHOT_PATH) -> dict:
    """{IRI: name} of every node this graph may point at without making
    it: a region by the English short name LCC gives it, an OEO term by its
    label in the release the snapshot is pinned to. A file no refresh has
    written names nothing."""
    names: dict = {}
    if regions.is_file():
        names.update(json.loads(regions.read_text(encoding="utf-8")))
    if snapshot.is_file():
        terms = json.loads(snapshot.read_text(encoding="utf-8")).get(
            "terms") or {}
        names.update({OEO_BASE + key: term["label"]
                      for key, term in terms.items()
                      if key.startswith("OEO_") and term.get("label")})
    return names


def default_model():
    """The OEKG shapes of the last refresh, or SchemaError without one."""
    from profiles.scenarios import vocabulary
    paths = [path for path in vocabulary.shapes() if path.is_file()]
    if not paths:
        raise SchemaError("no OEKG shapes from a refresh: python -m "
                          "profiles.scenarios.vocabulary --refresh")
    return Model.load(paths, ancestors=snapshot_ancestors(
        vocabulary.load(), OEO_BASE))


def _built_model():
    try:
        return default_model()
    except SchemaError:
        return None


# Built once, whole before any thread sees it (None: no shapes from a refresh).
_MODEL = shared.Once(_built_model, "the OEKG shapes model")


def has_property(klass: str, prop: str) -> Optional[bool]:
    """Whether the OEKG shapes give the class (a curie) the property (a
    curie); None where no shape targets the class, or there are no shapes
    from a refresh."""
    prefixes = graphfile.get_map("scenarios").get("prefixes") or {}

    def full(name: str) -> str:
        prefix, _, local = str(name).partition(":")
        return prefixes.get(prefix, prefix + ":") + local

    model = _MODEL.get()
    if model is None or model.shaped(full(klass)) is None:
        return None
    return model.has(full(klass), full(prop))


def context(db_path=None) -> dict:
    """What the bricks of this profile share while a graph is written: the
    groups of countries a region answer may name and the names of the nodes
    the graph points at."""
    from profiles.scenarios.extraction import aggregates
    return {"groups": aggregates(), "names": node_names()}


def printed_region(row: dict, where: Optional[str] = None) -> Optional[str]:
    """The name of a study region the list did not carry, as the row's
    document prints it (`value_raw`); None for any other row, and for one
    whose words the model did not say name a place (`value_place`, the
    step `region_place` of the flow) where the graph rule
    `region_outside_list` asks for that (owner decision 2026-11-25).
    *where* is that rule's value, read from the graph file where it is not
    given."""
    raw = str(row.get("value_raw") or "").strip()
    if row.get("value_uri") not in UNLISTED_REGION or not raw:
        return None
    if where is None:
        where = graphfile.get("region_outside_list", "scenarios")
    if where == NAMED_PLACE and row.get("value_place") is not True:
        return None
    return raw


def own_region_addresses(name) -> set:
    """The addresses this graph gives a study region the list does not
    carry, formed from the name the document prints for it as the blocks
    `region` of the drawing form them: the graph's base, the folder and the
    key of the block's setting `unlisted` (the preset's where the drawing
    names none), the name folded as the graph folds a name
    (`graph.Document.fold` and `mint`). What a refresh knows this graph's
    own earlier writing in the OEKG by (`vocabulary.own_region`)."""
    from docpipe.extraction import graphkit
    drawn = graphfile.get_map("scenarios")
    base = graphfile.get("base", "scenarios") or ""
    folded = graphkit.normalise(str(name), drawn.get("legal_forms") or "")
    places = [(arrow["brick"].get("settings") or {}).get("unlisted") or {}
              for arrow in drawn.get("arrows") or ()
              if isinstance(arrow.get("brick"), dict)
              and arrow["brick"].get("preset") == "region"]
    if not places:
        places = [one["block"]["settings"]["unlisted"] for one in PRESETS
                  if one["name"] == "region"]
    out = set()
    for place in places:
        folder = place.get("folder", "region")
        out.add((f"{base}{folder}/" if folder else base) + graphkit.mint_uuid(
            graphkit.base_namespace(base), place.get("key", "studyregion"),
            folded))
    return out


def region_members(value, groups: dict) -> list:
    """The OEKG regions a region answer stands for: a country is itself, a
    group its members, an out: entry none."""
    if str(value or "").startswith(AGGREGATE):
        return list((groups.get(value) or {}).get("members") or ())
    return [value] if in_graph(value) else []


def _squeeze(text) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").casefold())


def _quoted(name, quote) -> bool:
    """Does the passage a name was read from contain it?"""
    if quote is None:
        # Nothing to check against: the verifier guarantees a quote on
        # every tuple that reaches here, and a check that cannot run must
        # not reject.
        return True
    return _squeeze(name) in _squeeze(quote)


# The field whose values are the names of a publication's scenarios.
NAME_FIELD = "scenario_label"


def _key(name) -> str:
    """A name as the graph folds it into the key of its node
    (`graph.Document.fold`): two names of one node compare equal by it."""
    from docpipe.extraction import graphkit
    drawn = graphfile.get_map("scenarios")
    return graphkit.normalise(str(name or ""), drawn.get("legal_forms") or "")


def _this_publication(spec) -> set:
    """How a row says that its value is this publication's: the key of
    that entry of the work of a name, and its label in *spec* (a row holds
    the label while its document is read, the key once it is written)."""
    out = {THIS_PUBLICATION}
    parameter = getattr(spec, "by_uri", {}).get(NAME_FIELD) \
        if spec is not None else None
    for slot in field_kit.axis_slots(parameter) if parameter is not None \
            else ():
        out |= {option.label for option in slot.options
                if option.uri == THIS_PUBLICATION}
    return out


def own_scenarios(rows, spec=None, name_in_quote: bool = True) -> set:
    """The scenarios of this publication among *rows*, each by its name
    (`_key`): what a row of the field of names names (`scenario_names`)
    whose work was read, or settled by rule, as this publication.

    Owner decision 2026-12-14, on the scenario harvest m9: the
    publication's list of scenarios holds the scenarios of the works it
    compares too, each under its work, and the graph made a scenario of
    every entry. Of its 2,185 scenarios 70 went by
    names the run itself had read as another work's alone, such as "Modern
    Jazz" of the World Energy Scenarios 2016 in a chapter that presents
    "Symphony 1.5C". The graph keeps this publication (owner decision
    2026-11-08)."""
    mine = _this_publication(spec)
    out: set = set()
    for row in rows or ():
        if row.get("parameter") != NAME_FIELD \
                or row.get("work") not in mine \
                or row.get("work_state") not in (field_kit.READ,
                                                 field_kit.DERIVED):
            continue
        out |= {_key(name) for name in scenario_names(row, name_in_quote)}
    return out


def own_in(doc, name_in_quote: bool = True) -> set:
    """`own_scenarios` of the document the graph writes (*doc*, a
    `graph.Document`), worked out once for it."""
    held = getattr(doc, "_own_scenarios", None)
    if held is None or held[0] != name_in_quote:
        held = (name_in_quote, own_scenarios(
            doc.by_field.get(NAME_FIELD) or (), doc.spec, name_in_quote))
        doc._own_scenarios = held
    return held[1]


def scenario_names(row: dict, name_in_quote: bool = True,
                   own: Optional[set] = None) -> list:
    """The names of the scenarios a row belongs to.

    A scenario_label row names one by its value, any other row by its
    `scenario` coordinate, both as the publication prints them. Which entry
    of the publication's list of scenarios a name is was asked while it was
    read (`value_means`, `scenario_means`, owner decisions 2026-11-08): a
    name means the entry it is, the words of a group of scenarios each
    member, and words found to name no scenario (an empty list) none (owner
    decision 2026-11-09). With *name_in_quote* a name the publication's
    passage does not print names nothing. With *own* (`own_scenarios`) only
    the scenarios of this publication are named: an entry no name read as
    this publication's own names is no scenario of it.
    """
    names = _scenario_names(row, name_in_quote)
    if own is None:
        return names
    return [name for name in names if _key(name) in own]


def _scenario_names(row: dict, name_in_quote: bool) -> list:
    if row.get("parameter") == NAME_FIELD:
        name, quote, means = (row.get("value"), row.get("quote"),
                              row.get("value_means"))
    else:
        name, quote, means = (row.get("scenario"),
                              row.get("scenario_quote", row.get("quote")),
                              row.get("scenario_means"))
    if name == SEVERAL:
        return list(dict.fromkeys(
            one for one in means if isinstance(one, str) and one.strip())) \
            if isinstance(means, list) else []
    if not isinstance(name, str) or not name.strip() or not in_graph(name) \
            or (name_in_quote and not _quoted(name, quote)):
        return []
    if isinstance(means, list):
        return list(dict.fromkeys(
            one for one in means if isinstance(one, str) and one.strip()))
    return [name.strip()]


def names_settings() -> dict:
    """The settings of the block that names the scenarios in the drawing's
    box of scenarios, as they are now."""
    box = next((box for box in drawing()["boxes"]
                if box["id"] == "scenario"), {})
    return (box.get("names") or {}).get("settings") or {}


def scenarios_of(row: dict, own: Optional[set] = None) -> list:
    """The scenarios a row belongs to, as the drawing's box of scenarios
    names them now (`scenario_names` with the settings of its block): what
    the questions asked once a publication is read go by
    (`choices.py`), so that they speak of the nodes the graph writes.
    *own* are the scenarios of this publication among the document's rows
    (`own_scenarios`), which the block keeps to where its setting
    `own_work_only` is on; None keeps to none."""
    settings = names_settings()
    return scenario_names(
        row, bool(settings.get("name_in_quote", True)),
        own if settings.get("own_work_only", True) else None)


# -- the bundle's name and acronym ---------------------------------------------
#
# Owner decision 2026-11-24, on the OEKG's review of 2026-11-23 (points 1, 2
# and 8): every bundle gets a name and an acronym, as the OEKG names the
# bundles it loads. The name is the study's as the publication prints it,
# else the publication's title. The acronym is the study's as printed where
# no other bundle has it; else that acronym with the first author's family
# name and the year (`CD-LINKS McCollum2018`); where none is printed the
# family name and the year (`Blanco2018`); a letter after it where two
# bundles, or one and a bundle of the OEKG about another publication, would
# still share one (`Paltsev2021a`). The first author is the first of the
# authors the graph takes, the catalogue's order first where a DOI found the
# record (`catalogue_first_fields`).

def publication_key(doc) -> Optional[str]:
    """What names the publication from run to run: its DOI, else its title,
    as the study report's address takes them."""
    for field_ in ("publication_doi", "publication_title"):
        value = doc.chosen(field_)
        if value not in (None, ""):
            return str(value)
    return None


# The words before a family name that belong to it ("van Vuuren", "La
# Rovere"); an acronym writes them in small letters ("laRovere").
PARTICLES = ("van", "von", "der", "den", "de", "del", "della", "di", "da",
             "du", "dos", "das", "do", "la", "le", "ten", "ter", "zu")
_LETTER = re.compile(r"[^\W\d_]")
# letters a front page sets after a name for its affiliations ("Wei a,b")
_AFFILIATION = re.compile(r"[a-z](?:\W+[a-z])*")


def _word(token: str) -> str:
    """A word of a name without the marks a front page sets around it:
    numbers and signs of footnotes and of contact ("Bauer1", "Luderer1,2",
    "Limmeechokchai*,1", "✉")."""
    return re.sub(r"^[\W\d_]+|[\W\d_]+$", "", token)


def _initials(word: str) -> bool:
    """Whether *word* is initials ("H", "EL", "A.C.", "J.-P.")."""
    letters = re.sub(r"[.\-]", "", word)
    return 1 <= len(letters) <= 3 and letters.isalpha() and letters.isupper()


def family_name(name, particles=PARTICLES) -> str:
    """The family name of a person as an acronym writes it: the one word
    before the comma where the name is written "Family, Given", else the
    last word of the name, with the words right before it that belong to it
    in small letters (*particles*, or written small: "Detlef P. van Vuuren"
    -> "vanVuuren", "Emilio Lèbre La Rovere" -> "laRovere"). Left out: the
    other people of a list read as one name ("A & B", "A et al."), the
    marks of footnotes, affiliations and contact around it ("Nico Bauer1 ✉",
    "Yi-Ming Wei a,b"), and initials after it ("Roberts H"). A name printed
    in capitals is written as a name ("JENNIFER MORRIS" -> "Morris"); the
    letters otherwise as written, no space between the words of it."""
    text = unicodedata.normalize("NFC", str(name or ""))
    # A list of people read as one name: its first person.
    text = re.split(r"\s+(?:&|and|und)\s+|;|,?\s+et\.?\s*al\b", text)[0]
    before, comma, after = text.partition(",")
    if comma and len(before.split()) == 1 and _LETTER.search(after) \
            and not _AFFILIATION.fullmatch(after.strip()):
        words = [_word(before)]
    else:
        words = [_word(one) for one in text.split()]
    words = [one for one in words if _LETTER.search(one)]
    while len(words) > 1 and _AFFILIATION.fullmatch(words[-1]):
        words.pop()
    while len(words) > 1 and _initials(words[-1]) \
            and not words[-2].isupper():
        words.pop()
    if not words:
        return ""
    small = {one.casefold() for one in particles or ()}
    start = len(words) - 1
    while start > 0 and words[start - 1].isalpha() and (
            words[start - 1][:1].islower()
            or words[start - 1].casefold() in small):
        start -= 1
    family = words[-1]
    if len(words) > 1 and all(one.isupper() for one in words):
        family = "-".join(part.capitalize() for part in family.split("-"))
    joined = "".join(one.lower() for one in words[start:-1]) + family
    return re.sub(r"[^\w'\-]", "", joined)


def clean_acronym(text) -> str:
    """A printed acronym as the graph writes it: the space a line break
    leaves after a hyphen gone ("CD- LINKS" -> "CD-LINKS"), signs before or
    after it that are no part of a name gone ("#AEO2018" -> "AEO2018"), a
    bracket it opens and closes kept ("Clim2Power (C2P)"), runs of space
    one."""
    found = unicodedata.normalize("NFC", str(text or ""))
    found = re.sub(r"-\s+", "-", found)
    found = re.sub(r"\s+", " ", found).strip()
    core = re.sub(r"^\W+|\W+$", "", found)
    rest = found[found.find(core) + len(core):] if core else ""
    for opening, closing in ("()", "[]"):
        if core.count(opening) > core.count(closing) \
                and rest.startswith(closing):
            core += closing
    return core


def first_author(doc) -> Optional[str]:
    """The first of the authors the graph takes for the publication, in the
    order it takes them in."""
    rows = [row for row in doc.by_field.get("publication_author") or ()
            if isinstance(row.get("value"), str) and row["value"].strip()]
    order = doc.order_of("publication_author")
    if order:
        rows = in_order(rows, doc.front, order)
    return rows[0]["value"] if rows else None


def year_of(doc) -> Optional[str]:
    """The year the publication came out, as the graph takes it."""
    found = re.search(r"\d{4}", str(doc.chosen("publication_date") or ""))
    return found.group(0) if found else None


def publications_of(doc) -> set:
    """What a bundle of the OEKG about the same publication would say of it:
    its DOI, lower case, and its title, folded as `known.py` folds one."""
    from profiles.scenarios import known
    out = set()
    doi = known.bare_doi(doc.chosen("publication_doi"))
    if doi:
        out.add(doi)
    title = doc.chosen("publication_title")
    if title:
        out.add(known.spaced(title).casefold())
    return out


LABEL_FROM = ("study_project_name", "publication_title")
ACRONYM_FROM = "study_acronym"


def bundle_facts(doc, settings: dict) -> dict:
    """What the document's bundle is called, as facts of the document:
    `publication`, which its scenarios' addresses start with (its DOI, else
    its title); `bundle_label`, the value of the first field of the setting
    `label_from` the document gives; `bundle_acronym` and `acronym_made`,
    how it came about (`release_acronyms`)."""
    label_from = settings.get("label_from") or LABEL_FROM
    if isinstance(label_from, str):
        label_from = [label_from]
    label = next((doc.chosen(one) for one in label_from
                  if doc.chosen(one) not in (None, "")), None)
    facts = {"publication": publication_key(doc), "bundle_label": label}
    writer = doc.writer
    if writer.probing:
        return facts
    held = oekg_held(writer)
    if writer.harvest is None:
        # No harvest handed over: the document is the only one it knows of.
        facts.update(release_acronyms(writer, doc, settings, held).get(
            doc.name) or {})
        return facts
    if "acronyms" not in writer.release:
        writer.release["acronyms"] = release_acronyms(writer, doc, settings,
                                                      held)
    facts.update(writer.release["acronyms"].get(doc.name) or {})
    return facts


def oekg_held(writer) -> dict:
    """What the OEKG holds (`known.current`), read once per graph the
    writer writes: it does not change while one graph is written."""
    from profiles.scenarios import known
    if "oekg" not in writer.release:
        writer.release["oekg"] = known.given_table() or known.current()
    return writer.release["oekg"]


def release_acronyms(writer, doc, settings: dict,
                     held: Optional[dict] = None) -> dict:
    """{document: {bundle_acronym, acronym_made}} of every document of the
    harvest the writer was handed that the graph writes, worked out once:
    what a probe of the same drawing writes (`Writer.fresh`) is what the
    graph will hold. Without a harvest, of *doc* alone."""
    if writer.harvest is None:
        entries = [(doc.name, doc)]
    else:
        probe = writer.fresh()
        entries = []
        for name, rows in writer.harvest.items():
            written = probe.write(name, rows)
            if written is not None:
                entries.append((name, written.doc))
    return acronyms_of(entries, settings, held)


def acronyms_of(entries: list, settings: dict,
                held: Optional[dict] = None) -> dict:
    """The acronyms of the bundles of *entries*, [(document, its written
    document)], as the scheme above gives them. *settings*: `acronym_from`,
    the field of the printed acronym; `particles`, the words before a
    family name that belong to it (`family_name`); `shared`, the form of a printed
    acronym another bundle has too; `alone`, the form where none is printed;
    `letters`, the letters that tell the rest apart; `against_oekg`, whether
    a bundle of the OEKG about another publication counts as another
    bundle."""
    from profiles.scenarios import known
    acronym_from = settings.get("acronym_from") or ACRONYM_FROM
    particles = settings.get("particles", PARTICLES)
    shared = settings.get("shared") or "{acronym} {author}{year}"
    alone = settings.get("alone") or "{author}{year}"
    letters = settings.get("letters") or "abcdefghijklmnopqrstuvwxyz"
    against = bool(settings.get("against_oekg", True))

    def taken(acronym, publications) -> bool:
        return against and known.acronym_taken(acronym, publications, held)

    found = {}
    for name, one in entries:
        found[name] = {"printed": clean_acronym(one.chosen(acronym_from)),
                       "author": family_name(first_author(one) or "",
                                             particles),
                       "year": year_of(one),
                       "publications": publications_of(one),
                       "key": publication_key(one) or name}
    uses = Counter(item["printed"].casefold() for item in found.values()
                   if item["printed"])
    out: dict = {}
    for name, item in found.items():
        printed, author, year = item["printed"], item["author"], item["year"]
        alone_there = printed and uses[printed.casefold()] == 1 \
            and not taken(printed, item["publications"])
        if alone_there:
            acronym, made = printed, "printed"
        elif author and year:
            acronym = (shared if printed else alone).format(
                acronym=printed, author=author, year=year)
            made = ("printed, another bundle has it: first author and year "
                    "added" if printed else "first author and year")
        elif printed:
            acronym, made = printed, ("printed, another bundle has it, and "
                                      "no first author or year to add")
        else:
            acronym, made = None, ("none: no acronym printed and no first "
                                   "author or year")
        out[name] = {"bundle_acronym": acronym, "acronym_made": made}
    groups: dict = {}
    for name in sorted(out, key=lambda one: str(found[one]["key"]).casefold()):
        acronym = out[name]["bundle_acronym"]
        if acronym:
            groups.setdefault(acronym.casefold(), []).append(name)
    used = set(groups)
    for names in groups.values():
        acronym = out[names[0]]["bundle_acronym"]
        if len(names) == 1 and not taken(acronym,
                                         found[names[0]]["publications"]):
            continue
        for name in names:
            for letter in letters:
                lettered = f"{acronym}{letter}"
                if lettered.casefold() in used or taken(
                        lettered, found[name]["publications"]):
                    continue
                used.add(lettered.casefold())
                out[name] = {"bundle_acronym": lettered,
                             "acronym_made": out[name]["acronym_made"]
                             + ", a letter against a collision"}
                break
    return out


# -- the nodes the OEKG already holds ---------------------------------------------

def known_node(call) -> Optional[str]:
    """The address of a node of a box of names: the node the OEKG holds
    where it is surely this one (`known.same_node`), else the address made
    of its name, folded, as the box has always made it."""
    from profiles.scenarios import known
    settings = call.settings
    kind = settings.get("kind") or "organisation"
    node = call.node
    if node is None or not node.name:
        return None
    iri, why = known.same_node(kind, node.name, node.rows,
                               oekg_held(call.doc.writer))
    if iri:
        call.doc.count(f"named by the OEKG: {kind}")
        if not call.doc.writer.probing:
            log.info("graph: %s: the %s %r is the OEKG's <%s> (%s)",
                     call.doc.name, kind, node.name, iri, why)
        return iri
    return call.doc.mint(settings.get("folder") or "",
                         settings.get("key") or kind,
                         call.doc.fold(node.name))


# -- the link of the publication ----------------------------------------------

def doi_link(doc, prefix: str) -> Optional[str]:
    """The address a publication is read at: *prefix* and its DOI, the one
    the graph takes for it (`doc.chosen`), alone and in lower case as a
    resolver takes it; None where no DOI is read (owner decision 2026-11-25,
    on the OEKG's review of a bundle: the link of a publication led to the
    bundle's own page, the OEKG holds the link of a publication as a node
    of the class reference at that address)."""
    from profiles.scenarios import known
    doi = known.bare_doi(doc.chosen("publication_doi"))
    return f"{prefix}{doi}" if doi and prefix else None


# -- the blocks ----------------------------------------------------------------
#
# What the drawing of this graph does beyond the core's bricks is Python of
# the drawing that calls the functions above (owner request 2026-11-14, wish
# 4: blocks the Graph tab shows and changes). `PRESETS` holds each block as
# the shipped drawing has it.

_NAMES = '''def run(call):
    """The scenarios a row belongs to: a scenario's name by its value, any
    other row by its scenario dimension, in the words the publication
    prints; the words of several scenarios name each of them, an out: entry
    none. With own_work_only a scenario only where a name read as this
    publication's own names it, not one of a work it compares."""
    quoted = bool(call.settings.get("name_in_quote", True))
    own = kg.own_in(call.doc, quoted) \\
        if call.settings.get("own_work_only", True) else None
    return kg.scenario_names(call.row, quoted, own)
'''

_LONG_NAME = '''def run(call):
    """The name the publication prints for the scenario in full, where it
    prints several forms of it and one was said to be its name; else the
    name its entry of the publication's list goes by."""
    longs = [row for row in call.rows if row.get("value_long")]
    name = longs[0]["value"] if longs else call.node.name
    return [(literal(name), name,
             [row for row in longs if row["value"] == name] or call.rows)]
'''

_SHORT_NAME = '''def run(call):
    """The short name the publication prints for the scenario, else its
    name."""
    shorts = [row for row in call.rows if row.get("value_short")]
    acronym = shorts[0]["value"] if shorts else call.node.name
    return [(literal(acronym), acronym,
             [row for row in shorts if row["value"] == acronym])]
'''

_REGION = '''def run(call):
    """The regions a region answer stands for: a country itself, a group its
    members, a region the list does not carry a study region of its own
    named as the document prints it, where the rule region_outside_list
    lets it be one."""
    names = call.doc.extra.setdefault("names", {})
    printed = kg.printed_region(call.row,
                                call.doc.rule("region_outside_list"))
    if printed:
        place = call.settings.get("unlisted") or {}
        iri = call.doc.mint(place.get("folder", "region"),
                            place.get("key", "studyregion"),
                            call.doc.fold(printed))
        names.setdefault(iri, printed)
        return [(f"<{iri}>", iri)]
    return [(f"<{iri}>", iri) for iri in kg.region_members(
        call.row.get("value_uri"), call.doc.extra.get("groups") or {})]
'''

_KNOWN_NAME = '''def run(call):
    """The name the last refresh gives a node the graph points at (a region
    by the name LCC gives it, an OEO term by its label); a node without one
    gets none."""
    name = (call.doc.extra.get("names") or {}).get(call.node.iri)
    if not name:
        call.doc.count("nameless")
        return []
    return [(literal(name), name)]
'''

_CROSSCHECK = '''import sqlite3

from docpipe.store.schema import readonly_uri


def run(call):
    """Says it out loud when the graph's value and the crawl disagree. A
    diagnostic, never a precondition: an unreachable database stops
    nothing."""
    doc = call.doc
    db_path = doc.writer.db_path
    if db_path is None:
        return
    conn = None
    try:
        conn = sqlite3.connect(readonly_uri(db_path), uri=True)
        row = conn.execute(
            "SELECT m.title, m.year, m.doi FROM DocumentMeta m "
            "JOIN Documents d ON m.document = d.id "
            "WHERE d.filename LIKE ?", (f"{doc.name}.%",)).fetchone()
    except sqlite3.Error as exc:
        log.warning("graph: %s: no cross-check against the crawl (%s)",
                    doc.name, exc)
        return
    finally:
        if conn is not None:
            conn.close()
    if row is None:
        return
    for key, crawled in zip(call.settings.get("fields") or (), row):
        got = doc.picked(key)
        if got and crawled and doc.fold(got) != doc.fold(crawled):
            log.warning("graph: %s: the graph's %s is %r, the crawl says %r",
                        doc.name, key, got, crawled)
'''

_BUNDLE_FACTS = '''def run(call):
    """What the document's bundle is called: its name, the first of the
    fields of label_from the publication gives (the study's name as printed,
    else the title); its acronym, the printed one (acronym_from) where no
    other bundle has it, else with the first author and the year, else the
    first author and the year, a letter against a collision; and what its
    scenarios' addresses start with, the DOI, else the title."""
    return kg.bundle_facts(call.doc, call.settings)
'''

_KNOWN_NODE = '''def run(call):
    """The node the OEKG already holds where it is surely this one: an
    organisation or a funder of exactly this name and no other of it, a
    person with the same family name and the same identity in the catalogue.
    Else the address made of the name."""
    return kg.known_node(call)
'''

_DOI_LINK = '''def run(call):
    """The link the publication is read at: the address its DOI resolves at,
    none where no DOI is read."""
    return kg.doi_link(call.doc, call.settings.get("prefix") or "")
'''

PRESETS = (
    {"name": "scenario_names", "kind": "nodes",
     "does": "Names the scenarios a row belongs to, in the words the "
             "publication prints; with own_work_only only the scenarios a "
             "name read as this publication's own names.",
     "block": {"python": _NAMES, "settings": {"name_in_quote": True,
                                              "own_work_only": True}}},
    {"name": "long_name", "kind": "object",
     "does": "Writes the name the publication prints for the scenario in "
             "full where it prints several forms of it, else the name its "
             "entry of the publication's list goes by.",
     "block": {"python": _LONG_NAME, "per": "node"}},
    {"name": "short_name", "kind": "object",
     "does": "Writes the short name the publication prints for the "
             "scenario, else its name.",
     "block": {"python": _SHORT_NAME, "per": "node"}},
    {"name": "region", "kind": "object",
     "does": "Writes the regions a region answer stands for.",
     "block": {"python": _REGION, "settings": {
         "unlisted": {"folder": "region", "key": "studyregion"}}}},
    {"name": "known_name", "kind": "object",
     "does": "Writes the name the last refresh gives a node the graph points "
             "at.",
     "block": {"python": _KNOWN_NAME, "per": "node"}},
    {"name": "crawl_crosscheck", "kind": "check",
     "does": "Says in the log where the title, year or DOI the graph takes "
             "differs from the crawl's record of the document.",
     "block": {"python": _CROSSCHECK, "settings": {
         "fields": ["publication_title", "publication_date",
                    "publication_doi"]}}},
    {"name": "bundle_facts", "kind": "facts",
     "does": "Names the bundle (the study's printed name, else the title), "
             "gives it an acronym no other bundle has and says what its "
             "scenarios' addresses start with.",
     "block": {"python": _BUNDLE_FACTS, "settings": {
         "label_from": list(LABEL_FROM), "acronym_from": ACRONYM_FROM,
         "particles": list(PARTICLES),
         "shared": "{acronym} {author}{year}", "alone": "{author}{year}",
         "letters": "abcdefghijklmnopqrstuvwxyz", "against_oekg": True}}},
    {"name": "known_node", "kind": "address",
     "does": "Calls a person, an organisation or a funder by the IRI the "
             "OEKG holds for it where it is surely the same, else by the "
             "address made of its name.",
     "block": {"python": _KNOWN_NODE, "settings": {
         "kind": "organisation", "folder": "", "key": "organisation"}}},
    {"name": "doi_link", "kind": "address",
     "does": "Calls the link of a publication by the address its DOI "
             "resolves at; a publication without a DOI has no link.",
     "block": {"python": _DOI_LINK, "settings": {
         "prefix": "https://doi.org/"}}},
)


# -- the study, for the OEKG API body ------------------------------------------

def study_of(written) -> dict:
    """What the drawing decided for one document, as plain data: the bundle,
    its one study report and its scenarios, each value as the graph carries
    it (`oekg_api.py` builds the platform's request body from it)."""
    doc = written.doc
    report = written.nodes["report"][0]
    bundle = written.nodes["bundle"][0]

    def labels(box: str, field: str) -> list:
        return [value for node in written.nodes.get(box) or ()
                for value in written.values(node, field)]

    stamp = written.values(report, "publication_date")
    scenarios = []
    names = doc.extra.get("names") or {}
    for node in written.nodes.get("scenario") or ():
        regions = written.values(node, "scenario_region")
        abstract = written.values(node, "scenario_abstract")
        scenarios.append({
            "label": (written.values(node, "scenario_label",
                                     prop="rdfs:label") or [node.name])[0],
            "acronym": (written.values(node, "scenario_label",
                                       prop="dc:acronym") or [None])[0],
            "abstract": abstract[0] if abstract else None,
            "types": written.values(node, "scenario_type")
            + written.values(node, "scenario"),
            "regions": regions,
            "region_names": {region: names[region] for region in regions
                             if names.get(region)},
            "years": written.values(node, "scenario_year")})
    return {
        "document": doc.name,
        "bundle": {"key": bundle.name,
                   "label": doc.facts.get("bundle_label"),
                   "acronym": doc.facts.get("bundle_acronym"),
                   "abstract": doc.picked("publication_abstract"),
                   "organisations": labels("organisation",
                                           "study_organisation"),
                   "funders": labels("funder", "study_funder"),
                   "tags": {key: written.values(bundle, key)
                            for key in ("study_descriptor",
                                        "study_sector_division",
                                        "study_sector", "study_technology")}},
        "report": {"label": report.name,
                   "authors": labels("author", "publication_author"),
                   "publication_date": stamp[0] if stamp else None,
                   "doi": doc.picked("publication_doi"),
                   "reference": next(
                       (node.iri for node in
                        written.nodes.get("reference") or ()), None)},
        "scenarios": scenarios,
    }


# -- the drawing's names, for the OEKG API body --------------------------------
#
# The body of a create speaks the platform's paths and classes. They are the
# drawing's: what the Turtle writes for a field is what a body sends. Each is
# read when a body is made, from the drawing as the graph file has it then.

# Each field with its shared dimensions in place (`spec.expanded`).
_SPEC = expanded(json.loads(Path(__file__).with_name("extraction_spec.json")
                            .read_text(encoding="utf-8")))


def drawing() -> dict:
    """The drawing, as the graph file of this profile has it now."""
    return graphfile.get_map("scenarios")


def prefix_iri() -> dict:
    """{prefix: IRI} of the header the drawing writes now."""
    return dict(drawing().get("prefixes") or {})


def always_types() -> tuple:
    """The scenario types every factsheet carries (graph rule
    `scenario_types_always`), as it stands now."""
    return tuple(graphfile.get("scenario_types_always", "scenarios"))


def _bare(name: str) -> str:
    return str(name).split(":")[-1]


def box_class(box_id: str) -> str:
    """The bare class of a box of the drawing."""
    return _bare(next(box for box in drawing()["boxes"]
                      if box["id"] == box_id).get("class") or "")


def property_of(source: str, to: str, brick: Optional[str] = None) -> str:
    """The property of the drawing's arrow from *source* to *to*, of the
    one whose block goes by *brick* where it is given (`name_of`)."""
    from docpipe.extraction.graphblocks import name_of
    return next(arrow["property"] for arrow in drawing()["arrows"]
                if arrow["from"] == source and arrow["to"] == to
                and (brick is None or name_of(arrow.get("brick")) == brick))


def fact_property(box_id: str, fact: str) -> str:
    """The property of the drawing's arrow to *box_id* that writes the
    document's fact *fact*."""
    from docpipe.extraction.graph import arrow_block
    from docpipe.extraction.graphblocks import settings_of
    return next(arrow["property"] for arrow in drawing()["arrows"]
                if arrow["to"] == box_id
                and settings_of(arrow_block(arrow)).get("fact") == fact)


def normalise(name: str) -> str:
    """One spelling for a name, as the drawing folds it."""
    from docpipe.extraction import graphkit
    return graphkit.normalise(str(name), drawing().get("legal_forms") or "")


def terms() -> SimpleNamespace:
    """The classes and properties a body names its nodes and edges with,
    as the drawing has them now."""
    return SimpleNamespace(
        CLS_REPORT=box_class("report"),
        CLS_BUNDLE=box_class("bundle"),
        CLS_SCENARIO=box_class("scenario"),
        CLS_AUTHOR=box_class("author"),
        CLS_ORGANISATION=box_class("organisation"),
        CLS_FUNDER=box_class("funder"),
        CLS_REFERENCE=box_class("reference"),
        P_LABEL=property_of("publication_title", "report"),
        P_ACRONYM=fact_property("bundle", "bundle_acronym"),
        P_ABSTRACT=property_of("publication_abstract", "bundle"),
        P_AUTHOR=property_of("report", "author"),
        P_PUBDATE=property_of("publication_date", "report"),
        P_DOI=property_of("publication_doi", "report"),
        P_REFERENCE=property_of("report", "reference"),
        P_ORGANISATION=property_of("bundle", "organisation"),
        P_FUNDER=property_of("bundle", "funder"),
        P_HAS_PART=property_of("bundle", "report"),
        P_SCENARIO_TYPE=property_of("scenario_type", "scenario"),
        P_STUDY_REGION=property_of("scenario_region", "scenario"),
        P_SCENARIO_YEAR=property_of("scenario_year", "scenario"),
        P_SCENARIO_ACRONYM=property_of("scenario_label", "scenario",
                                       "short_name"),
        P_SCENARIO_ABSTRACT=property_of("scenario_abstract", "scenario"),
        P_UUID=next(box.get("uuid") for box in drawing()["boxes"]
                    if box["id"] == "report"))


def tag_property(key: str) -> str:
    """The property a tag field of the bundle is written under."""
    return property_of(key, "bundle")


def make_study_reader(db_path: Path, extra: Optional[dict] = None):
    """(document name, accepted tuple rows) -> study dict or None: what the
    drawing decides for one document, without the Turtle. A document
    without a title has no study, as it has no graph."""
    from docpipe.extraction.graph import make_writer
    from docpipe.profile import load_profile
    writer = make_writer(load_profile("scenarios"), db_path, extra=extra)

    def reader(name: str, rows: list):
        written = writer.write(name, rows)
        return study_of(written) if written is not None else None

    # The whole harvest, before its documents are read one by one: what a
    # bundle is called depends on the others (`bundle_facts`).
    reader.prepare = writer.prepare
    return reader
