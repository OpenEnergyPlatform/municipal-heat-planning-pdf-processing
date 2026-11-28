# docpipe.editor.flowtry

`docpipe/editor/flowtry.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

flowtry.py: A drawing of the flow tried on one document with made-up
answers: what each box would ask, nothing sent (owner decisions 2026-11-10
evening, section 12 of the plan).

"Try" reads a document as a run reads it, by the drawing on the page
(`extraction.engine`), with every request built in full, as it would go out
(its prompt, the parts of it the payload carries, its message), and kept
instead of sent. The answer comes from here, in one of two ways:

- "nothing": a find, and the question of a field the document has once,
  names the first number its piece prints where the field is a number
  (nothing where the piece prints none), else the piece's first word, so
  that there are values; every other answer is the empty answer of its
  request's own form (0, an empty list, an empty text, "no"): each
  coordinate goes through its whole search. It shows how far rounds and searches go at
  most. (Were the finds empty too, there would be no value to search for.)
- "first_line": every answer names the first line the request showed (its
  first number where it prints one, else its first word). It shows the
  shortest way.

Every way the run asks stands here (`addressed.Asks`): a request with
the prompt of its kind, a follow-up, a request with a step's own prompt
(its {{key}} inputs written into it as the run writes them), the writing out
of a figure; and the sentence a field's chunks are ordered by is asked from
the inputs of the step that writes it, as the run asks it
(`runner.make_seek_probes`). No embedder and no reranker are asked either:
a search orders the pieces in the document's order, which a run never does
instead of a search (owner decision 2026-11-09); the page says so. A figure
is written out only where its picture can be read, as in a run. The
document is one of the corpus database (its passages, some pages of them
where asked) or, without one, a plan made up from the examples of the
profile's spec.

The steps the run does once a document is read (`flow.ENDS`: the
calculation, the catalogue, the choices) are tried too, on the rows the
reading just made up, with the same stand-in answers (`end_steps`): each is
built by the run's own function, with the model's client and the catalogue's
look-ups put in the stand-in's place, and what it could not try is named with
why. The writing is never tried.

What comes back: per box the requests it asked and the first one in full,
the states the coordinates of the values ended in, the pieces the document
was cut into, and per kind of request the fields a request carried that its
instruction does not name (`thread.unnamed`, owner request 2026-11-19), which
the profile check refuses.

Author: Felix Vossel

## Exports

What `__all__` names, and where each name is defined:

- `MODES`

## Classes

### Refused

```python
class Refused(ValueError)
```

What cannot be tried, said.

## Functions

### example_sources

```python
def example_sources(spec) -> list
```

A plan made up from the examples of *spec*: a title page and one
section per field's example.

### empty

```python
def empty(schema: dict)
```

The answer of the form *schema* that names nothing: every key the
form requires, each empty: an empty list, 0 for a number or an address,
an empty text, the last of a choice of words (a check's "no"), the
first of several forms (the number, not "new").

### answer

```python
def answer(kind: str, payload: dict, shape: dict, mode: str,
           numeric: bool = False)
```

The made-up answer of one request, in the request's own form; a find
of a *numeric* field names a number.

### end_steps

```python
def end_steps(profile, spec, tree: list, reader, recorder: Recorder,
              sources: list, reads: list, document_id: int,
              db_path=None) -> dict
```

The steps the run does once a document is read (`flow.ENDS`: the
calculation, the catalogue, the choices), tried on the rows *reads*
made up, with the same stand-in answers and nothing sent: each as the
run builds it (`runner.make_computer`, `make_completer`,
`make_chooser`), only that the model's client is the stand-in's and the
catalogue's look-ups are kept and find nothing. {"tried": [step ids],
"not_tried": [{"id", "why"}], "rows": the rows they were tried on}.
A step the run does something at and that could not be tried is named
with the reason.

### run

```python
def run(profile, spec, tree: list, numbers, sources: list,
        mode: str = "nothing", context: Optional[dict] = None,
        db_path=None) -> dict
```

What the drawing *tree* asks of the document *sources* with the
made-up answers of *mode*, nothing sent (see the module's head);
*context* is what the document says of itself (the profile's
`document_context`), which a field's sentence request shows; *db_path*
the corpus database the document is of, which the catalogue's step
looks its index up in.

### pages_of

```python
def pages_of(given) -> Optional[list]
```

[(first, last)] of the pages *given*, None where none are (every page
of the document). *given* is the text of the page's field ("12", "3-9",
"3-5, 8"), or what the page sent before it wrote it as text: a pair
[first, last], or a list of such pairs. Anything else, a range that runs
backwards and page 0 are refused with `PAGES_NOT_UNDERSTOOD`, never
read as every page.

### sources_of

```python
def sources_of(db_path, document_id: int, pages=None) -> list
```

The passages of a document of the corpus database, those on the
pages *pages* where given (`pages_of`).

### documents

```python
def documents(db_path, query: str = "", limit: Optional[int] = None) -> list
```

[{"id", "title"}] of the documents of the corpus database for the
page's choice: every one of them, or those *query* finds: a number that
starts their id, or words that all stand in their title or file name
(case does not matter). The exact id comes first. *limit* is for a
caller that wants fewer; the page asks for none.

### title_of

```python
def title_of(db_path, document_id: int) -> str
```

The title of one document of the corpus database, its number where
it has none or is not there.

[Back to the index](../README.md)
