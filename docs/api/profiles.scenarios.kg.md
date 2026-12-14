# profiles.scenarios.kg

`profiles/scenarios/kg.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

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

## Functions

### node_names

```python
def node_names(regions: Path = REGION_NAMES_PATH,
               snapshot: Path = SNAPSHOT_PATH) -> dict
```

{IRI: name} of every node this graph may point at without making
it: a region by the English short name LCC gives it, an OEO term by its
label in the release the snapshot is pinned to. A file no refresh has
written names nothing.

### default_model

```python
def default_model()
```

The OEKG shapes of the last refresh, or SchemaError without one.

### has_property

```python
def has_property(klass: str, prop: str) -> Optional[bool]
```

Whether the OEKG shapes give the class (a curie) the property (a
curie); None where no shape targets the class, or there are no shapes
from a refresh.

### context

```python
def context(db_path=None) -> dict
```

What the bricks of this profile share while a graph is written: the
groups of countries a region answer may name and the names of the nodes
the graph points at.

### printed_region

```python
def printed_region(row: dict, where: Optional[str] = None) -> Optional[str]
```

The name of a study region the list did not carry, as the row's
document prints it (`value_raw`); None for any other row, and for one
whose words the model did not say name a place (`value_place`, the
step `region_place` of the flow) where the graph rule
`region_outside_list` asks for that (owner decision 2026-11-25).
*where* is that rule's value, read from the graph file where it is not
given.

### own_region_addresses

```python
def own_region_addresses(name) -> set
```

The addresses this graph gives a study region the list does not
carry, formed from the name the document prints for it as the blocks
`region` of the drawing form them: the graph's base, the folder and the
key of the block's setting `unlisted` (the preset's where the drawing
names none), the name folded as the graph folds a name
(`graph.Document.fold` and `mint`). What a refresh knows this graph's
own earlier writing in the OEKG by (`vocabulary.own_region`).

### region_members

```python
def region_members(value, groups: dict) -> list
```

The OEKG regions a region answer stands for: a country is itself, a
group its members, an out: entry none.

### own_scenarios

```python
def own_scenarios(rows, spec=None, name_in_quote: bool = True) -> set
```

The scenarios of this publication among *rows*, each by its name
(`_key`): what a row of the field of names names (`scenario_names`)
whose work was read, or settled by rule, as this publication.

Owner decision 2026-12-14, on the scenario harvest m9: the
publication's list of scenarios holds the scenarios of the works it
compares too, each under its work, and the graph made a scenario of
every entry. Of its 2,185 scenarios 70 went by
names the run itself had read as another work's alone, such as "Modern
Jazz" of the World Energy Scenarios 2016 in a chapter that presents
"Symphony 1.5C". The graph keeps this publication (owner decision
2026-11-08).

### own_in

```python
def own_in(doc, name_in_quote: bool = True) -> set
```

`own_scenarios` of the document the graph writes (*doc*, a
`graph.Document`), worked out once for it.

### scenario_names

```python
def scenario_names(row: dict, name_in_quote: bool = True,
                   own: Optional[set] = None) -> list
```

The names of the scenarios a row belongs to.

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

### names_settings

```python
def names_settings() -> dict
```

The settings of the block that names the scenarios in the drawing's
box of scenarios, as they are now.

### scenarios_of

```python
def scenarios_of(row: dict, own: Optional[set] = None) -> list
```

The scenarios a row belongs to, as the drawing's box of scenarios
names them now (`scenario_names` with the settings of its block): what
the questions asked once a publication is read go by
(`choices.py`), so that they speak of the nodes the graph writes.
*own* are the scenarios of this publication among the document's rows
(`own_scenarios`), which the block keeps to where its setting
`own_work_only` is on; None keeps to none.

### publication_key

```python
def publication_key(doc) -> Optional[str]
```

What names the publication from run to run: its DOI, else its title,
as the study report's address takes them.

### family_name

```python
def family_name(name, particles=PARTICLES) -> str
```

The family name of a person as an acronym writes it: the one word
before the comma where the name is written "Family, Given", else the
last word of the name, with the words right before it that belong to it
in small letters (*particles*, or written small: "Detlef P. van Vuuren"
-> "vanVuuren", "Emilio Lèbre La Rovere" -> "laRovere"). Left out: the
other people of a list read as one name ("A & B", "A et al."), the
marks of footnotes, affiliations and contact around it ("Nico Bauer1 ✉",
"Yi-Ming Wei a,b"), and initials after it ("Roberts H"). A name printed
in capitals is written as a name ("JENNIFER MORRIS" -> "Morris"); the
letters otherwise as written, no space between the words of it.

### clean_acronym

```python
def clean_acronym(text) -> str
```

A printed acronym as the graph writes it: the space a line break
leaves after a hyphen gone ("CD- LINKS" -> "CD-LINKS"), signs before or
after it that are no part of a name gone ("#AEO2018" -> "AEO2018"), a
bracket it opens and closes kept ("Clim2Power (C2P)"), runs of space
one.

### first_author

```python
def first_author(doc) -> Optional[str]
```

The first of the authors the graph takes for the publication, in the
order it takes them in.

### year_of

```python
def year_of(doc) -> Optional[str]
```

The year the publication came out, as the graph takes it.

### publications_of

```python
def publications_of(doc) -> set
```

What a bundle of the OEKG about the same publication would say of it:
its DOI, lower case, and its title, folded as `known.py` folds one.

### bundle_facts

```python
def bundle_facts(doc, settings: dict) -> dict
```

What the document's bundle is called, as facts of the document:
`publication`, which its scenarios' addresses start with (its DOI, else
its title); `bundle_label`, the value of the first field of the setting
`label_from` the document gives; `bundle_acronym` and `acronym_made`,
how it came about (`release_acronyms`).

### oekg_held

```python
def oekg_held(writer) -> dict
```

What the OEKG holds (`known.current`), read once per graph the
writer writes: it does not change while one graph is written.

### release_acronyms

```python
def release_acronyms(writer, doc, settings: dict,
                     held: Optional[dict] = None) -> dict
