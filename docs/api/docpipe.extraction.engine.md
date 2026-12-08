# docpipe.extraction.engine

`docpipe/extraction/engine.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

engine.py: The run does what the drawing of its flow says (owner decisions
2026-11-10 evening: "Freie Ablaufgrafik"; plan of 2026-11-10, sections 2,
9 and 10).

The flow (`flow.py`) is a tree of boxes and frames. This module walks it for
one document and does what each box says, in the order it stands; there is
no second order in the code. What a box does with an answer stays the
reading's (`addressed.Reader`): building a request, looking up an address,
the two checks, folding a value. The engine decides only which box runs
when, for what, how often and in which order:

- "each" iterates what the document settles, its fields, a field's pieces,
  the values read, a value's coordinates; side by side where it says so (one
  pool for a frame side by side whose only step is another side by side:
  each field and each of its pieces, as the reading always asked them), and
  only for the items its condition holds for.
- "round" runs its steps again, at most N times or until the supply its
  question shows is used up, and stops where its condition holds after a
  turn.
- "if" takes the first way whose condition holds, else the last.

Every request carries the id of the box that asked it (`box` in the trace,
owner decision 2026-11-10: the page counts requests per box); a request a
box asks while it reads an answer (the entry of a list, the name of a
scenario, a follow-up) is that box's.

Every step that runs is written to the trace when it is through (`step`,
owner decision 2026-11-14: "sodass eigentlich alles rekonstruierbar ist"):
its id and kind, where it ran (the field, the value, the dimension, the
piece, the round), when it began and how long it took, and what it came
to: a step passed by its condition, the way an "if" took, the turns of a
round and why it ended, the items of an "each".

A box that checks answers (`about`, an own check, `check`) stands right
after the question whose answers it checks and is applied while that
question reads them. An own check refuses an answer where its condition
holds; what it refuses is asked again with its sentence, as often as the
question's follow-ups, then stays unbacked, and is counted under
`check:<name>` (owner decision 2026-11-10: own checks are allowed in the
page; the flow the code brings has none).

Author: Felix Vossel

## Classes

### Stop

```python
class Stop(Exception)
```

The drawing holds something the run cannot do; the check of the flow
(`flow.problems`) refuses it before a run.

### Scope

```python
class Scope
```

What the run knows at one place of the drawing: the document, the
item of each frame around it, the round. An item's own values (its
answer, its supply) live in the scope of its frame's turn.

#### Scope.\_\_init\_\_

```python
def __init__(self, parent: Optional["Scope"] = None, item: bool = False,
             **values)
