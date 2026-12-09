"""
mhpkg.py: The MHPKG data shape this profile's graph is written in.

The shape is not mirrored here. It is the LinkML schema the OEKG repository
publishes (`mhpkg/schema/mhpkg_target_scenario.yaml`), pulled by every
`vocabulary --refresh` at its current version and kept beside the profile as
`mhpkg_schema.yaml`, so a machine without network reads the schema the last
run read. kg.py takes from it every predicate, every class and every closed
list.

The schema is a draft with open term requests: some of its slot_uris are not
yet in the pinned OEO or MHPO. They are written as the schema says and
counted (`missing_terms`), never a reason to stop a run.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import yaml

from docpipe import shared

HERE = Path(__file__).resolve().parent
SCHEMA_PATH = HERE / "mhpkg_schema.yaml"
# Where the refresh finds the schema in the OEKG repository.
SCHEMA_FILE = "mhpkg/schema/mhpkg_target_scenario.yaml"
# The shapes that hang on where a node sits, which LinkML cannot say (a value
# inside a target scenario is for 2024 or later): written by hand beside the
# schema in the OEKG repository, kept beside the profile as the schema is.
CONTEXT_PATH = HERE / "mhpkg_context.shacl.ttl"
CONTEXT_FILE = "mhpkg/schema/mhpkg_context.shacl.ttl"


class Shape:
    """One parsed schema: slots, classes, enums, prefixes."""

    def __init__(self, raw: dict):
        self.raw = raw or {}
        self.prefixes = {name: (iri if isinstance(iri, str)
                                else (iri or {}).get("prefix_reference"))
                         for name, iri in (self.raw.get("prefixes") or {}).items()}
        self.slots = self.raw.get("slots") or {}
        self.classes = self.raw.get("classes") or {}
        self.enums = self.raw.get("enums") or {}

    def slot(self, name: str) -> str:
        """The slot's predicate as a curie, `oeo:OEO_00370001`."""
        uri = (self.slots.get(name) or {}).get("slot_uri")
        if not uri:
            raise KeyError(f"the MHPKG schema has no slot {name!r} with a "
                           f"slot_uri")
        return uri

    def cls(self, name: str) -> str:
        """The class's curie, `mhpo:MHPO_00020007`."""
        uri = (self.classes.get(name) or {}).get("class_uri")
        if not uri:
            raise KeyError(f"the MHPKG schema has no class {name!r}")
        return uri

    def iri(self, curie: str) -> str:
        """A curie of the schema, `oeo:OEO_00020440`, as the IRI it stands
        for. An unbound prefix raises rather than defaults."""
        prefix, _, local = str(curie).partition(":")
        if not local or not self.prefixes.get(prefix):
            raise KeyError(f"{curie!r} is bound to no prefix of the MHPKG "
                           f"schema")
        return self.prefixes[prefix] + local

    def slot_at(self, iri: str) -> Optional[str]:
        """The slot whose predicate is *iri*, or None."""
        return next((name for name, block in self.slots.items()
                     if (block or {}).get("slot_uri")
                     and self.iri(block["slot_uri"]) == iri), None)

    def class_named(self, curie: str) -> Optional[str]:
        """The schema class whose class_uri is *curie*, or None."""
        for name, block in self.classes.items():
            if (block or {}).get("class_uri") == curie:
                return name
        return None

    def usage(self, cls: str, slot: str) -> dict:
        """The slot as this class uses it: its own block, the class's
        slot_usage over it."""
        block = dict(self.slots.get(slot) or {})
        block.update(((self.classes.get(cls) or {}).get("slot_usage") or {})
                     .get(slot) or {})
        return block

    def has_slot(self, cls: str, slot: str) -> bool:
        return slot in ((self.classes.get(cls) or {}).get("slots") or ())

    def required(self, cls: str) -> set:
        """The slots an instance of *cls* must carry."""
        return {slot for slot in ((self.classes.get(cls) or {}).get("slots")
                                  or ())
                if self.usage(cls, slot).get("required")}

    def ranges(self, cls: str, slot: str) -> list:
        """The ranges the slot takes on *cls*: its any_of, else its range."""
        block = self.usage(cls, slot)
        named = [part.get("range") for part in block.get("any_of") or ()
                 if isinstance(part, dict) and part.get("range")]
        return named or ([block["range"]] if block.get("range") else [])

    def enum(self, name: str) -> set:
        """The curies an enum admits (its `meaning`s)."""
        values = (self.enums.get(name) or {}).get("permissible_values") or {}
        return {(v or {}).get("meaning") for v in values.values()
                if (v or {}).get("meaning")}

    def admits(self, cls: str, slot: str, curie: str) -> bool:
        """Does *cls* take *curie* in *slot*? True for a slot whose range is
        no enum: the schema then closes nothing."""
        enums = [r for r in self.ranges(cls, slot) if r in self.enums]
        return not enums or any(curie in self.enum(e) for e in enums)

    def value_classes(self, container: str, slot: str) -> list:
        """The classes a container takes under *slot*."""
        return [r for r in self.ranges(container, slot) if r in self.classes]

    def curies(self) -> set:
        """Every class and predicate curie the schema names."""
        out = {b.get("slot_uri") for b in self.slots.values() if b}
        out |= {b.get("class_uri") for b in self.classes.values() if b}
        for name in self.enums:
            out |= self.enum(name)
        return {c for c in out if c}


