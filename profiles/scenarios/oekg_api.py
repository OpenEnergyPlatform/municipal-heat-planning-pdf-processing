"""
oekg_api.py – What the OEKG scenario-bundle API would be asked, and what it
would answer. A dry run: no request that writes is ever built into a call.

The platform takes a scenario bundle as one JSON body
(`POST /api/v0/scenario-bundles/`), mints every identifier itself and holds
the assembled bundle against the OEKG shapes before it writes anything. A
create is judged strictly, so one missing value refuses the whole bundle.
This module builds that body for every bundle of a harvest, from the same
reading kg.py writes its Turtle from, and holds it against the two things
the platform holds it against:

  the request schema   `ScenarioBundleCreate` in the platform's OpenAPI
                       description: the keys, their types, what is required.
  the shapes           `oekg_shapes.ttl`, over the bundle as the platform
                       would hold it after the create.

    python -m profiles.scenarios.oekg_api OUT DB --refresh
    python -m profiles.scenarios.oekg_api OUT DB --write bodies.jsonl
    python -m profiles.scenarios.oekg_api OUT DB --live

`--refresh` pulls SOURCES first; without it the files of the last refresh
are used, and `--openapi` / `--shapes` name local copies instead. `--live`
reads the platform's public bundle list, a GET, to say which acronyms are
taken: the acronym is unique over there and the only way to find a bundle
again, because no identifier of ours is accepted.

A body is the Turtle in another syntax, with its name and acronym (one bundle
per publication, named by the study's printed name, else the title, and the
acronym the Turtle gives it, owner decision 2026-11-24), in two places not,
each on purpose:

  a formed acronym         The platform's request schema requires one, as do
                           the shapes it holds a create against: those of
                           the commit it pins (`OEKG_SHAPES_PINNED_COMMIT`
                           in its settings), not the OEKG's newest, which
                           take a name or an acronym. A bundle the Turtle
                           gives none (no acronym printed, no first author
                           or no year) is named after the first author and
                           the year of its paper here, `Riahi-2021`, where
                           the body has them. The run says how often.
  no IAM annotation        The Turtle types every factsheet an IAM scenario.
                           The shapes the platform pins do not list that
                           class and refuse a create for it, so a body omits
                           it; the OEKG's newest shapes list it.

Exit 0 is a report, whatever it says. Exit 2 is a run that could not be
made: no harvest, no database, no API description or no shapes.

The shape verdict is a model of the server, built from its documentation
and not from its code. It assumes what that documentation says: the server
mints a uuid on every study report and every scenario, a contact,
organisation, funder or author sent with a label alone is minted with that
label, and a region, a tag or a scenario type sent as an IRI is a node that
already exists over there with its own type and label. Where the model is
wrong the verdict is, and only a real create settles it.

Author: Felix Vossel
"""
from __future__ import annotations

import argparse
import collections
import io
import json
import logging
import re
import unicodedata
from pathlib import Path
from typing import Optional

from docpipe import upstream
from docpipe.extraction.serialize import collect
from profiles.scenarios import kg, vocabulary

HERE = Path(__file__).resolve().parent
REGIONS_PATH = HERE / "regions.json"
VOCABULARY_PATH = HERE / "vocabulary.json"

SOURCES = {
    "oep_api": {"kind": "repo_files", "repo": "OpenEnergyPlatform/oeplatform",
                "ref": "master",
                "reviewed": "3432710bac7b6d91dc314bc240dbaeb99cd3d44c",
                "files": ["docs/oeplatform-code/web-api/openapi.yaml"]},
    # The same source the profile's refresh pulls for its serializer, named
    # once (sources.json, `vocabulary.sources`), so the dry run and the Turtle are held to
    # one shapes file.
    "oekg_shapes": vocabulary.sources()["oekg_shapes"],
}
# The lock of these two sources. Its own, so a harvest run's
# `vocabulary --refresh` does not come to depend on the API description.
LOCK = "scenarios_oekg_api"

CREATE = "ScenarioBundleCreate"
PATH = "/api/v0/scenario-bundles/"
LIST_URL = "https://openenergyplatform.org" + PATH

# The tags of a bundle, as the spec names them and as the API does.
TAG_KEYS = {"study_descriptor": "descriptors",
            "study_sector_division": "sector_divisions",
            "study_sector": "sectors",
            "study_technology": "technologies"}

# Written on every factsheet of the Turtle, because the ontology side asks for
# them (the graph rule `scenario_types_always`, today the IAM scenario). The
# list of scenario types in the shapes the platform pins does not hold the IAM
# scenario, and a create is refused for one entry off that list; every type
# of that rule is left out of a body, so a type added to it is one the
# platform's list must not need either.
def not_yet_listed() -> tuple:
    """The scenario types of the graph rule as it stands now, as IRIs."""
    return tuple(kg.OEO_BASE + always for always in kg.always_types())


# What `study_regions` becomes over there: the path the closed scenario
# shape names, as the Turtle writes it (the drawing's arrow from
# scenario_region), onto nodes of the class that shape requires.
API_CLS_STUDY_REGION = "OEO_00020032"                 # study region