```

#### Scope.get

```python
def get(self, key, default=None)
```

#### Scope.has

```python
def has(self, key) -> bool
```

#### Scope.owner

```python
def owner(self) -> "Scope"
```

The scope of the innermost item: where a box keeps its answer.

#### Scope.put

```python
def put(self, key, value) -> None
```

#### Scope.used_up

```python
def used_up(self) -> None
```

The question of the innermost round has nothing left to show:
that round ends.

#### Scope.drew

```python
def drew(self) -> None
```

A question of the innermost round showed pieces of its supply.

#### Scope.child

```python
def child(self, item: bool = False, **values) -> "Scope"
```

### Doc

```python
@dataclass
class Doc
```

One reading of a document.

Fields:

- `plan: Plan`
- `counts: Counts`
- `parameters: list`
- `chunks: object = None`: None, [pieces] or {uri: [...] or None}
- `order_of: dict = field(default_factory=dict)`
- `order_fields: Optional[Callable] = None`
- `reads: list = field(default_factory=list)`: works, document fields
- `field_reads: list = field(default_factory=list)`: document fields
- `find_reads: list = field(default_factory=list)`
- `by_find: dict = field(default_factory=dict)`: (uri, owner) -> Read
- `valued: dict = field(default_factory=dict)`: id(read) -> frame
- `seen_of: shared.PerKey = field(
        default_factory=lambda: shared.PerKey("pieces shown"),
        compare=False, repr=False)`: coordinate -> seen; facts made once. Both are built by one thread whole, before another sees them (the questions of a document run in threads); they are no part of what makes two readings equal.
- `started: float = field(default_factory=time.monotonic)`
- `about: shared.PerKey = field(
        default_factory=lambda: shared.PerKey("facts of the document"),
        compare=False, repr=False)`
- `made: dict = field(default_factory=dict)`: The variables the page's steps made for the whole document (`general.put`, owner decision 2026-11-12).

#### Doc.whole

```python
@property
def whole(self) -> bool
```

Is the whole document read (no pass over a part of it)?

#### Doc.pieces_of

```python
def pieces_of(self, uri: str) -> list
```

### FieldItem

```python
@dataclass
class FieldItem
```

A field of the document asked once, or a thing it settles.

Fields:

- `key: str`: the field's uri or the settled key
- `shown: Optional[dict]`: as a request shows it; None for a
- `sentences: list`: parameter: built by the box that asks
- `numbers: bool = False`
- `listed: Optional[tuple] = None`
- `parameter: object = None`
- `settled: Optional[dict] = None`
- `found: list = field(default_factory=list)`
- `lost: Optional[str] = None`
- `asked_by: Optional[str] = None`: the id of the box that asked it
- `reads: Optional[list] = None`
- `first_source: Optional[Source] = None`: of the first request's chunks

### ValueItem

```python
@dataclass
class ValueItem
```

Fields:

- `read: Read`
- `row: Row`
- `rows: list`
- `clone: Callable`

### CoordItem

```python
@dataclass
class CoordItem
```

Fields:

- `read: Read`
- `row: Row`
- `slot: object`
- `coordinates: object`: How the spec asks a value's coordinates (`spec.Coordinates`): which are read only at the value's own passage or with the number itself.
- `before: list`
- `clone: Callable`
- `made: list = field(default_factory=list)`
- `sentence: Optional[str] = None`
- `sentences: list = field(default_factory=list)`
- `seen: Optional[set] = None`
- `ordered: set = field(default_factory=set)`
- `chunk: object = None`
- `located: bool = False`
- `seen_of: Optional[shared.PerKey] = None`
- `ways: list = field(default_factory=list)`: The rules whose second way the requests of this coordinate went through (`second_ways`), noted on them.
- `fetched: list = field(default_factory=list)`: The pieces the request at the value's own place asked to see, shown first by the search that follows it, and the pictures of figures its requests saw, each once (owner decision 2026-11-12).
- `pictures: set = field(default_factory=set)`
- `unanswered: bool = False`: A request about it got no answer in the expected form: it is not "not stated" while that request's chunks were never answered (owner decision 2026-11-13, point 1; the condition "unanswered").
- `whole: set = field(default_factory=set)`: The pieces a request of it showed whole; `seen` also holds the piece the rule `search_skips_own_piece` leaves out without showing it.

### ListSupply

```python
class ListSupply
```

The pieces a field of the document is asked over: the title page with
the first request, then the pieces in their order, a few a request. The
pieces a reply asked to see (*fetched*) come first in the next request,
beyond the pieces of the order and not counted in them; no piece is
shown twice (*seen*, owner decision 2026-11-12).

#### ListSupply.\_\_init\_\_

```python
def __init__(self, pieces: list)
```

#### ListSupply.take

```python
def take(self, size: int)
```

(first request?, pieces) of the next request, None where the
supply is used up.

#### ListSupply.left

```python
def left(self) -> int
```

### SearchSupply

```python
class SearchSupply
```

The pieces a coordinate's search shows: the pieces it was given
(*first*, shown together in the first request), then the pieces of its
order a few at a time (*ranked*, made the first time it is needed), the
pieces a reply fetched itself first in the next request; no piece twice
(`seen`, the coordinate's) unless the rule `show_twice` says it may be
shown a second time. *limit* is the most pieces the search shows (the
flow's number of chunks), *reorder* puts the pieces left in order again
with the sentence of the round: before every request where the rule
`rerank_when` says so, and where the round's sentence (*current()*) is
no longer the one the order was made with (*sentence*), so that a new
sentence from round 2 on (rule `phrase_anew`) searches with it (owner
decision 2026-11-13, point 7).

#### SearchSupply.\_\_init\_\_

```python
def __init__(self, first: list, ranked: Optional[Callable], label: str,
             limit: Optional[int] = None,
             reorder: Optional[Callable] = None,
             sentence: Optional[str] = None,
             current: Optional[Callable] = None)
