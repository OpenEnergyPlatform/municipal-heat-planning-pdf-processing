# docpipe.extraction.units

`docpipe/extraction/units.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

units.py: A plan's passages as numbered lines, cut into pieces of at most
as many lines as the flow says (`flow.Numbers.piece_lines`, eight by
default; owner decisions 2026-11-08 evening, both profiles).

Every request of the harvest shows lines with their numbers and the model
answers with an address, never with a copied quote: a line is `19`, a cell
of a table row `19.5` (line 19, cell 5), a stretch of lines `12-14`. What a
number names is code's to look up: the line's text is the quote, the head
of a cell's column its `head`, the passage and the page where it stands.

A section is cut first at its line ends, then at its sentence ends, a
heading a line of its own; an abbreviation ("z. B.", "S. 12", "et al.") and
an ordinal ("3. Oktober") end no sentence, and a number ("1.155 MWh") never
breaks, since a sentence ends only where a mark is followed by a space. A
table is its title lines, its head lines and its body rows, numbered in that
order from 1 (the rule under the head counts not), each body row a line
whose cells are numbered from 1; lines under the table are lines as well.
Any line that "|" divides has cells, wherever it stands: a table row, a
figure's line, a sentence (owner decision 2026-11-09). A figure is the
lines a model transcribed it into once (`transcripts`): its caption (title,
axes, legend) and its numbers, each a line of its own; else the lines of
its description.

A piece (`Chunk`) is at most as many lines of its passage as the run's flow
says (`flow.Numbers.piece_lines`), a table's
title and head lines shown with every piece of it under the same numbers. A
figure with numbers is one piece of its caption and pieces of its numbers,
each shown with the caption; a field whose values are no numbers reads only
the caption, a field of numbers only the pieces of numbers (`pieces_for`).
Every line of a passage keeps one number in every request that shows it.

A request shows besides its own passage other blocks of lines, each under a
letter of its own so that no two lines of a request share an address: the
title page `T`, the headings up to a place `H`, the plan's settings `F`, and
any other passage `A`, `B`, ... (`Shown`).

Author: Felix Vossel

## Classes

### Line

```python
@dataclass(frozen=True)
class Line
```

One numbered line of a passage: a sentence, a heading, a table's
title, head or body row, a line under a table, a line of a figure's
caption or one of its numbers.

Fields:

- `number: int`
- `text: str`
- `cells: tuple = ()`
- `role: str = "text"`: "text", "title", "head", "rule", "body", "foot", "figure", "number"

### Passage

```python
@dataclass
class Passage
```

A passage as numbered lines. *source* is what a value read from it
is checked against: the passage itself, a figure as its transcription.
*fixed* are the lines every piece of it shows (a table's title, head
and the lines under it the rule `table_foot_lines` carries, a figure's
title). *parents* are, for a row of a table indented under rows above
it, those rows, top first (`row_parents`): every piece and every place
that shows the row shows them with it.

Fields:

- `source: Source`
- `lines: list`
- `fixed: tuple = ()`
- `drawn: bool = False`
- `parents: dict = field(default_factory=dict)`

#### Passage.parents_of

```python
def parents_of(self, numbers) -> set
```

The rows the rows *numbers* stand under, where they are
indented under rows above them (owner decision 2026-11-17).

#### Passage.owner

```python
@property
def owner(self) -> tuple
```

#### Passage.kind

```python
@property
def kind(self) -> str
```

#### Passage.page

```python
@property
def page(self) -> Optional[int]
```

#### Passage.has_numbers

```python
@property
def has_numbers(self) -> bool
```

Is this a figure transcribed with its numbers, each a line?

#### Passage.title

```python
@property
def title(self) -> str
```

The table's or figure's title line, the section's heading.

#### Passage.line

```python
def line(self, number: int) -> Optional[Line]
```

#### Passage.head_of

```python
def head_of(self, cell: int) -> Optional[str]
```

The words over *cell* of a body row, top first, each once, from
the head lines with as many cells as the rows: None where none.

### Chunk

```python
class Chunk
```

A piece of a passage: its own lines (*numbers*), shown with the
lines every piece of the passage shows (*carried*, the passage's fixed
lines where not given). Two pieces are the same piece where their
passage and place are the same (`key`).

#### Chunk.\_\_init\_\_

```python
def __init__(self, passage: Passage, index: int, numbers: tuple,
             carried: Optional[tuple] = None)