SH = "http://www.w3.org/ns/shacl#"


# -- sources ------------------------------------------------------------------

def refresh(cache: Path = upstream.CACHE) -> dict:
    """Pull SOURCES and write their lock."""
    records = upstream.fetch(SOURCES, cache)
    upstream.write_lock(LOCK, records, cache)
    return records


def _records(cache: Path = upstream.CACHE) -> dict:
    return (upstream.load_lock(LOCK, cache) or {}).get("sources") or {}


def _locked(name: str, cache: Path = upstream.CACHE) -> Optional[Path]:
    paths = [path for path in upstream.files(_records(cache).get(name))
             if path.is_file()]
    return paths[0] if paths else None


def labels(cache: Path = upstream.CACHE) -> dict:
    """{IRI: label} for what a body references and a verdict names.

    The regions and the terms this profile's snapshot holds are checked in.
    A property the shapes name and the spec does not is in neither, so the
    OEO closure of the last `vocabulary --refresh` is read where there is
    one; without it such a path is named by its identifier alone.
    """
    out = {}
    regions = json.loads(REGIONS_PATH.read_text(encoding="utf-8"))
    for iri, names in regions.items():
        out[iri] = names[0]
    terms = json.loads(VOCABULARY_PATH.read_text(encoding="utf-8"))["terms"]
    for key, term in terms.items():
        if key.startswith("OEO_") and term.get("label"):
            out[kg.OEO_BASE + key] = term["label"]
    record = ((upstream.load_lock("scenarios", cache) or {}).get("sources")
              or {}).get("oeo")
    closure = [path for path in upstream.files(record, ".owl") if path.is_file()]
    if closure:
        from rdflib import Graph, RDFS, URIRef
        graph = Graph().parse(str(closure[0]), format="xml")
        for subject, label in graph.subject_objects(RDFS.label):
            if isinstance(subject, URIRef):
                out.setdefault(str(subject), str(label))
    return out


# -- one bundle per project ---------------------------------------------------

def _union(lists) -> list:
    """Every name once, in the order first met, two spellings being one."""
    seen, out = set(), []
    for names in lists:
        for name in names or ():
            key = kg.normalise(name)
            if key not in seen:
                seen.add(key)
                out.append(name)
    return out


def merge(studies: list) -> list:
    """One study per bundle: the documents of one bundle node, together.

    kg.py mints a bundle from its key, the publication's DOI or else its
    title (owner decision 2026-11-24), so a bundle is one publication's, and
    two documents are one bundle only where they are one publication. A
    create is one body per bundle. The oldest paper leads: its name labels
    the bundle and its abstract is the bundle's, of which the shapes allow
    one. An acronym is the one most of the documents give.

    The key alone decides, as it does in the Turtle. An acronym two
    documents share does not: a harvest pairs a project's name with another
    project's acronym often enough (a paper thanks two projects) that
    joining on it would chain unrelated papers into one bundle. Such a pair
    stays two bundles and is reported for its acronym.
    """
    groups: dict = {}
    for study in studies:
        groups.setdefault(kg.normalise(study["bundle"]["key"]),
                          []).append(study)
    out = []
    for group in groups.values():
        group.sort(key=lambda s: ((s["report"].get("publication_date")
                                   or "9999")[:4], s["document"]))
        bundles = [study["bundle"] for study in group]
        acronyms = collections.Counter(b["acronym"] for b in bundles
                                       if b.get("acronym"))
        tags = {key: list(dict.fromkeys(
            iri for b in bundles for iri in (b.get("tags") or {}).get(key, ())))
            for key in TAG_KEYS}
        out.append({
            "documents": [study["document"] for study in group],
            "bundle": {
                "key": bundles[0]["key"],
                "label": next((b["label"] for b in bundles if b.get("label")),
                              None),
                "acronym": acronyms.most_common(1)[0][0] if acronyms else None,
                "abstract": next((b["abstract"] for b in bundles
                                  if b.get("abstract")), None),
                "organisations": _union(b["organisations"] for b in bundles),
                "funders": _union(b["funders"] for b in bundles),
                "tags": tags},
            "reports": [study["report"] for study in group],
            "scenarios": [scenario for study in group
                          for scenario in study["scenarios"]],
            "formed": [],
        })
    return out


def _fold(acronym) -> str:
    return str(acronym or "").strip().casefold()


_NOT_A_NAME = frozenset({"et", "al", "jr", "sr"})


def _surname(name) -> str:
    """The family name in an author's name as a document writes it.

    `Keramidas, K.` puts it before the comma. Without one it is the last word
    that is not an initial: `Keywan Riahi`, `K. Riahi` and `Riahi K` all give
    Riahi. Only letters are kept, so a footnote mark does not travel, and an
    apostrophe inside a name closes up: `O'Neill` gives ONeill, which is one
    word in a handle. `et al.` and `Jr.` are not names. A pair of capitals
    counts as initials only next to another word, so `WU, JING` gives WU.
    """
    text = unicodedata.normalize("NFC", str(name or ""))
    text = re.sub("[\u2010\u2011]", "-", text)
    text = re.sub("(?<=[^\\W\\d_])['\u2019\u02bc](?=[^\\W\\d_])", "", text)
    words = [word for word in re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*",
                                         text.split(",", 1)[0])
             if len(word) > 1 and word.casefold() not in _NOT_A_NAME]
    named = [word for word in words
             if not (len(word) <= 2 and word.isupper())]
    return (named or words or [""])[-1]