```

#### SearchSupply.take

```python
def take(self, size: int, seen: set) -> tuple
```

(pieces, what they are: the supply's label or "fetched") of the
next request; ([], None) where nothing is left. The kinds of pieces
come in the order of the rule `supply_order`: those before the
ranked ones are shown together, the ranked ones only where none of
them is left.

#### SearchSupply.left

```python
def left(self, seen: set) -> int
```

### Answer

```python
@dataclass
class Answer
```

What the last question of an item came to.

Fields:

- `answered: bool = False`
- `finds: int = 0`
- `zero: bool = True`
- `other_passage: bool = False`
- `words: str = ""`
- `quote: str = ""`
- `follow_ups: int = 0`: follow-up questions it took
- `refusal: str = "none"`: why a find of it was refused

### Engine

```python
class Engine
```

The drawing *tree* of a flow done for documents with the reading
*reader* (`addressed.Reader`).

#### Engine.\_\_init\_\_

```python
def __init__(self, reader, tree: Optional[list] = None)
```

#### Engine.sweeps_together

```python
def sweeps_together(self) -> bool
```

Does a pass over a stored harvest ask the rows of a coordinate
side by side? Where the frame of values its frame of coordinates
stands in asks the values of a harvest side by side ("together"),
as the harvest asks them (owner decision 2026-12-08, "Nicht immer
messen, einfach schneller machen").

#### Engine.own_values

```python
@staticmethod
def own_values(node: dict) -> dict
```

What *node* sets for itself while it runs: its "rules", and a
box's own numbers ("own") under the names of the flow's numbers.

#### Engine.step

```python
def step(self, node: Optional[dict], **extra)
```

Read with *node*'s own values laid over those of the frames it
stands in, while it runs (`rules.STEP`); work it hands to other
threads takes them along (`runner.run_each` copies the context).
*extra* are values of the run's rules laid over them, as the pass of
a field's find step sets them (`find_again`). No node (a step of the
preparation that is not drawn): the run's values.

#### Engine.number

```python
def number(self, node: dict, key: str) -> int
```

A number setting of a box: its own value, else that of a frame
around it, else the named number of the flow as the run reads it (a
setting of the run won over the file already, `flow.in_effect`).

#### Engine.setting

```python
@staticmethod
def setting(node: Optional[dict], key: str, kind: str = "")
```

A setting of a box: its own value, else its rule's, else its
default. A box of *kind* that is not drawn (*node* None) has the
rule's or the default.

#### Engine.counted

```python
@contextlib.contextmanager
def counted(self, doc)
```

The counts of one question, apart from the counts of the other
questions asked side by side, so that what it came to (the
follow-ups it took, why its finds were refused) is its own; they
are added to the document's when it is through.

#### Engine.came_to

```python
@staticmethod
def came_to(part: Counts) -> dict
```

What a question's own counts say of its answer (`Answer`).

#### Engine.shares_of

```python
def shares_of(self, node: dict) -> dict
```

#### Engine.facts

```python
def facts(self, scope: Scope, got: Optional[Found] = None
          ) -> conditions.Facts
```

What a condition can know at *scope*; *got* is the find an own
check is looking at.

#### Engine.rows_read

```python
def rows_read(self, doc, parameter) -> int
```

How many values of the field the document's reads hold so far.

#### Engine.about_document

```python
def about_document(self, doc, plan: Plan) -> dict
```

What the document says of itself, made once per reading: its
language, its pages and its title.

#### Engine.holds

```python
def holds(self, condition, scope: Scope) -> bool
```

#### Engine.figure_facts

```python
@staticmethod
def figure_facts(source: Source) -> conditions.Facts
```

What a condition of the step that writes out the figures
knows of a figure.

#### Engine.writes_figures

```python
def writes_figures(self, node: dict, document_id: int) -> dict
```

How the step *node* writes out a figure for the kept lines
(`addressed.Transcripts`): its request, as its parts say ("ask":
None where it has no prompt to ask with), and its prompt, inputs
and answer form where they are not its preset's ("told"), which a
kept transcription is named by besides the model.

#### Engine.included

```python
def included(self, sources: list) -> list
```

The sources the document step reads: the kinds of passages of
the rule `include_kinds`, on the pages of the rule `pages`.

#### Engine.cut

```python
def cut(self) -> addressed.Cut
```

How the drawing cuts a document into pieces (its split box).

#### Engine.number_of_split

```python
def number_of_split(self, key: str) -> int
```

#### Engine.plan

```python
def plan(self, document_id: int, sources: list, transcripts=None,
         each=None, numbers=None) -> tuple