```

#### Chunk.owner

```python
@property
def owner(self) -> tuple
```

#### Chunk.key

```python
@property
def key(self) -> tuple
```

What names the piece in a document: its passage and place.

#### Chunk.shown

```python
@property
def shown(self) -> tuple
```

Every line number the piece shows, in order.

#### Chunk.lines

```python
def lines(self) -> list
```

#### Chunk.text

```python
def text(self) -> str
```

Its lines as the reranker reads them, without numbers.

#### Chunk.of_numbers

```python
@property
def of_numbers(self) -> bool
```

Is this a piece of a figure's numbers?

#### Chunk.of_caption

```python
@property
def of_caption(self) -> bool
```

Is this the piece of a figure's caption alone, beside the pieces
of its numbers?

### Cut

```python
@dataclass(frozen=True)
class Cut
```

How a flow's split box cuts a document (`blocks.LIBRARY["split"]`):
a piece holds at most *lines* lines; a new piece begins where a passage
begins, unless a piece may hold several (*across*), and where the
condition *new_piece* holds for the next line (`conditions`, the line's
properties of `line_facts`). A table's title and head go with each of
its pieces (*table_head*), a figure's caption with each of its pieces
(*caption*); a figure's numbers are pieces of their own, its caption
one (*figure_numbers*).

Fields:

- `lines: int = 8`
- `new_piece: Optional[dict] = None`
- `across: bool = False`
- `table_head: bool = True`
- `caption: bool = True`
- `figure_numbers: bool = True`

#### Cut.plain

```python
def plain(self) -> bool
```

Is this the cut of every flow before 2026-11-11: pieces of at
most *lines* lines of one passage, heads and captions carried?

#### Cut.key

```python
def key(self)
```

What an order of the pieces is kept under (`addressed.order_key`):
the lines of a piece for the plain cut, as before, else every
setting.

### TooManyPlaces

```python
class TooManyPlaces(ValueError)
```

A request would show lines of more passages than there are letters
to address them by (rule `letters_others`): refused with this reason
and not left to a bare `StopIteration`.

### Address

```python
@dataclass(frozen=True)
class Address
```

What a model's address names: a block's letter ("" for the
request's own passage), a line, a cell, and the last line of a
stretch.

Fields:

- `letter: str`
- `line: int`
- `cell: Optional[int] = None`
- `last: Optional[int] = None`

### Block

```python
@dataclass
class Block
```

Lines a request shows under one letter: each the number it is shown
under, the line of its passage and the passage a quote of it cites.

Fields:

- `letter: str`
- `label: str`
- `entries: list`: [(shown number, Line, Source)]

#### Block.lines

```python
@property
def lines(self) -> list
```

#### Block.rendered

```python
def rendered(self) -> list
```

### Shown

```python
@dataclass
class Shown
```

Everything a request shows as lines, by letter: its own passage
under "" and every other block under a letter of its own, so that each
address names one line. A block of lines from several passages (the
title page, the headings, the settings) is shown numbered from 1; a
passage under its own numbers.

Fields:

- `blocks: dict = field(default_factory=dict)`

#### Shown.add

```python
def add(self, letter: str, label: str, lines: list,
        renumber: bool = False) -> None