def form_acronyms(bundles: list) -> None:
    """Name every bundle no document gives an acronym: `Riahi-2021`.

    The first author and the year of the leading paper. Made here and not
    read anywhere, so the bundle says so in `formed`. Two that come out the
    same are told apart by a number, in the order of their documents, which
    keeps the name the same from one run over a harvest to the next. A paper
    without an author or without a date gets none, and stays refused.
    """
    taken = {_fold(b["bundle"]["acronym"]) for b in bundles
             if b["bundle"].get("acronym")}
    for item in sorted(bundles, key=lambda b: b["documents"][0]):
        if item["bundle"].get("acronym"):
            continue
        report = item["reports"][0]
        surname = _surname((report.get("authors") or [""])[0])
        year = (report.get("publication_date") or "")[:4]
        if not surname or not year:
            continue
        acronym, number = f"{surname}-{year}", 1
        while _fold(acronym) in taken:
            number += 1
            acronym = f"{surname}-{year}-{number}"
        taken.add(_fold(acronym))
        item["bundle"]["acronym"] = acronym
        item["formed"].append("acronym")


# -- the body -----------------------------------------------------------------

def _references(names: list) -> list:
    return [{"label": name} for name in names]


def body(study: dict, known: dict) -> dict:
    """The create body for one merged study.

    A value the harvest does not hold is a key the body does not carry. An
    empty string or an empty list would pass the schema and say something
    the document did not, and the refusal for the missing key is the finding.
    """
    bundle = study["bundle"]
    out: dict = {}
    for key in ("label", "acronym", "abstract"):
        if bundle.get(key):
            out[key] = bundle[key]
    for key in ("organisations", "funders"):
        if bundle.get(key):
            out[key] = _references(bundle[key])
    for key, api_key in TAG_KEYS.items():
        if (bundle.get("tags") or {}).get(key):
            out[api_key] = list(bundle["tags"][key])
    out["study_reports"] = []
    for report in study["reports"]:
        paper: dict = {"label": report["label"]}
        for key in ("doi", "publication_date", "reference"):
            if report.get(key):
                paper[key] = report[key]
        if report.get("authors"):
            paper["authors"] = _references(report["authors"])
        out["study_reports"].append(paper)
    scenarios = []
    left_out = not_yet_listed()
    for scenario in study["scenarios"]:
        item: dict = {"label": scenario["label"], "acronym": scenario["acronym"]}
        if scenario.get("abstract"):
            item["abstract"] = scenario["abstract"]
        types = [kind for kind in scenario.get("types") or ()
                 if kind not in left_out]
        if types:
            item["scenario_types"] = types
        if scenario.get("regions"):
            # A region the OEKG holds is referenced by its IRI; one the
            # document names beyond its list goes by its printed name alone,
            # and the server makes the node (owner decision 2026-11-07).
            printed = scenario.get("region_names") or {}
            item["study_regions"] = [
                {"iri": iri, "label": known[iri]} if iri in known
                else {"label": printed.get(iri, iri)}
                for iri in scenario["regions"]]
        if scenario.get("years"):
            item["years"] = list(scenario["years"])
        scenarios.append(item)
    if scenarios:
        out["scenarios"] = scenarios
    return _xml_safe(out)


def _xml_safe(value):
    """*value* with every text in it as the graph writes a literal: without
    the characters XML 1.0 cannot carry, which the platform's export of the
    OEKG could not write (`graphkit.xml_safe`)."""
    from docpipe.extraction.graphkit import xml_safe
    if isinstance(value, str):
        return xml_safe(value)
    if isinstance(value, dict):
        return {key: _xml_safe(one) for key, one in value.items()}
    if isinstance(value, list):
        return [_xml_safe(one) for one in value]
    return value


# -- the request schema -------------------------------------------------------

def _where(path) -> str:
    """`study_reports/0/authors` -> `study_reports[].authors`."""
    out = ""
    for part in path:
        out += "[]" if isinstance(part, int) else (f".{part}" if out else str(part))
    return out or "body"


def _resolve(schema: dict, components: dict) -> dict:
    while "$ref" in schema:
        schema = components["schemas"][schema["$ref"].rsplit("/", 1)[-1]]
    return schema


def _unknown_keys(value, schema: dict, components: dict, path: tuple) -> list:
    """Keys the schema does not name. The platform refuses them, and the
    schema alone would not: it declares no additionalProperties."""
    schema = _resolve(schema, components)
    out = []
    if isinstance(value, dict):
        properties = schema.get("properties") or {}
        for key, inner in value.items():
            if key not in properties:
                out.append({"check": "schema", "where": _where(path),
                            "what": f"{key!r} is not a key of the API"})
            else:
                out += _unknown_keys(inner, properties[key], components,
                                     path + (key,))
    elif isinstance(value, list):
        for index, inner in enumerate(value):
            out += _unknown_keys(inner, schema.get("items") or {}, components,
                                 path + (index,))
    return out


