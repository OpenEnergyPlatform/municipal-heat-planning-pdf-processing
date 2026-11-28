# profiles.scenarios.choices

`profiles/scenarios/choices.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

choices.py: What a scenario paper is asked once it is read (owner decisions
2026-11-25, on the OEKG's review of a bundle).

A reading asks each value at its own line. Four things only show once the
whole publication is read, and each is a question of its own to the model,
a step of the flow (`docpipe/extraction/choices.py`, presets in
`blocks.py`):

- `name_forms`: a scenario the publication prints under several forms
  ("SSP1", "SSP1 (Sustainability)") has a name and a short name; the model
  says which printed form is which.
- `description`: of the sentences read as the description of one scenario,
  the model chooses the one that says what the scenario assumes; the graph
  writes that one.
- `region_place`: words read as a region outside the list ("industrialized
  countries") are a study region of their own only where the model says
  they name a place.
- `same_names`: of the organisations, and of the funders, read under
  several names ("IIASA", "International Institute for Applied Systems
  Analysis"), the model says which name one of them; the graph writes one
  node for them, under the catalogue's name where the catalogue knows it.

Each answer marks rows and takes nothing away: `value_long` and
`value_short` on the rows of a scenario's name, `value_chosen` on the row
of a description (the scenarios it was chosen for), `value_place` on a
region row, `value_same` on the row of an organisation or a funder (the
name its group goes by). A question nobody answered marks nothing, and the
graph then writes what it wrote before these questions were asked.

Author: Felix Vossel

## Functions

### name_forms

```python
def name_forms(report, spec, fields=None) -> list
```

One question for each scenario the publication prints under more
than one form: which form is its name and which its short name. The
forms are the values of the scenario's name the rows read (the fields
the step reads, `LABEL` where it names none), each with the line it was
first read in.

### description

```python
def description(report, spec, fields=None) -> list
```

One question for each scenario more than one sentence was read as
the description of: which of them says what the scenario assumes. A
sentence read for several scenarios is offered for each of them, and
chosen for each by itself. The sentences are the values of the fields
the step reads, `ABSTRACT` where it names none.

### region_place

```python
def region_place(report, spec, fields=None) -> list
```

One question for each wording a region outside the list was read
with (`kg.UNLISTED_REGION`): whether the words name a place. Asked once
for a wording, whatever rows carry it. The regions are the values of
the fields the step reads, `REGION` where it names none.

### catalogued

```python
def catalogued(row: dict) -> bool
```

Whether a row's value is the catalogue's and not printed.

### same_names

```python
def same_names(report, spec, fields=None) -> list
```

One question for each field the step reads (`NAMED` where it names
none) the publication gives more than one name of: which of the names are one organisation (one funder).
The names are those the catalogue gave, then those the rows read, each
once; a read name with its line. The rows of the names of one thing go
by one name afterwards (`value_same`): the catalogue's where one of
them is the catalogue's, else the first read.

[Back to the index](../README.md)