```

#### Shown.letter_for

```python
def letter_for(self, owner: tuple) -> str
```

The letter of another passage's block: its own where it has one,
else the next free one.

#### Shown.rendered

```python
def rendered(self, letter: str) -> list
```

#### Shown.find

```python
def find(self, address: Address) -> Optional[tuple]
```

(Line, Source) the address names, None where it names no shown
line.

#### Shown.around

```python
def around(self, address: Address, minimum: int) -> list
```

[(Line, Source)] a quote of *address* is: the lines it names,
and where they are shorter than *minimum*, the shown lines of the
same passage before them, else after them (as `short_quote` for a
value).

#### Shown.stretch

```python
def stretch(self, address: Address) -> list
```

[(Line, Source)] of a stretch of lines, [] where one of them is
not shown.

#### Shown.evidence

```python
def evidence(self) -> list
```

What a quote may stand in, each citing the passage it comes
from: every shown line, and the shown lines of one passage in a
block together, for a quote of several of them (a stretch, or a
short line with the lines around it).

## Functions

### letter_title_page

```python
def letter_title_page() -> str
```

### letter_headings

```python
def letter_headings() -> str
```

### letter_settings

```python
def letter_settings() -> str
```

### letters_others

```python
def letters_others() -> tuple
```

### ends_abbreviated

```python
def ends_abbreviated(text: str, after: str = "") -> bool
```

Does *text* end with an abbreviation or an ordinal, whose point ends
no sentence? *after* is what follows the break, which completes an
abbreviation of two parts ("z." and "B."). Case does not count.

### sentences_of

```python
def sentences_of(text: str) -> list
```

*text* cut at its line ends, then at its sentence ends and before a
list item it runs on into: every piece a line, none empty.

### cells_of

```python
def cells_of(line: str) -> tuple
```

### line_cells

```python
def line_cells(text: str) -> tuple
```

The cells of a line that "|" divides, wherever it stands (owner
decision 2026-11-09: "26 JRC GECO 1.5C | Other | 11 (read off)" is
addressed as 26.1 to 26.3 like a table row); () for a line of fewer
than two.

### table_lines

```python
def table_lines(text: str) -> Optional[tuple]
```

([Line], fixed) of a table's text, None where it holds no Markdown
table with a rule under its head.

### group_row

```python
def group_row(line: Line) -> bool
```

Is *line* a row that names a group of the rows under it ("AT",
"2030"): a body row of several cells that fills its first cell only
(owner decision 2026-11-17)?

### row_parents

```python
def row_parents(lines) -> dict
```

{line number: (rows above it that it stands under, top first)} of a
table's body rows (owner decisions 2026-11-17). A row stands under the
group row above it (`group_row`), up to the next group row, and under
the nearest row above whose first cell is indented at least two places
less ("└ Erdgas" under "Wohngebäude"), and under the rows that row
stands under; a group row begins its rows afresh, so a row is not
indented under a row of the group before. A row with an empty first
cell stands under its group alone and keeps the rows above it as they
are. One place more or less is the spacing of a transcription, not an
indent.

### figure_lines

```python
def figure_lines(transcript) -> tuple
```

([caption lines], [number lines]) of a figure's transcription
(`addressed.Transcripts`, owner decision 2026-11-09): its title, axes
and legend, and each number it shows; a transcription that is one list
is all caption.

### passage_of

```python
def passage_of(source: Source, transcript=None) -> Passage
```

*source* as numbered lines: a table's title, head and rows, a
figure's transcribed lines (*transcript*, `figure_lines`: its caption,
its title first, then its numbers), else its sentences. The caption of
a figure with numbers is shown with every piece of it, as a table's
title and head are.

### chunks_of

```python
def chunks_of(passage: Passage, size: int) -> list
```

The pieces of *passage*: its lines but the fixed ones, *size* at a
time, in order; a passage of fixed lines only is one piece. A figure
with numbers is first the piece of its caption, then the pieces of its
numbers, each shown with the caption.

### line_facts

```python
def line_facts(passage: Passage, line: Line, first: bool,
               page_before: Optional[int], in_piece: int)
```

What a condition of the split box knows of the next line
(`conditions.SUBJECTS["line"]`).

### cut_pieces

```python
def cut_pieces(passages: list, cut: Cut) -> tuple
```

([Chunk] in reading order, [group]) of *passages* cut as *cut*
says. A group is a tuple of the chunks of one piece that holds lines of
several passages, each chunk the lines of one of them; a piece of one
passage is a chunk alone. The plain cut is `chunks_of`, passage by
passage.

### pieces_for

```python
def pieces_for(chunks: list, numbers: bool) -> list
```

The pieces a field reads, in their order (owner decision 2026-11-09):
a field whose values are numbers reads a figure in the pieces of its
numbers, each shown with the caption; any other field reads it in the
piece of its caption alone (title, axes, legend), whose names its
numbers only repeat.

### neighbours

```python
def neighbours(chunks: list, chunk: Chunk) -> list
```

The pieces right before and after *chunk* among a document's
*chunks* in reading order, the one before first.

### rendered

```python
def rendered(line: Line, letter: str = "") -> str
```

A line as a request shows it: its address, a space, its text.

### places_problem

```python
def places_problem(per_request: int) -> Optional[str]
```

Why a request that shows *per_request* chunks of different passages
cannot address them by the letters of the rule `letters_others`, None
where it can: for the check of the values of the flow.

### address_of

```python
def address_of(raw) -> Optional[Address]
```

*raw* ("19.5", "T3", "12-14", 19) as an Address, None where it is
none. 0 is no address: the answer that nothing shown says it.

### own_lines

```python
def own_lines(chunk: Chunk) -> list
```

[(Line, Source)] of a piece's shown lines.

### passage_lines

```python
def passage_lines(passage: Passage, numbers) -> list
```

[(Line, Source)] of *numbers* of a passage, its fixed lines first,
a row with the rows it stands under.

### title_page_of

```python
def title_page_of(passages: list) -> list
```

[(Line, Source)] of the plan's title page: every line of its first
page, else of the page the rule `title_page_also` names, each the line
of its passage (`Passage`), in the plan's order; [] for a plan with no
page. Nothing of the page is cut (owner decision 2026-11-17).

### short_quote

```python
def short_quote(passage: Passage, numbers: list, minimum: int) -> str
```

The quote of lines *numbers* of *passage*: their text, and where it
is shorter than *minimum*, the lines before it as well, and after it
where none are before, so that a quote names a place.

[Back to the index](../README.md)