def _json_schema(node):
    """An OpenAPI 3.0 schema as JSON Schema.

    3.0 marks a value that may be null with `nullable: true`, a keyword JSON
    Schema does not have; read as written, every null the platform accepts
    would be reported as the wrong type.
    """
    if isinstance(node, list):
        return [_json_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    out = {key: _json_schema(value) for key, value in node.items()
           if not (key == "nullable" and isinstance(value, bool))}
    if node.get("nullable") is True:
        if isinstance(out.get("type"), str):
            out["type"] = [out["type"], "null"]
        else:
            out = {"anyOf": [out, {"type": "null"}]}
    return out


class RequestSchema:
    """`ScenarioBundleCreate` of one OpenAPI description, ready to ask."""

    def __init__(self, openapi: dict):
        from jsonschema import Draft202012Validator
        self.components = _json_schema(openapi["components"])
        self.validator = Draft202012Validator(
            {"$ref": f"#/components/schemas/{CREATE}",
             "components": self.components})

    def problems(self, payload: dict) -> list:
        out = [{"check": "schema", "where": _where(error.absolute_path),
                "what": error.message}
               for error in sorted(self.validator.iter_errors(payload),
                                   key=lambda e: [str(p) for p in e.absolute_path])]
        return out + _unknown_keys(payload, self.components["schemas"][CREATE],
                                   self.components, ())


def schema_problems(payload: dict, openapi: dict) -> list:
    """What the request schema says against one body."""
    return RequestSchema(openapi).problems(payload)


# -- the shapes ---------------------------------------------------------------

def _iri(name: str):
    """`oeo:OEO_00000506` -> the IRI, against the Turtle's own prefixes."""
    from rdflib import URIRef
    prefix, _, local = name.partition(":")
    return URIRef(kg.prefix_iri()[prefix] + local)


def list_problems(shapes) -> list:
    """Where a choice list of the spec and the shapes' list for it differ.

    The model picks a tag or a scenario type from a list the spec copied
    from the shapes. A class the shapes dropped would be harvested and then
    refused; one they gained could never be chosen. A class the drawing
    writes on every node by itself (the brick `fixed`, as the IAM scenario
    of the graph rule `scenario_types_always`) is not chosen and not
    missing either.
    """
    from rdflib import URIRef
    from rdflib.collection import Collection
    from docpipe import graphfile
    from docpipe.compile import draft
    from docpipe.profile import load_profile
    loaded = graphfile.load(load_profile("scenarios"))
    itself: dict = {}
    for (_klass, path), entries in draft.written_itself(
            loaded.map, loaded.rules).items():
        itself.setdefault(path, set()).update(entries)
    out = []
    for parameter in kg._SPEC["parameters"]:
        offered = {iri for iri in parameter.get("vocabulary") or ()
                   if kg.in_graph(iri)}
        if not offered:
            continue
        # The properties the drawing writes the field's answer under.
        for predicate in dict.fromkeys(
                arrow["property"] for arrow in kg.drawing()["arrows"]
                if arrow["from"] == parameter["uri"]):
            allowed: set = set()
            for shape in shapes.subjects(URIRef(SH + "path"),
                                         _iri(predicate)):
                head = shapes.value(shape, URIRef(SH + "in"))
                if head is not None:
                    allowed |= {str(item) for item in Collection(shapes,
                                                                 head)}
            if not allowed:
                continue
            for iri in sorted(offered - allowed):
                out.append(f"{parameter['uri']}: the spec offers "
                           f"{iri.rsplit('/', 1)[-1]}, which the shapes do "
                           f"not list")
            own = itself.get(draft.path_name(predicate), set())
            for iri in sorted(iri for iri in allowed - offered
                              if draft.local(iri) not in own):
                out.append(f"{parameter['uri']}: the shapes list "
                           f"{iri.rsplit('/', 1)[-1]}, which the spec does "
                           f"not offer")
    return out


# The keys the model below turns into triples: the ones `body` writes. The
# API has more (energy carriers, contacts, datasets, ...), and a body carrying
# one of those would be judged as if it did not.
MODELLED = {
    "body": ("label", "acronym", "abstract", "organisations", "funders",
             "study_reports", "scenarios") + tuple(TAG_KEYS.values()),
    "study_reports[]": ("label", "doi", "publication_date", "reference",
                        "authors"),
    "scenarios[]": ("label", "acronym", "abstract", "scenario_types",
                    "study_regions", "years"),
}


def _modelled(item: dict, where: str) -> None:
    extra = sorted(set(item) - set(MODELLED[where]))
    if extra:
        raise ValueError(f"the server model does not cover {where} key(s) "
                         f"{', '.join(extra)}: the shapes cannot be asked "
                         f"about this body until graph() writes them")


def graph(payload: dict, known: dict, origin: Optional[dict] = None):
    """The bundle as the platform would hold it after creating this body.

    The model the module docstring names. Local IRIs stand in for the ones
    the server mints; nothing here is written anywhere. A key the model does
    not cover raises: a verdict over half a body would read as a verdict.
    *origin*, where given, is filled with {node: [the places of the body it
    was made from]}, a place a tuple of keys and positions:
    ("scenarios", 2), ("study_reports", 0, "authors", 1), ("bundle",).
    """
    from rdflib import RDF, RDFS, XSD, Graph, Literal, URIRef
    _modelled(payload, "body")
    for paper in payload.get("study_reports") or ():
        _modelled(paper, "study_reports[]")
    for item in payload.get("scenarios") or ():
        _modelled(item, "scenarios[]")
    out = Graph()
    counter = collections.Counter()
    t = kg.terms()
    api_study_region = t.P_STUDY_REGION.split(":")[-1]   # has study region

    def oeo(local: str):
        return URIRef(kg.OEO_BASE + local)

    def node(kind: str):
        counter[kind] += 1
        return URIRef(f"urn:dry-run:{kind}:{counter[kind]}")

    def mark(target, where: tuple) -> None:
        if origin is not None:
            origin.setdefault(str(target), []).append(where)

    def text(subject, predicate: str, value) -> None:
        if value is not None:
            out.add((subject, _iri(predicate), Literal(str(value))))

    def stamp(subject, predicate: str, value) -> None:
        out.add((subject, _iri(predicate), Literal(str(value),
                                                    datatype=XSD.dateTime)))

    def named(subject, predicate: str, references: list, cls: str,
              kind: str, where: tuple) -> None:
        for number, reference in enumerate(references or ()):
            target = (URIRef(reference["iri"]) if reference.get("iri")
                      else node(kind))
            mark(target, where + (number,))
            out.add((subject, _iri(predicate), target))
            out.add((target, RDF.type, oeo(cls)))
            out.add((target, RDFS.label, Literal(reference["label"])))

    def listed(subject, predicate: str, iris: list) -> None:
        """An entry of an ontology's list: it carries its label over there
        when the release holds it. One it does not hold has none, and the
        shapes say so."""
        for iri in iris or ():
            out.add((subject, _iri(predicate), URIRef(iri)))
            if iri in known:
                out.add((URIRef(iri), RDFS.label, Literal(known[iri])))

    bundle = node("bundle")
    mark(bundle, ("bundle",))
    out.add((bundle, RDF.type, oeo(t.CLS_BUNDLE)))
    text(bundle, t.P_LABEL, payload.get("label"))
    text(bundle, t.P_ACRONYM, payload.get("acronym"))
    text(bundle, t.P_ABSTRACT, payload.get("abstract"))
    named(bundle, t.P_ORGANISATION, payload.get("organisations"),
          t.CLS_ORGANISATION, "organisation", ("organisations",))
    named(bundle, t.P_FUNDER, payload.get("funders"), t.CLS_FUNDER, "funder",
          ("funders",))
    for key, api_key in TAG_KEYS.items():
        listed(bundle, kg.tag_property(key), payload.get(api_key))

    for place, paper in enumerate(payload.get("study_reports") or ()):
        report = node("report")
        mark(report, ("study_reports", place))
        out.add((bundle, _iri(t.P_HAS_PART), report))
        out.add((report, RDF.type, oeo(t.CLS_REPORT)))
        text(report, t.P_UUID, "minted by the server")
        text(report, t.P_LABEL, paper.get("label"))
        text(report, t.P_DOI, paper.get("doi"))
        if paper.get("reference"):
            # The link of a publication is a node of its own at that
            # address, of the class reference, as the OEKG holds it.
            link = URIRef(paper["reference"])
            out.add((report, _iri(t.P_REFERENCE), link))
            out.add((link, RDF.type, oeo(t.CLS_REFERENCE)))
        if paper.get("publication_date"):
            stamp(report, t.P_PUBDATE, paper["publication_date"])
        named(report, t.P_AUTHOR, paper.get("authors"), t.CLS_AUTHOR,
              "author", ("study_reports", place, "authors"))

    for place, item in enumerate(payload.get("scenarios") or ()):
        scenario = node("scenario")
        mark(scenario, ("scenarios", place))
        out.add((bundle, _iri(t.P_HAS_PART), scenario))
        out.add((scenario, RDF.type, oeo(t.CLS_SCENARIO)))
        text(scenario, t.P_UUID, "minted by the server")
        text(scenario, t.P_LABEL, item.get("label"))
        text(scenario, t.P_SCENARIO_ACRONYM, item.get("acronym"))
        text(scenario, t.P_SCENARIO_ABSTRACT, item.get("abstract"))
        listed(scenario, t.P_SCENARIO_TYPE, item.get("scenario_types"))
        for number, region in enumerate(item.get("study_regions") or ()):
            # A region sent by its name alone is a node the server makes.
            target = (URIRef(region["iri"]) if region.get("iri")
                      else node("region"))
            mark(target, ("scenarios", place, "study_regions", number))
            out.add((scenario, oeo(api_study_region), target))
            out.add((target, RDF.type, oeo(API_CLS_STUDY_REGION)))
            out.add((target, RDFS.label, Literal(known.get(
                region.get("iri"), region["label"]))))
        for year in item.get("years") or ():
            stamp(scenario, t.P_SCENARIO_YEAR, year)
    return out


def graph_file_on(payload: dict, made, shapes, known: dict,
                  context=()) -> tuple:
    """(the body as the profile's graph file leaves it, None where it leaves
    the bundle out; what it did): the graph file asks of the bundle as the
    platform would hold it (`graph`) what it asks of the written graph
    (`docpipe.graphfile.finish`). A class it does not write takes the items
    of the body that are its nodes along; a constraint whose effect is to
    leave the value out takes the item at fault, the bundle where the fault
    is the bundle's; one that leaves the paper out takes the bundle, as the
    paper's leaving out takes every node of its document, the bundle's
    among them; one that stops is said, and nothing is left out for it.
    Addresses are the platform's to mint, so the address rules ask nothing
    here."""
    from rdflib import RDF
    from docpipe import graphfile
    done = {"classes_left_out": {}, "left_out": [], "stop": []}
    origin: dict = {}
    data = graph(payload, known, origin)
    drop: set = set()
    off = {klass for klass in made.classes if not made.written(klass)}
    for node, klass in data.subject_objects(RDF.type):
        name = graphfile.local(klass)
        if name in off and str(node) in origin:
            done["classes_left_out"][name] = \
                done["classes_left_out"].get(name, 0) + 1
            drop.update(origin[str(node)])
    effects = {key: effect for key, effect in made.constraints.items()
               if effect != "report"}
    if effects:
        for key, focus in graphfile.violations_of(data, shapes, context):
            effect = effects.get(key)
            places = origin.get(focus) or [("bundle",)]
            if effect == "leave_out_value":
                drop.update(places)
                done["left_out"].append({"constraint": key, "what": "value"})
            elif effect == "leave_out_paper":
                drop.add(("bundle",))
                done["left_out"].append({"constraint": key, "what": "paper"})
            elif effect == "stop":
                done["stop"].append({"constraint": key})
    return _without(payload, drop), done


def _without(payload: dict, drop: set) -> Optional[dict]:
    """*payload* without the items at the places *drop* names; None where
    it names the bundle. A list left empty is a key the body does not carry,
    as a value the harvest does not hold is."""
    import copy
    if ("bundle",) in drop:
        return None
    out = copy.deepcopy(payload)
    for place in drop:
        *keys, number = place
        holder, last = out, None
        for key in keys[:-1]:
            holder = holder[key] if isinstance(holder, (list, dict)) else None
            if holder is None:
                break
        if holder is None:
            continue
        last = keys[-1]
        items = holder.get(last) if isinstance(holder, dict) else None
        if isinstance(items, list) and number < len(items):
            items[number] = None
    return _pruned(out)


def _pruned(value):
    """*value* without the items `_without` marked, and without the lists
    that leaves empty."""
    if isinstance(value, dict):
        out = {}
        for key, inner in value.items():
            kept = _pruned(inner)
            if isinstance(inner, list) and not kept:
                continue
            out[key] = kept
        return out
    if isinstance(value, list):
        return [_pruned(one) for one in value if one is not None]
    return value


def _named(iri, known: dict) -> str:
    """`has author (OEO_00000506)`, or the identifier where no label is known."""
    if iri is None:
        return "-"
    local = re.split(r"[/#]", str(iri))[-1]
    label = known.get(str(iri))
    return f"{label} ({local})" if label else local


def shape_problems(data, shapes, known: dict, context=()) -> list:
    """What the shapes say against one bundle graph, held together with what
    the OEKG already holds about the nodes it points at (*context*)."""
    from pyshacl import validate
    from rdflib import RDF, URIRef
    from docpipe.ontology import with_context
    with_context(data, context)
    _conforms, results, _text = validate(data, shacl_graph=shapes)
    out = []
    for report in results.subjects(RDF.type, URIRef(SH + "ValidationReport")):
        for result in results.objects(report, URIRef(SH + "result")):
            focus = results.value(result, URIRef(SH + "focusNode"))
            component = str(results.value(
                result, URIRef(SH + "sourceConstraintComponent")))
            value = results.value(result, URIRef(SH + "value"))
            problem = {
                "check": "shape",
                # The class of the node at fault. A node with none is one the
                # body only points at, an ontology class say, and is named
                # itself.
                "where": _named(data.value(focus, RDF.type) or focus, known),
                "what": (component.rsplit("#", 1)[-1]
                         .replace("ConstraintComponent", "") + " on "
                         + _named(results.value(result, URIRef(SH + "resultPath")),
                                  known))}
            if isinstance(value, URIRef):
                # Which entry a list refused. A literal is the document's own
                # text and would make every refusal its own kind.
                problem["what"] += f": {_named(value, known)}"
            out.append(problem)
    return sorted(out, key=lambda p: (p["where"], p["what"]))


# -- the acronyms -------------------------------------------------------------

def platform_acronyms(url: str = LIST_URL) -> dict:
    """{acronym: label} of the bundles the platform lists. Public, a GET.

    A bundle listed without an acronym has nothing to compare and is left
    out, so the size of this is a count of acronyms, not of bundles.
    """
    out: dict = {}
    page: Optional[str] = url + "?page_size=200"
    while page:
        try:
            data = json.loads(upstream._get(page))
            items = list(data["results"])
            for item in items:
                if item.get("acronym"):
                    out[item["acronym"]] = item.get("label")
            page = data.get("next")
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            # A 200 that is not the list: a maintenance page, a proxy's own.
            raise upstream.UpstreamError(
                f"{page}: not a bundle list ({exc!r})") from exc
    return out


def acronym_problems(entries: list, taken: Optional[dict] = None) -> None:
    """Add to each entry what stands against its acronym.

    Compared without case and outer spaces. The platform's own rule may be
    narrower; two bundles that differ in case alone are one study either way.
    """
    used: dict = {}
    entries = [entry for entry in entries if entry["body"] is not None]
    for entry in entries:
        acronym = entry["body"].get("acronym")
        if acronym:
            used.setdefault(_fold(acronym), []).append(entry["documents"][0])
    there = {_fold(acronym): (acronym, label)
             for acronym, label in (taken or {}).items()}
    for entry in entries:
        key = _fold(entry["body"].get("acronym"))
        if not key:
            continue
        others = [name for name in used[key] if name != entry["documents"][0]]
        if others:
            entry["problems"].append({
                "check": "acronym", "where": "body",
                "what": "acronym used by more than one bundle of this harvest",
                "message": ", ".join(sorted(others))})
        if key in there:
            entry["problems"].append({
                "check": "acronym", "where": "body",
                "what": "acronym already on the platform",
                "message": f"{there[key][0]!r}: {there[key][1]}"})


# -- the run ------------------------------------------------------------------

def dry_run(harvest: Path, db: Path, openapi: dict, shapes,
            known: dict, taken: Optional[dict] = None, made=None) -> tuple:
    """(entries, documents without a study) for a harvest directory.

    An entry is one request as it would be sent, and every reason the
    platform would refuse it: {documents, formed, method, path, body,
    problems}. `documents` are the harvest files the bundle was read from,
    the leading one first; `formed` names what was made here and not read.
    *made* is the profile's graph file (`docpipe.graphfile`): what it leaves
    out of the graph it leaves out of the body (`graph_file_on`), an entry
    it leaves out whole has no body, and one it stops says so; the entry
    carries what it did (`graph_file`).
    """
    # The bodies are read with the paths of the same shapes they are held
    # to, so the dry run and the verdict speak of one file.
    reader = kg.make_study_reader(db)
    schema = RequestSchema(openapi)
    context = vocabulary.context()
    studies, without = [], []
    rows_of = collect(harvest)
    # The acronym a bundle gets depends on the other bundles of the graph,
    # as in the Turtle (`kg.bundle_facts`).
    reader.prepare(rows_of)
    for name, rows in rows_of.items():
        study = reader(name, rows)
        if study is None:
            without.append(name)
        else:
            studies.append(study)
    bundles = merge(studies)
    form_acronyms(bundles)
    acting = made is not None and (made.acts() or any(
        effect == "stop" for effect in made.constraints.values()))
    entries = []
    for item in bundles:
        payload = body(item, known)
        done = None
        if acting:
            payload, done = graph_file_on(payload, made, shapes, known,
                                          context)
        entry = {"documents": item["documents"], "formed": item["formed"],
                 "method": "POST", "path": PATH, "body": payload,
                 "problems": []}
        if done is not None:
            entry["graph_file"] = done
        if payload is not None:
            entry["problems"] = schema.problems(payload)
            entry["problems"] += shape_problems(graph(payload, known), shapes,
                                                known, context)
            entry["problems"] += [
                {"check": "graph file", "where": "upload",
                 "what": f"stopped by {one['constraint']}"}
                for one in (done or {}).get("stop", ())]
        entries.append(entry)
    acronym_problems(entries, taken)
    return entries, without


HEADINGS = (("schema", "refused by the request schema"),
            ("shape", "refused by the shapes"),
            ("acronym", "the acronym"),
            ("graph file", "stopped by the graph file"))


def report(entries: list, without: list, taken: Optional[dict] = None,
           lists: Optional[list] = None) -> str:
    """The run in English, one line per kind of refusal."""
    left = [entry for entry in entries if entry["body"] is None]
    sent = [entry for entry in entries if entry["body"] is not None]
    ready = [entry for entry in sent if not entry["problems"]]
    documents = sum(len(entry["documents"]) for entry in entries)
    several = sum(1 for entry in entries if len(entry["documents"]) > 1)
    formed = sum(1 for entry in entries if "acronym" in entry["formed"])
    lines = ["OEKG scenario-bundle dry run: nothing was sent",
             f"  {documents} document(s) carry a study, {len(without)} do "
             f"not (no title harvested)",
             f"  {len(entries)} bundle(s), {several} of them from more than "
             f"one document",
             f"  {formed} acronym(s) formed from the first author and the "
             f"year, not read in a document",
             f"  {len(ready)} bundle(s) would be created as they are, "
             f"{len(sent) - len(ready)} would be refused"]
    if left:
        lines.append(f"  {len(left)} bundle(s) the graph file leaves out, "
                     f"sent as none")
    for check, heading in HEADINGS:
        # Bundles, not nodes: thirty scenarios of one bundle that miss the
        # same thing are one finding about that bundle.
        counts: collections.Counter = collections.Counter()
        for entry in entries:
            counts.update({(p["where"], p["what"]) for p in entry["problems"]
                           if p["check"] == check})
        if not counts:
            continue
        lines += ["", f"  {heading} (bundles)"]
        for (where, what), count in sorted(counts.items(),
                                           key=lambda kv: (-kv[1], kv[0])):
            lines.append(f"  {count:6d}  {where}: {what}")
    if lists:
        lines += ["", "  the spec's lists against the shapes'"]
        lines += [f"    {line}" for line in lists]
    lines += ["", "  acronyms were not compared with the platform's (--live "
                  "reads its public list)" if taken is None else
              f"  acronyms were compared with the {len(taken)} acronym(s) "
              f"the platform lists"]
    held: collections.Counter = collections.Counter()
    for entry in sent:
        payload = entry["body"]
        held["bundles"] += 1
        held["organisations"] += len(payload.get("organisations") or ())
        held["funders"] += len(payload.get("funders") or ())
        for api_key in TAG_KEYS.values():
            held[api_key.replace("_", " ")] += len(payload.get(api_key) or ())
        held["study reports"] += len(payload.get("study_reports") or ())
        held["authors"] += sum(len(paper.get("authors") or ())
                               for paper in payload.get("study_reports") or ())
        held["scenarios"] += len(payload.get("scenarios") or ())
        held["region references"] += sum(
            len(item.get("study_regions") or ())
            for item in payload.get("scenarios") or ())
    lines += ["", "  what the bodies hold: " +
              ", ".join(f"{count} {kind}" for kind, count in held.items())]
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Dry run of the OEKG scenario-bundle API over a harvest. "
                    "Sends nothing.")
    parser.add_argument("out", type=Path,
                        help="harvest directory (JSONL per document)")
    parser.add_argument("db", type=Path, help="SQLite corpus database")
    parser.add_argument("--refresh", action="store_true",
                        help="pull the API description and the shapes first")
    parser.add_argument("--openapi", type=Path, default=None,
                        help="a local openapi.yaml instead of the last refresh")
    parser.add_argument("--shapes", type=Path, default=None,
                        help="a local shapes file instead of the last refresh")
    parser.add_argument("--live", action="store_true",
                        help="read the platform's public bundle list (GET) "
                             "and compare the acronyms")
    parser.add_argument("--write", type=Path, default=None, metavar="JSONL",
                        help="write one request per bundle, with its problems")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING,
                        format="%(asctime)s [%(levelname)s] %(name)s %(message)s",
                        datefmt="%H:%M:%S")

    if not args.out.is_dir():
        print(f"{args.out}: not a harvest directory")
        return 2
    if not args.db.is_file():
        print(f"{args.db}: no such database")
        return 2
    try:
        if args.refresh:
            refresh()
        taken = platform_acronyms() if args.live else None
    except upstream.UpstreamError as exc:
        print(f"could not be read: {exc}")
        return 2
    openapi_path = args.openapi or _locked("oep_api")
    shapes_path = args.shapes or _locked("oekg_shapes")
    if openapi_path is None or shapes_path is None:
        print("no API description or no shapes: run with --refresh, or name "
              "local files with --openapi and --shapes")
        return 2
    for path in (openapi_path, shapes_path):
        if not Path(path).is_file():
            print(f"{path}: no such file")
            return 2
    # What the last refresh pulled and whether upstream moved since the
    # commit this module was reviewed against. On every run, because a
    # verdict against moved shapes is a verdict about another validator.
    for name, record in _records().items():
        if (name, None) in (("oep_api", args.openapi),
                            ("oekg_shapes", args.shapes)):
            print(upstream.summary(name, record))

    import yaml
    from rdflib import Graph
    openapi = yaml.safe_load(Path(openapi_path).read_text(encoding="utf-8"))
    shapes = Graph().parse(str(shapes_path), format="turtle")
    from docpipe import graphfile
    from docpipe.profile import load_profile
    made = graphfile.load(load_profile(vocabulary.PROFILE))
    entries, without = dry_run(args.out, args.db, openapi, shapes, labels(),
                               taken, made)
    if not entries and not without:
        print(f"{args.out}: no harvest in it (*.jsonl)")
        return 2
    if args.write is not None:
        args.write.parent.mkdir(parents=True, exist_ok=True)
        with io.open(args.write, "w", encoding="utf-8", newline="\n") as handle:
            for entry in entries:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    print(report(entries, without, taken, list_problems(shapes)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
