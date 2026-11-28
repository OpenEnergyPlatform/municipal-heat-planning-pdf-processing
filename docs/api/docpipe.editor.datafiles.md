# docpipe.editor.datafiles

`docpipe/editor/datafiles.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

datafiles.py: The data files of a profile that no other tab edits.

Owner request 2026-11-19, point A2 of the review of that day ("Daten eines
Profils ohne Platz in der Seite"): the regions of the scenario profile and
their spellings, the exceptions of the KWP register. A profile names them in
its `profile.py` (`DATA_FILES`): the file in its folder, what it holds
(`about`), and whether a person keeps it (`kept`) or a fetch writes it. A
kept one also says what a key has to be (`key`, a pattern) and what an entry
has to be (`value`, a JSON schema); `key_about` says in a few plain words
what a key is, for the message of a key that does not fit. A file a fetch
writes may name a kept one it `marks` (the spellings in its entries that stand
in that file's entry of the same key), and a YAML schema it `view`s as a tree
of classes and slots instead of entries (owner request 2026-11-27, points 9
and 15 of the review of that day).

Each file is one JSON object, a key -> its entry. The Sources tab lists them
and shows the entries of one; a kept one is checked and written here. A
file that changed on disk since the page read it is not overwritten, and a
written file keeps its form: the indent, the order of its keys (sorted where
the file on disk has them sorted, else as the page holds them) and its line
ends. A file a fetch writes is shown and not written: a change of it would
be gone at the next fetch.

Author: Felix Vossel

## Classes

### Refused

```python
class Refused(ValueError)
```

A data file the editor does not write, said in one sentence.

## Functions

### declared

```python
def declared(profile) -> list
```

The data files *profile* names itself, each {name, path, about,
kept, key, key_about, value, view, marks}.

### find

```python
def find(profile, name: str) -> dict
```

The declared data file *name*; KeyError for one the profile does not
name.

### schema_tree

```python
def schema_tree(raw: str) -> dict
```

A LinkML schema as the page shows it: {id, title, source, classes
[{name, uri, about, slots [{name, uri, range}]}], slots [{name, uri,
range, required, about}], enums [{name, values}]}: what the schema says,
nothing this repository adds.

### listing

```python
def listing(profile, read: Callable) -> list
```

What the page lists of each data file: its name, what it holds,
whether a person keeps it, whether it is there, how many entries it has,
and how the page shows it ("schema" for a tree, else None).

### detail

```python
def detail(profile, name: str, read: Callable) -> dict
```

One data file with its entries in the order of the file, and the
sha256 of its bytes that a save names as its base. A file viewed as a
schema carries its tree (`schema_tree`) in place of entries; one that
marks spellings carries `marks`.

### problems

```python
def problems(one: dict, entries) -> list
```

Why *entries* cannot be written as the data file *one*, each in a
plain sentence of `SAID` that says what is wrong and what is allowed:
each key that does not match its pattern, each entry its schema does not
take; [] for entries it takes.

### kept

```python
def kept(profile, name: str) -> dict
```

The data file *name* where a person keeps it; `Refused` for one a
fetch writes.

### judge

```python
def judge(profile, name: str, entries, read: Callable) -> dict
```

Everything the page shows after "Check" for *entries*, the data file
*name* as the page holds it; nothing is written.

### current

```python
def current(profile, name: str, read: Callable) -> Optional[str]
```

The sha256 of the data file *name* on disk, None where it is not
written yet: what a save is held against (the page's `base`).

### save

```python
def save(profile, name: str, entries, read: Callable) -> tuple
```

(report, bytes to write, path) of a save of *entries* as the data
file *name*; `Refused` where they are not taken. The caller holds the
file against what the page read first (`current`).

[Back to the index](../README.md)