```

(Plan, Counts) of a document: its figures transcribed
(*transcripts*), its pieces cut as the split box says, then the
lists and what it settles (`prepare`).

#### Engine.prepare

```python
def prepare(self, plan: Plan, counts: Counts) -> None
```

The lists of the document and what it settles, as the drawing
says.

#### Engine.read

```python
def read(self, plan: Plan, parameters: list, chunks=None,
         counts: Optional[Counts] = None,
         order_of: Optional[dict] = None,
         order_fields: Optional[Callable] = None) -> list
```

[Read] of *parameters* in *plan*: one per field and passage it
was read in. *chunks* are the pieces read: all where None, else a
list, or {uri: list or None} per field; *order_of* {uri: [piece
key]} the order each field reads them in, or *order_fields(located
fields)* makes it where the drawing orders them (`sentences`).

#### Engine.coordinate

```python
def coordinate(self, plan: Plan, read: Read, row: Row, slot,
               counts: Counts, clone: Callable) -> list
```

One coordinate of one value asked as the drawing's frame of
coordinates asks it (a pass over a stored harvest,
`surveyed.SurveyedHarvest.sweep`): [the rows made beside it].

#### Engine.run_steps

```python
def run_steps(self, steps: list, scope: Scope) -> None
```

#### Engine.run_node

```python
def run_node(self, node: dict, scope: Scope) -> None
```

#### Engine.traced_step

```python
def traced_step(self, node: dict, scope: Scope, came: dict,
                started: float) -> None
```

A step that ran, in the trace of its document (`step`).

#### Engine.where

```python
@staticmethod
def where(scope: Scope) -> dict
```

Where a step runs, as its trace notes it: the field, the value
and its passage, the dimension, the piece and the round.

#### Engine.round

```python
def round(self, node: dict, scope: Scope) -> tuple
```

(turns, why the round ended: "used_up" its supply, "stop" its
condition held, "no_draw" a turn showed nothing of its supply, "most"
its most turns).

#### Engine.items

```python
def items(self, node: dict, scope: Scope) -> list
```

[(child scope values)] of the items *node* iterates at *scope*.

#### Engine.each

```python
def each(self, node: dict, scope: Scope) -> Optional[int]
```

The items of *node* through its steps: how many its condition
let through, None where the frame counts its own (values,
dimensions).

#### Engine.find_key

```python
@staticmethod
def find_key(claim: dict) -> tuple
```

Where and what a find is: its passage, line and cell, and its
words. A value found twice at one place has one key.

#### Engine.find_again

```python
def find_again(self, node: dict, scope: Scope, done: list,
               run: Callable) -> list