def _parse(path: Path) -> Shape:
    if not Path(path).is_file():
        raise FileNotFoundError(
            f"{path} missing: `python -m profiles.kwp.vocabulary --refresh` "
            f"pulls the MHPKG schema")
    return Shape(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


# Built once, whole before any thread sees it; `forget` resets it.
_SHAPE = shared.Once(lambda: _parse(SCHEMA_PATH), "the MHPKG schema")


def load(path: Path = SCHEMA_PATH) -> Shape:
    """The schema the last refresh pulled, parsed once per process."""
    if path == SCHEMA_PATH:
        return _SHAPE.get()
    return _parse(path)


# The bounds a shape sets on a number, as SHACL names them.
BOUNDS = ("minInclusive", "maxInclusive", "minExclusive", "maxExclusive")


def _bounds_of(path: Path) -> dict:
    """{target class IRI: [(path as IRIs, bound, number)]}: every bound
    (`BOUNDS`) a shape sets on a path from the nodes of a class."""
    if not Path(path).is_file():
        raise FileNotFoundError(
            f"{path} missing: `python -m profiles.kwp.vocabulary --refresh` "
            f"pulls the MHPKG context shapes")
    import rdflib
    from rdflib.collection import Collection
    sh = rdflib.Namespace("http://www.w3.org/ns/shacl#")
    graph = rdflib.Graph().parse(str(path), format="turtle")
    out: dict = {}
    for shape, target in graph.subject_objects(sh.targetClass):
        for prop in graph.objects(shape, sh.property):
            way = graph.value(prop, sh.path)
            if way is None:
                continue
            steps = tuple(str(step) for step in Collection(graph, way)) \
                if graph.value(way, rdflib.RDF.first) is not None \
                else (str(way),)
            for bound in BOUNDS:
                number = graph.value(prop, sh[bound])
                if number is not None:
                    out.setdefault(str(target), []).append(
                        (steps, bound, number.toPython()))
    return out


_BOUNDS = shared.Once(lambda: _bounds_of(CONTEXT_PATH),
                      "the MHPKG context shapes")


def bounds(target: str, path: Optional[Path] = None) -> list:
    """[(path as IRIs, bound, number)] the context shapes the last refresh
    pulled set on paths from a node of the class *target* (an IRI)."""
    found = _BOUNDS.get() if path is None else _bounds_of(path)
    return list(found.get(target) or ())


def missing_terms(shape: Shape, terms: dict) -> list:
    """The schema's oeo/mhpo curies the pinned snapshot does not know: its
    open term requests, counted where a run reports them."""
    out = []
    for curie in sorted(shape.curies()):
        prefix, _, local = curie.partition(":")
        if prefix in ("oeo", "mhpo") and local not in terms:
            out.append(curie)
    return out
