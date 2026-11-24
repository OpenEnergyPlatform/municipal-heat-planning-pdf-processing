# profiles.scenarios.known

`profiles/scenarios/known.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

known.py: What the OEKG already holds, so that the graph calls a node the
OEKG has by the OEKG's own IRI (owner decision 2026-11-24, on the OEKG's
review of 2026-11-23, point 4: "Aber immer alle Autoren Vergleiche etc.
genau durchführen, sodass wir uns sicher sein können, dass es dann wirklich
gleich ist").

The platform lists every bundle publicly, a GET (graph rule
`oekg_bundles_address`), each with its acronym, organisations, funders,
study reports and their authors, every node with its IRI and label. The list
is read once and kept in the upstream cache (`oekg/bundles.json`) for as many
hours as the rule `oekg_kept_hours` says. Where the platform cannot be
reached the copy kept last is read; without one nothing is matched, and the
log says so.

What counts as the same node:

  an organisation, a funder   exactly this name, runs of space aside, and no
                              other node of the OEKG of that kind under it
  a person                    the same family name and the same identity in
                              the catalogue (an ORCID or an OpenAlex author
                              id): a person of the OEKG has one where the
                              catalogue's record of a publication of theirs
                              with a DOI names them, an author of the
                              harvest where the record of their own
                              publication does (`completion.py`). A name
                              alone never is.

Bundles the harvest loaded before (their acronym ends in the rule
`oekg_own_mark`) are this graph's own earlier writing and are not compared
with. An acronym is taken over there where a bundle that is not about the
same publication has it (`acronym_taken`).

Author: Felix Vossel

## Functions

### setting

```python
def setting(name: str)
```

A graph rule of this profile, as the graph file has it now.

### cache_path

```python
def cache_path() -> Path
```

Where the list read last is kept.

### spaced

```python
def spaced(name) -> str
```

A name as two writings of it compare equal here: NFC, runs of space
one space, none at the ends. Case, accents and punctuation stay.

### own

```python
def own(bundle: dict) -> bool
```

Whether *bundle* is one the harvest loaded before (rule
`oekg_own_mark`).

### fetch

```python
def fetch(address: str, lookup=None) -> dict
```

Every bundle the platform lists at *address*, each as its own page
gives it, and the catalogue's record of every study report with a DOI
of a bundle that is not the harvest's own (*lookup*: DOI -> record or
None, `completion.by_doi` where none is given).

### bare_doi

```python
def bare_doi(text) -> Optional[str]
```

A DOI alone, lower case, without the resolver before it.

### people_of

```python
def people_of(record: dict) -> list
```

[{name, id, orcid}] of the authors a catalogue record names.

### snapshot

```python
def snapshot() -> Optional[dict]
```

The list as the platform gives it now, or as it was kept last where
the copy is younger than the rule `oekg_kept_hours` or the platform
cannot be reached; None where there is neither.

### family

```python
def family(name) -> str
```

The family name of a person, as two lists of names compare it: the
last word of letters, without accents and case.

### initial

```python
def initial(name) -> str
```

The first letter of a person's first name, compared the same way.

### same_name

```python
def same_name(one, other) -> bool
```

Whether two writings name one person of one publication's list of
authors: the same family name and the same first letter.

### table

```python
def table(found: Optional[dict]) -> dict
```

What a snapshot holds, as the graph asks it: {kind: {name: {IRI}}}
of organisations and funders, {"person": {IRI: {"label", "ids"}}},
{"acronyms": {acronym folded: {publication}}}; the harvest's own bundles
left out.

### current

```python
def current() -> dict
```

The table of the snapshot (`snapshot`), read once per file.

### use

```python
def use(found: Optional[dict]) -> None
```

Read *found* as the snapshot from now on in this process, as a test
and a probe do, or forget it (None).

### given_table

```python
def given_table() -> Optional[dict]
```

The table handed over by `use`, None where none was.

### ids_of

```python
def ids_of(rows: list) -> set
```

The identities of a person the catalogue gives on *rows*.

### same_node

```python
def same_node(kind: str, name, rows: list, held: Optional[dict] = None
              ) -> tuple
```

(IRI, why) of the node the OEKG holds that is surely the node *name*
of *kind* with its readings *rows*, (None, why) where there is none or
more than one. *held* is the table to look in, the current one where
none is given.

### acronym_taken

```python
def acronym_taken(acronym, publications: set,
                  held: Optional[dict] = None) -> bool
```

Whether a bundle of the OEKG that is about none of *publications*
(DOIs, lower case, and titles, folded) has *acronym*.

[Back to the index](../README.md)
