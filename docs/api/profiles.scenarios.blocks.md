# profiles.scenarios.blocks

`profiles/scenarios/blocks.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

blocks.py: What only scenario papers ask (owner decisions 2026-11-12: the
plan of the general blocks, point 8, and in the evening every question is
"Ask the model" with a preset): the works a publication presents, compares
or cites, the work of a value, and the entry of a scenario's name in the
document's list. The page offers the presets beside the general ones where
this profile is open (`blocks.offered`), and a flow of another profile
cannot take them.

Author: Felix Vossel

## Functions

### works

```python
def works(ask, counts, details: bool = True, each=None)
```

The works the document presents, compares or cites beside itself
(owner decisions 2026-11-08, h, and 2026-11-09): every piece asked once
which of its lines speak of another work and which line shows the rest
are this publication's own, kept for the values found in it
(`Plan.works_of`, `inherit_work`); each name of a work asked against
the document's list of works, piece by piece in the plan's order, and
each new work asked at its line for what the profile asks of a work
(the questions of the spec's `works.fields`, such as its title, its
organisation, its year; none where it lists none), side by side:
values of that work, never of this publication, which the graph does
not take. Without *details* only the list and the works of the pieces
are built, as a pass needs them for the work of its values; *each* runs
the pieces' requests side by side, the reader's way where None.

### works_for_pass

```python
def works_for_pass(ask, counts) -> None
```

The works of the pieces where their step did not run, as in a pass
over the places an earlier harvest found, the passages nobody read, or
a coordinate asked again (owner decision 2026-11-13, point 10): asked
once, for the first value that asks its work, as the drawing's step
asks them, without the details of new works; not where the drawing has
no such step or it is off. The values that wait for them hold the
run's threads, so the pieces are asked on threads of their own
(`apart`).

### apart

```python
def apart(jobs: list, run) -> list
```

*run(job)* for each of *jobs* on threads of their own, the results
in the order of the jobs (as `runner.run_each`, which runs them on the
run's threads): work that jobs on the run's threads wait for cannot
wait for those threads itself. The requests still go through the run's
one queue.

### work_of_value

```python
def work_of_value(ask, counts)
```

The work of one value (owner decisions 2026-11-09): the work of the
line it stands in where its piece's work request named one
(`inherit_work`), else asked as an entry of the document's list of
works with the value's line, the headings and the title page, the
answer the entry and the line that shows it; 0 leaves it `unstated`,
and it is never searched. What does not hold is asked again with its
reason (as often as the flow says), then stays `unbacked`.

### value_names

```python
def value_names(ask, counts)
```

The entry of the document's list each row of a value names, a new
one where it is not on the list yet (`addressed.Reader.named_value`),
asked as this step says.

### publication_title

```python
def publication_title(ask, counts)
```

What the publication is called, before its list of works is used
(owner decision 2026-12-14): the title of its record in the catalogue
where the DOI the corpus index holds finds one, and the catalogue step
then gives it as the value of the title; else read on its title page
and the pages put in front of it (Covers), first its DOI, then its
title, each a value of its field and checked as every value is, the
title of the record the DOI read finds going before the title read.
The first entry of the list of works describes this publication with
it, "this publication" alone where there is none. A field so given is
not asked again by the steps after it (`Plan.given`).

### name_forms_reply

```python
def name_forms_reply(req, size: int = 2) -> tuple
```

Which printed form of a scenario is its name and which its short
name, each by its number; 0 where the forms hold no short name.

### sentence_reply

```python
def sentence_reply(req, size: int = 2) -> tuple
```

The number of the sentence that says what the scenario assumes.

### place_reply

```python
def place_reply(req) -> tuple
```

Whether the words name a place: yes or no.

### same_names_reply

```python
def same_names_reply(req, size: int = 2) -> tuple
```

The names that are one thing, each group a list of their numbers; an
empty list where no two are.

[Back to the index](../README.md)
