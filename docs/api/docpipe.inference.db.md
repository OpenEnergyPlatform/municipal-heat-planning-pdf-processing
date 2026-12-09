# docpipe.inference.db

`docpipe/inference/db.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

db.py – The queries retrieval needs: which vectors belong to a document, and
what text sits behind a hit. Nothing here knows what the documents are about.

Author: Felix Vossel

## Classes

### PerThread

```python
class PerThread
```

A connection that is one object to whoever holds it and a connection
of its own in every thread that uses it, opened by *open_connection*: the
requests of one turn read from several threads at once.

#### PerThread.\_\_init\_\_

```python
def __init__(self, open_connection: Callable)
```

## Functions

### connect_readonly

```python
def connect_readonly(db_path: Path) -> sqlite3.Connection
```

Open a read-only connection to a corpus database.

The `mode=ro` URI keeps the app from ever writing to the authoritative
database or taking a write lock that would contend with the batch pipeline
running against the same file.

### available_scopes

```python
def available_scopes(conn: sqlite3.Connection) -> list[str]
```

The search scopes whose embedding types the database holds vectors of,
in the order of ALL_SCOPES.

An index built through a text-only backend has no *\_vl vectors, and a
scope offered over none of them can only come back empty.

### index_model_notice

```python
def index_model_notice(conn: sqlite3.Connection, model: str,
                       sentence: str) -> Optional[str]
```

`sentence` filled in when the database records another embedding model
than `model`, the one that embeds the queries; else None.

`sentence` is the profile's wording and takes {built} and {queried}. A
database that records no model says nothing. This is for a notice: the
search is not refused, its vectors only may not compare.

### get_candidate_faiss_ids

```python
def get_candidate_faiss_ids(
    conn: sqlite3.Connection,
    document_id: int,
    embedding_types: list[str],
) -> list[tuple[int, str, str, int]]
```

Every (faiss_id, embedding_type, owner_kind, owner_id) belonging to
`document_id` whose embedding_type is in `embedding_types`, across all three
owner kinds: the sections' first, then the tables', then the figures', each
by owner, type, piece and part (the order of the table's uniqueness). Empty
list if no type matches.

Each read starts at the document's sections and goes from them to their
vectors (`CROSS JOIN` keeps that order in SQLite), so what it reads grows
with the document and not with the corpus. The planner's own order walked
every vector of an owner kind in the corpus once per document: on the KWP
corpus (505,816 vectors) 100 ms a call, 99 % of what the database did in a
node check.

sqlite3 cannot bind a list into `IN (...)`, so the placeholder list is
built per read.

### pieces_of

```python
def pieces_of(conn: sqlite3.Connection, faiss_ids) -> dict
```

{faiss_id: {"piece", "part", "page", "first_line", "last_line",
"embedding_type"}} of the vectors *faiss_ids*: which piece of its owner
each is, which part of it, the page its first own line stands on and
its own lines (owner decision 2026-11-17: a hit leads to its section or
table and to the page of its piece). {} for a database whose vectors are
of whole owners (format 1), and no entry for a vector of a whole owner.

### with_piece

```python
def with_piece(hit: dict, place: Optional[dict]) -> dict
```

*hit* with the piece its best vector is (`pieces_of`), where known.

### section_item_captions

```python
def section_item_captions(conn: sqlite3.Connection, section_id: int,
                          content: Optional[str] = None) -> dict[str, str]
```

block_id -> caption for every table and figure anchored in this section.

With the section's own text in hand a caption Stage 2 failed to link is
resolved from the sentence before the placeholder — the same rule
fetch_owner_content uses, so the name a reader sees in the section and the
title the table itself carries are one string and not two.

### annotate_placeholders

```python
def annotate_placeholders(content: str, captions: dict[str, str]) -> str
```

Name the figure a placeholder stands for: [p17_img1] → [p17_img1: Abbildung 2-3 …].

The stored content keeps the bare id, which is right for the record but
useless to a reader: the section says "wie Abbildung 2-3 verdeutlicht" and
then shows a token that could be anything. The id stays, because it is the
handle the model uses to ask for the picture itself (see request_item).

### request_item

```python
def request_item(conn: sqlite3.Connection, document_id: Optional[int],
                 block_id: str) -> Optional[dict]
```

Look up one table/figure by the placeholder id the model quoted.

Scoped to `document_id`: block ids are only unique within a document, and
p17_img1 exists in nearly every plan.

### fetch_owner_content

```python
def fetch_owner_content(
    conn: sqlite3.Connection,
    owner_kind: str,
    owner_id: int,
) -> Optional[dict]
```

Fetch displayable content + citation fields for one retrieved owner.

Returns a uniform dict:
    {owner_kind, owner_id, title, text, page_number, image_path,
     section_number, section_title, document_id}
image_path is None for section owners; for table/figure owners it is the crop
path made RELATIVE TO IMAGE_ROOT. None if the row does not exist. Raises
ValueError on an unknown owner_kind.

### document_filename

```python
def document_filename(conn: sqlite3.Connection, document_id: Optional[int]) -> Optional[str]
```

The stored PDF filename for a document (used to build the source-PDF link).

### section_segments

```python
def section_segments(
    conn: sqlite3.Connection, section_id: int
) -> list[tuple[int, str]]
```

Raw, page-tagged text segments of a section (pre-refinement provenance):
[(page_number, text), ...] in reading order, kind 'text' only. These carry
the verbatim PDF-text-layer wording a `&search=` highlight must match, which
the refined Sections.content may not. See pdf_link.locate_quote.

NB `Segments.page` is a foreign key to `Pages.id`, NOT the human page number,
so it is joined to `Pages` to return the real 1-based `page_number` the PDF
viewer's `#page=` expects.

### section_segments_geo

```python
def section_segments_geo(
    conn: sqlite3.Connection, section_id: int
) -> list[tuple[int, str, Optional[list]]]
```

Like `section_segments`, but each triple also carries the segment's stored
`bbox`: a list of [x0, y0, x1, y1] rectangles in PDF points (top-left
origin), or None. See pdf_link.best_segment_rects.

On a pre-bbox database (no `bbox` column) every rects slot is None, so the
caller falls back to the `&search=` phrase highlight. The database is
told by its columns; any other database error raises.

[Back to the index](../README.md)