```

A second pass of a field's find step over the same pieces where
the first found at least one value and fewer than the rule
`find_again_below` says (owner decision 2026-11-17, from the
literature on reading a place several times, LangExtract 2025): the
same requests are asked again, each find holds its own quote, and
what the second pass finds joins the first's; a value found at the
same place in both passes is one value. A field that found nothing
is not asked again, and 0 for the rule asks no second pass.
*done* are the scopes of the pieces' first pass, *scope* the field's;
what comes back are the scopes of the second pass, whose finds
`after_items` keeps with those of the first.

#### Engine.after_items

```python
def after_items(self, node: dict, done: list, scope: Scope) -> None
```

What a frame does once its items are through: the finds of each
piece become the reads of their field and passage, a field of the
document its reads, what the document settles its trace.

#### Engine.hole_source

```python
@staticmethod
def hole_source(plan: Plan, item: FieldItem) -> Source
```

The passage the hole of a field read nothing of names (rule
`hole_passage`).

#### Engine.field_reads

```python
def field_reads(self, item: FieldItem, scope: Scope) -> list
```

The reads of a field of the document: one per passage a value of
it was found in, made once from what its questions found.

#### Engine.each_value

```python
def each_value(self, node: dict, scope: Scope) -> None
```

Every value of the reads at *scope* (a field's, else the finds of
the document) through the frame's steps; each read's claims become
the rows its values came to.

#### Engine.value_scope

```python
def value_scope(self, scope: Scope, read: Read, row: Row) -> Scope
```

#### Engine.slot_sequence

```python
def slot_sequence(self, parameter) -> list
```

A field's coordinates in the order they are asked: the rule
`coordinate_order` first, then the order of the spec.

#### Engine.each_coordinate

```python
def each_coordinate(self, node: dict, scope: Scope) -> None
```

Each coordinate of the value, in the order of the spec, for the
value's row and every row made beside it.

#### Engine.box_settle

```python
def box_settle(self, node: dict, scope: Scope) -> None
```

What a thing the document settles came to, kept for every
request after it.

#### Engine.box_order

```python
def box_order(self, node: dict, scope: Scope) -> None
```

The supply of the item: its pieces best first for its sentence,
the budget of them by kind, those already shown left out.

#### Engine.box_beside

```python
def box_beside(self, node: dict, scope: Scope) -> None
```

The pieces beside the value's own (as many on each side as the
rule `beside_pieces` says, 0 for none) and, where the box says so
(`own_piece`), its own piece whole between them: the request at the
value's place shows only its line and the lines around it (owner
decision 2026-11-13, point 4). An own piece the rule
`search_skips_own_piece` left out without showing it is shown here;
one a request showed whole is not shown again.

#### Engine.read_near

```python
@staticmethod
def read_near(coord: CoordItem, plan: Plan, first: list) -> list
```

The pieces where the same dimension was read for another value
of the value's table or section (`Plan.read_near`, owner decision
2026-11-17: the place that holds the scenario or the year of one
value of a table is the best first guess for the others), the one
most of them read it in first, as many as the rule
`sibling_places` says, those beside it and those shown left out.
Each value is still asked for itself, with an address of its own.

#### Engine.mention_pieces

```python
@staticmethod
def mention_pieces(coord: CoordItem, plan: Plan, shown: list) -> list
```

The text pieces that name the value's table or figure by its
label and number (`Plan.mentioning`, owner decision 2026-11-17, from
the literature on DocFS), as many as the rule `mentioning_pieces`
says, those beside the value, among its siblings or seen left out.

#### Engine.locate

```python
@staticmethod
def locate(coord: CoordItem, plan: Plan) -> None
```

The piece the value stands in, shown first so that no search
shows it again.

#### Engine.asking_of

```python
def asking_of(self, node: dict, scope: Scope, steps_after: list
              ) -> Asking