```

{document: {bundle_acronym, acronym_made}} of every document of the
harvest the writer was handed that the graph writes, worked out once:
what a probe of the same drawing writes (`Writer.fresh`) is what the
graph will hold. Without a harvest, of *doc* alone.

### acronyms_of

```python
def acronyms_of(entries: list, settings: dict,
                held: Optional[dict] = None) -> dict
```

The acronyms of the bundles of *entries*, [(document, its written
document)], as the scheme above gives them. *settings*: `acronym_from`,
the field of the printed acronym; `particles`, the words before a
family name that belong to it (`family_name`); `shared`, the form of a printed
acronym another bundle has too; `alone`, the form where none is printed;
`letters`, the letters that tell the rest apart; `against_oekg`, whether
a bundle of the OEKG about another publication counts as another
bundle.

### known_node

```python
def known_node(call) -> Optional[str]
```

The address of a node of a box of names: the node the OEKG holds
where it is surely this one (`known.same_node`), else the address made
of its name, folded, as the box has always made it.

### doi_link

```python
def doi_link(doc, prefix: str) -> Optional[str]
```

The address a publication is read at: *prefix* and its DOI, the one
the graph takes for it (`doc.chosen`), alone and in lower case as a
resolver takes it; None where no DOI is read (owner decision 2026-11-25,
on the OEKG's review of a bundle: the link of a publication led to the
bundle's own page, the OEKG holds the link of a publication as a node
of the class reference at that address).

### study_of

```python
def study_of(written) -> dict
```

What the drawing decided for one document, as plain data: the bundle,
its one study report and its scenarios, each value as the graph carries
it (`oekg_api.py` builds the platform's request body from it).

### drawing

```python
def drawing() -> dict
```

The drawing, as the graph file of this profile has it now.

### prefix_iri

```python
def prefix_iri() -> dict
```

{prefix: IRI} of the header the drawing writes now.

### always_types

```python
def always_types() -> tuple
```

The scenario types every factsheet carries (graph rule
`scenario_types_always`), as it stands now.

### box_class

```python
def box_class(box_id: str) -> str
```

The bare class of a box of the drawing.

### property_of

```python
def property_of(source: str, to: str, brick: Optional[str] = None) -> str
```

The property of the drawing's arrow from *source* to *to*, of the
one whose block goes by *brick* where it is given (`name_of`).

### fact_property

```python
def fact_property(box_id: str, fact: str) -> str
```

The property of the drawing's arrow to *box_id* that writes the
document's fact *fact*.

### normalise

```python
def normalise(name: str) -> str
```

One spelling for a name, as the drawing folds it.

### terms

```python
def terms() -> SimpleNamespace
```

The classes and properties a body names its nodes and edges with,
as the drawing has them now.

### tag_property

```python
def tag_property(key: str) -> str
```

The property a tag field of the bundle is written under.

### make_study_reader

```python
def make_study_reader(db_path: Path, extra: Optional[dict] = None)
```

(document name, accepted tuple rows) -> study dict or None: what the
drawing decides for one document, without the Turtle. A document
without a title has no study, as it has no graph.

[Back to the index](../README.md)