```

What a question asks with: its box, the steps after it that
check its answers (the place of a find, own checks) or are asked
inside them (a list entry, a name), and where it stands.

#### Engine.attached_after

```python
@staticmethod
def attached_after(steps_after: list) -> list
```

The steps right after a question that are applied to its
answers (`blocks.is_attached`), up to the first that is not.

#### Engine.attached_of

```python
def attached_of(self, node: dict, target: str) -> Optional[dict]
```

The step after *node*, applied to its answers, that has
*target* and is on; None where none stands there.

#### Engine.nested_node

```python
def nested_node(self, target: str) -> dict
```

The step a question inside an answer is asked as (owner decision
2026-11-12 evening, plan "modell_fragen", point 7): the one after
the asking question that has its target, else the first of the
flow, else its preset.

#### Engine.own_checks

```python
def own_checks(self, node: dict) -> list
```

[(name, condition, sentence, id)] of the own checks that stand
right after *node* and are on.

#### Engine.keep_finds

```python
def keep_finds(self, scope: Scope, parameter, got: dict) -> None
```

What a question found in its chunks (*got*: claims, asked,
failed, lost, the chunks it showed) for the frame of its item,
which makes the reads of their passages once its items are through
(`after_items`); at the top of the drawing at once.

#### Engine.reads_of_finds

```python
def reads_of_finds(self, doc, finds: list) -> None
```

The finds of a question (`keep_finds`) as the reads of their
field and passage: each value in the read of the passage it stands
in, the requests and the holes counted at the first chunk.

#### Engine.follow_ups_of

```python
def follow_ups_of(self, node: dict) -> Optional[int]
```

The box's own number of follow-ups, None for the flow's.

#### Engine.after

```python
def after(self, node: dict) -> list
```

The steps after *node* in its list of steps.

#### Engine.box_check_value

```python
def box_check_value(self, node: dict, scope: Scope) -> None
```

Each row of the value, once its dimensions are decided, held
against the text around its quotes (`reader.checking.check`). A
dimension that does not hold is asked again at once with the reason,
through the steps of the value's coordinate frame, and checked once
more; where it does not hold again it is unbacked. A value that does
not hold is read a second time over its passage and section, and is
refused as unbacked where that reading does not agree. Without a
checking the run gave its reader, nothing is asked.

#### Engine.sibling_frame

```python
def sibling_frame(self, node: dict, each: str) -> Optional[dict]
```

The frame of kind *each* beside *node* in the frame it stands in.

#### Engine.check_row

```python
def check_row(self, checking, scope: Scope, value: ValueItem, row: Row,
              parameter, coordinate: Optional[dict]) -> None
```

#### Engine.conditions

```python
@staticmethod
def conditions(plan: Plan, parameter, claim: dict) -> list
```

The conditions of the ontology a value read breaks (owner
decision 2026-11-17, from the literature on correcting extracted
facts: what breaks a condition of the ontology is read again):
"over_bound", above the most the rule `value_bounds` gives its
field, such as a share above 100 %; "part_over_whole", a part
greater than its whole among the values of the document read so
far, the whole being the value with the same entries but the one
the rule `part_of_whole` names on one axis, such as a carrier's
number above the total of all carriers. Compared in the field's own
unit (`value_target`) and on the closed lists and numbers of the
field alone, not on its free words. The value is noted for the
values read after it.

#### Engine.box_state

```python
def box_state(self, node: dict, scope: Scope) -> None
```

#### Engine.box_ask

```python
def box_ask(self, node: dict, scope: Scope) -> None
```

#### Engine.box_retrieve

```python
def box_retrieve(self, node: dict, scope: Scope) -> None
```

#### Engine.box_rerank

```python
def box_rerank(self, node: dict, scope: Scope) -> None
```

#### Engine.box_set

```python
def box_set(self, node: dict, scope: Scope) -> None
```

#### Engine.box_filter

```python
def box_filter(self, node: dict, scope: Scope) -> None
```

#### Engine.box_merge

```python
def box_merge(self, node: dict, scope: Scope) -> None
```

#### Engine.box_python

```python
def box_python(self, node: dict, scope: Scope) -> None
```

#### Engine.step_of

```python
def step_of(self, kind: str)
```

The values of the top box of *kind* (one of `AFTER`), for
the run that does it outside the engine (`runner`); no values where
the drawing has none.

#### Engine.box_document

```python
def box_document(self, node, scope)
```

## Functions

### combed

```python
def combed(plan) -> str
```

The case of `state_rules` a search that found nothing ends in: in a
document in which an earlier stage left a table or figure without content
that is no finding about the document (`holes`, owner request
2026-11-19).

### language_of

```python
def language_of(texts) -> str
```

The short name of the language the *texts* are written in, or
"other": the language of the rule `language_words` whose words they
have most of; "other" where two languages have as many, or none has
any.

### refusal_of

```python
def refusal_of(failed) -> str
```

The reason most of the refusals of a question came to, as a
condition names it (`conditions.REFUSALS`).

### compute_on

```python
def compute_on(profile=None) -> bool
```

Is the calculation after the reading on in the drawing of
*profile*?

[Back to the index](../README.md)
