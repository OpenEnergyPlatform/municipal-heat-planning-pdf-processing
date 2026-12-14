# 7. Reading the values out

## Purpose

`docpipe/extraction/` is the stage where a retrievable passage becomes a
typed value a knowledge graph can hold. Stages 1 through 6 turn a PDF into
sections, tables and figures a search can find; this stage reads those
passages against a profile's ontology contract and writes out value
tuples, a number, a class from a closed vocabulary, or a plain text
string, with its unit or vocabulary entry where the parameter has one,
and a handful of axes (which carrier, which sector, which year, which
scenario) that place it in the ontology's own terms.
`docpipe/extraction/__init__.py` names this ontology-based information
extraction, OBIE.

Nothing here is written on a model's word alone: every claim is checked
against the profile's closed vocabularies and the literal text of its
passage, and what survives carries that evidence, down to each
coordinate's own quote and source. A value the
run cannot back is refused rather than written with a gap where its
evidence should be. That is what separates this stage from a plain text
search: the question it answers is not only what the document says but
whether this run can support it with evidence, and the answer is recorded
next to the value, in a form later stages and the six passes that act on
a harvest already written can use without starting a document over.

## Position in the pipeline

| | |
|---|---|
| **In** | The corpus [chunking](chunking.md) built: the SQLite database's `Sections`, `Tables`, `Images`, `Embeddings`, `Documents` and `DocumentMeta` rows, and the FAISS index. No file under `results/` is read directly. Also a profile's validated `extraction_spec.json` (`spec.load`). |
| **Out** | One `<document>.jsonl` harvest and one `<document>.stamp.json` resume stamp per document, a per-document trace file under `trace/`, a `survey/<document id>.json` per document, the order its pieces are read in, a `transcripts/<document id>.json` per document with figures, the caption and numbers its figures were transcribed into, `query_cache.db` once per run, a `stats/<pass>-<run start>.json` and, for every file the run replaced, the copy it found under `archive/` (see Archive and stats). A `--serialize` call reads the harvest back and writes one Turtle file (a profile whose drawing asks for a strict graph, kwp, writes a second, `.strict.ttl`), feeding [the knowledge graph](graph.md) stage. |
| **Resumes on** | `<document>.stamp.json`, compared against what today's spec would produce, one key per parameter, value list, axis and slot; the whole-file spec sha stands in only for a stamp that carries none of those. The sha256 of the PDF the harvest was read from is compared too, where the stamp and the database both carry one. The model, the anchors key and every prompt are written into the stamp for a reader and are never compared. A document with no stamp is read as fully stale, never as finished, and a document one of whose requests ended on a 429 or a 5xx, timed out, was refused to the end or failed in our own code is not stamped, which the run counts as a failure and answers with exit code 1. |
| **Needs** | A served LLM reached over the network, the query embedder, the FAISS index, the corpus database, and, unless `EXTRACT_LOCATE=0`, the source PDF (`--pdf-root`) to place a quote's highlight rectangles. Unless `EXTRACT_ATTACH_IMAGES=0`, also the `images/` directory (`--image-root`) with the table and figure crops that ride along with every request. |

Extraction is the seventh of the pipeline's eight stages. [Chunking,
embedding, database](chunking.md) precedes it and is the last stage to
write anything under `results/`; from here on, a document's state lives
in the database and its stamp. [The knowledge graph](graph.md) follows,
reading only the tuples this stage accepted, never a refusal or the
spec itself.

One document, from its order to its summary row:

```mermaid
flowchart TD
    cut[Pieces: the plan as numbered lines, pieces of at most eight; each figure transcribed once per run into its caption and its numbers] --> settled[What the plan settles: its settings and its base and target years]
    settled --> order[Order: every piece ranked for each field by a reranker]
    order --> find[Find: each field in each piece, its values as addresses and words; a field a document has once, asked once]
    find --> coord[Coordinate: each coordinate of each value on its own, an address and words, or 0]
    coord -->|0, and not only the value's own place can say it| search[Search: the pieces beside it, then the pieces a sentence written for it finds, as many at a time as the flow says]
    coord --> check{Checked as answered: the address names a shown line, the words stand in it, the answer stands in the quote}
    search --> check
    check -->|does not hold| follow[Follow-up: asked again as a request of its own, with the reasons, as often as the flow says]
    follow -->|still does not hold| unbacked[Coordinate left unbacked]
    check -->|holds| fold
    follow -->|holds| fold
    unbacked --> fold
    fold{Fold: verification, quote in passage, answer in quote} -->|passes| tuple[Accepted tuple, graded A, B, C or D]
    fold -->|fails| refusal[Refusal, with a closed reason]
    tuple --> harvest[Harvest file: tuples, refusals, parameter states, summary row]
    refusal --> harvest
    harvest -. later, on demand .-> review[Review: reread the values of levels C and D]
    harvest -. later, on demand .-> topup[Top up: ask again one stamp-changed coordinate]
    harvest -. later, on demand .-> append[Append: read a parameter the spec gained, its rows follow the stored lines]
```

## Method

### Loading and validating the spec

`spec.load` parses a profile's `extraction_spec.json` into a `Spec` of
`Parameter` and `Axis` objects, refusing anything wrong: too short a
parameter description, a numeric parameter missing a unit factor, two
vocabulary labels folding to one spelling under two different classes,
or an axis naming more than one of vocabulary, enum, type or dynamic.
`SpecError` names the offending field, failing at load time rather than
partway through a batch. A
parameter carries a value type, a block with settings (`spec.ValueType`, owner
request 2026-11-14): `answer` says how the answer is given (`number`, `entry` of
the field's list, or `words`), `units` that a number is in one of the units the
field accepts (the unit question, `units_accepted`, `unit_target`), `converts`
that it is converted onto that unit (`value_target` is written), and `in_quote`
how the answer is found in its quote: a number as a printed number or by the
words it is printed with (`value_raw`), an entry as an entry, words as
themselves. The four types the program has always had are presets
(`spec.BUILTIN_TYPES`): `float` and `int` are a number with units that is
converted, `category` an entry of a closed vocabulary, and `text` words compared
verbatim rather than mapped to a class; `text` is the majority type in the
scenarios profile, 11 of its 18 parameters
(`profiles/scenarios/extraction_spec.json`). A spec may add types of its own
under a top-level `value_types`, `{name: {answer, units, converts, in_quote,
note}}`; a built-in name is refused, `units` and `converts` are for a number
only, `converts` needs `units`, and `in_quote` has to fit the answer. A field's
`value_type` is any of them. The code reads the settings and not the name
(`Parameter.is_numeric`, `is_entry`, `has_units`, `converts`,
`number_in_quote`): a number without units has no unit question and no
`unit_target`, and a number whose type does not convert keeps its printed unit
and gets no `value_target`. The built-in types leave every fingerprint as it
was; a type of the spec's own enters the fingerprint of its fields. Vocabulary labels are
compared after `fold_label`, not as raw strings. A unit is never
folded: it is read as its own coordinate, against the literal entries
of `units_accepted` (`fields.unit_slot`), and `Parameter.unit_factor`
is an exact lookup of the entry chosen, not a spelling match
(`spec.py`). A spelling table stood in for that reading once;
measured on 641 plans of corpus_m5, it let 3,324 tuples carry an entry
their wording contradicts. A unit is never refused (owner decision
2026-11-07): the model copies the printed unit into `unit_raw` and chooses the
entry it means, or `""` where none fits. A number without an entry stays read
with its printed unit and without `value_target`, flagged
`unmapped:unit:<print>`; it is no input of the compute step and not in the
graph until the list grows and a top-up asks the unit again (key `slot/unit`).
Each harvest file's summary line counts them as `unlisted_units`. An entry of
`units_accepted` is a factor onto
`unit_target` or an object, `{"factor": 1.0, "names_period": true}`, which may add
a `"target"`, the unit its factor converts onto where that is not `unit_target`
(`Parameter.target_of`); only an entry onto `unit_target` derives coordinates
from the unit (`fields.derived_by_unit`). A
parameter that is an amount over a span (`integrated`, the default) has to
say it for every entry, whether the unit names a period ("MWh/a" does,
"MWh" does not): `spec.load` refuses an entry without a true or false
statement, a bare factor or a text among them, and an entry that is a rate
(`integrated: false`) may stay a bare factor. The statement is the spec's own
word on the entry and no pattern reads a spelling any more. It reaches no
request and no fingerprint, so changing one moves no stamp key and costs no
re-read. An axis that still sets
an evidence rule is refused at load time (`spec.py`): a
coordinate is checked for its quote and its answer, wherever the
passage stands.

A spec names `coordinates` (`spec.Coordinates`, checked by
`spec._validate_coordinates`): `order`, every coordinate of the spec once, is the
order a value's coordinates are asked in, each for this value alone: nothing is
taken over for a whole table or section (owner decision 2026-11-07; see Asking a
coordinate of a value); the rule `coordinate_order` may put some first. `own_passage`
names the coordinates only the place of the value can state, asked at the value's
place and never searched (owner decision 2026-11-06), `own_value` those printed
with the number itself, whatever else answers; a coordinate is in one of them or
neither. `frame` names the coordinates of the plan's frame, the scenario and year
pair that the plan's base and target years date a value by
(`addressed.Plan`). `spec.load` refuses a coordinate missing from `order` or named
twice in it, a name that is no coordinate, and a coordinate in both `own_passage`
and `own_value`. A spec without `coordinates` stops the run (see The run harvests
from the survey). A spec with `groups` is refused with a sentence that says where
its parts are. kwp: `unit`, `what`, `subject`, `aggregation` and `role` are
`own_passage`, `qualifier` is `own_value`, `scenario` and `year` are the `frame`; the
order is `unit`, `what`, `subject`, `qualifier`, `scenario`, `year` and the other
axes. scenarios asks `work` (whether the value is this publication's or another
work's), `year_kind` (what kind of year a year is) and `scenario` (the scenario a
value refers to), in that order. A request shows a field by its `brief` where the
spec writes one, else by its description, and only a field asked once of a document
is shown in full (`addressed.field_shown`).

A spec may write a dimension once for all the fields that ask it alike:
`shared_axes` maps a dimension name to the dimension object, and a field's `axes`
entry given as the string `"shared"` (`spec.SHARED`) is that dimension
(`spec.axes_of`). Every reader of the raw spec reads the expanded copy
(`spec.expanded`), so a field asks the same of a shared dimension as of its own
copy. `spec.load` refuses a shared dimension that is no object or that no field
asks, and a `"shared"` that names none.

A parameter may say `"once_per_document": true`, which has it asked once per
document and not in every piece (see A field a document has once), and
`"takes_group": false`, which has a value stated for a group of scenarios taken
as one name and not as its members (see Words for a group). An entry of a list,
of an axis or of a parameter's value, may carry a `"group"`, which a long list is
asked by first (see Entries of a list). A coordinate's question is one line in the
spec's own words (`Axis.question`).

### Pieces and addresses

The first step of a document's harvest (`units.py`, owner decisions 2026-11-08,
both profiles). The code numbers what the model reads, and the model answers
with a number and never with a copied quote: what an address names is the
code's to look up.

A section is cut first at its line ends and then at its sentence ends, a
heading a line of its own (`units.sentences_of`). Where a sentence ends is
defined once, in `docpipe/sentences.py` (`ends`), and every cut at sentence ends
takes it from there: the numbered lines here, the halves of a list entry that
does not fit a request (`addressed.py`) and the cuts of a section that is too
long for one request of stage 4 (`refinement/split.py`). A mark of the rule
`sentence_marks` ends a sentence, with the characters of `sentence_closers`
that may close it (a quotation mark or bracket), a space, and then one of the
characters of `sentence_starts` (capitals and digits), which may be preceded by
a character of `sentence_openers` or a list mark of `bullet_marks`: the text is
cut only before a sentence start. An abbreviation ("z. B.",
"S. 12", "et al.", the rule `abbreviations`, compared without case: "Z. B." and
"z. b." are one entry; the cost is that a sentence ending in the word "no."
joins the next) and an ordinal ("3. Oktober") end no
sentence, and a number such as "1.155 MWh" never breaks, since a sentence ends
only where a mark is followed by a space. A list entry halved for a request and
a section cut in stage 4 keep to these rules as well: they are cut only before a
sentence start and never after an abbreviation. A table is its title lines, its head
lines and its body rows, numbered in that order from 1 (the rule under the
head counts not), each body row one line whose cells are numbered from 1; the
lines under a table are lines as well (`units.table_lines`). With the rule
`table_foot_lines` on (a switch, owner decision 2026-11-17) every foot line of a
table (the notes, such as "* ohne Industrie" or "Angaben in MWh/a") is a fixed line
like the title and the head: every piece of the table shows them, and so does every
request about one of its values, because what such a note says holds for each number
of the table. With the rule off a line under a table is shown only in its own piece. Every line that
"|" divides has cells, wherever it stands and not only a table row
(`units.line_cells`): "26 2019 | Erdgas | 11" is addressed 26.1 to 26.3. A row whose
first cell is indented under a row above it, by spaces or by a mark such as
"└", is shown with the rows it stands under wherever it is shown (rule
`table_parent_rows`, on in the shipped flows, owner decision 2026-11-17;
`units.row_parents`): in each piece that holds it and in every request about
one of its values, so that "└ Erdgas" says under "Wohngebäude" whose gas it is.
A row stands under the nearest row above whose first cell is indented at least
two places less, and under the rows that row stands under; one place more or
less is the spacing of a transcription and no indent, and a row with an empty
first cell stands under none. A figure
is the lines a model wrote it into once, its caption first and then its
numbers (see Transcribing the figures), else the sentences of its description. A table the layout cut at a
page break is cut alone: `lookup.continued` still marks the table it may
continue, but no request of this flow shows that table's title or head.

An address is a line, `19`, a cell of a table row, `19.5` (line 19, cell 5), or
a stretch of lines, `12-14` (`units.address_of`). A request shows its own
passage under its own numbers and every other block of lines under a letter of
its own, so that no two lines of a request share an address: the title page
`T`, the headings up to the value's place `H`, the plan's settings `F`, and
any other passage `A`, `B`, ... (`units.Shown`). The title page is every line of
the plan's first page, else of its second, and `H` holds every heading up to the
place, the nearest last. Nothing of either is cut. The rule `show_title_page` set to
`first` shows the title page with the first request a step makes in a document; a
request built only to measure one (`Plan.measuring`, a flag of the calling context
alone) records nothing as that first request, so marks other threads set stay.
`H`, `T` and `F` are numbered from 1 in the block; every line of a passage keeps
one number in every request that shows it. A text is numbered once per state of
the rules and of the step's own values (`rules.of_text`), since the same passage
is numbered again for every search that ranks it; each caller gets a passage with
lines of its own (owner decision 2026-12-08, "Nicht immer messen, einfach
schneller machen").

A piece (`units.Chunk`) is at most `piece_lines` lines of its passage, a number
of the flow (a profile that wants another number writes it into its own
`flow.json`; owner decision 2026-11-08: eight lines, and twelve only where a
probe loses values against the runs before). The vector index holds the same
pieces ([chunking](chunking.md)). A table's title and head lines are shown with every piece of it under
the same numbers, the caption lines of a figure with numbers likewise, and a passage
that holds fixed lines only is one piece. A figure with numbers is first the
piece of its caption, then the pieces of its numbers, each shown with the caption
(`units.chunks_of`); a field whose values are not numbers reads the figure in the
piece of its caption alone, a numeric field in the pieces of its numbers
(`units.pieces_for`, `Plan.pieces`). What an address a model gave names is code's
(`addressed.resolve`): the lines it names, which have to be lines the request
showed, are the quote; the passage and the page are the passage's own; the
head of a cell's column is the words over it in the table's head lines
(`units.Passage.head_of`). The model's words are checked against those lines
and are never used in place of them (see Finding a field's values in a piece).

### Transcribing the figures

A figure goes through the model once per run, before the document is read
(the preset `transcribe`, target `figure_lines`: `Engine.writes_figures` and
`targets.figure_lines` write it out, `addressed.Transcripts` keeps it, and
`runner.transcript_fingerprint` names the prompt, model, inputs and answer form it
was written with; prompt `extraction/transcribe`, owner decision
2026-11-08): its crop and its description go out, and the reply is
`{"caption": [...], "numbers": [...]}` (owner decision 2026-11-09). The caption is
the title, a line for each axis with its unit and the names on it, and a line for
each legend entry; the numbers are a line for each number with what it stands for,
as the image prints them; a number the image only draws is written with the mark
that it was read off. The lines are kept under the harvest in
`transcripts/<document id>.json`, per figure with the hash of the image and a
fingerprint of the prompt and the model that wrote them; a figure whose image
and fingerprint are those of the kept lines is not asked again, and a
transcription kept in the older one-list form is transcribed again
(`units.figure_lines` reads such a list as all caption). A figure
without an image (`EXTRACT_ATTACH_IMAGES=0`, or none stored) is not asked, and
its description stands in its place. Its image goes to no other request of the
harvest: from then on a figure is read as a table or a section is, from its
lines (its caption lines shown with every piece of its numbers, as a table's
title and head are), and what a value is checked against is that text. A value read from a
figure, whether from its lines or from its description, carries `drawn`, which
sets the flag `read_off` (`verify.verify_tuple`) and makes the value a level C
(see Trust levels). A transcription that came to nothing, or a reply that did
not parse, is kept nowhere and leaves the description in its place. The
requests are counted as `transcribe` (`transcribe_ask`).

A figure can be transcribed more than once (rule `transcribe_times`, 3 in the
shipped flows, owner decision 2026-11-17, from the literature on transcribing a
chart several times). The first transcription is asked as above and its caption
stands. Each repeat is a request of its own, at the temperature
`transcribe_temperature` (0.7), never answered from the run's cache of requests
and noted in the trace as `repeat`. `addressed.merge_transcripts` then
compares the transcriptions line by line: a line of numbers whose words without
the numbers are the same in every transcription, once in each and with as many
numbers, takes number by number the median of the values the transcriptions
print (the lower middle one for an even count), written as the transcription it
comes from wrote it. A number is read as the harvest reads a printed one, with
its sign in front (rule `sign_belongs`) or grouped by spaces
(`thousands_spaces`). Any other line stays as the first transcription has it,
a line only a later transcription has is not added, and a number that cannot
be read keeps the first one's text. Most values of a harvest come from figures,
so a misread digit that one transcription makes and the others do not is
corrected, at the price of the extra requests; a very high temperature adds
errors of its own. The kept transcription is named by the times and the
temperature as well as by the prompt and the model, so a change of either
transcribes again, and with `transcribe_times` at 1 everything is as it was.
The trace holds one `transcribed_again` event per document (figures, requests,
matched lines, numbers that differ from the first transcription's).

### The order of a whole plan

The next step of the harvest (`addressed.Orders`, `survey.py`). Every piece of
a plan is read for every field of the spec, the pieces of a figure by what the
field takes (`units.pieces_for`; owner decisions 2026-11-08 and 2026-11-09). No
request asks which fields stand in a piece: the survey that did left about 120
values of the probe of one plan never asked, because it named no field for 34 of
207 passages, and a field it did not name was not read there. What this step
decides is the order. For each field the run's reranker scores every piece of the
plan with the field's search sentences and each piece keeps its best score
(`addressed.make_order`); the pieces are read in that order, best first, and
nothing is left out for its rank. Without a reranker (no `RERANK_BASE_URL`) the
pieces of the passages the vector search finds best come first and the pieces
of the other passages follow, and without the search the plan's order stands (see Reranking a search). A reranker, an embedding or a search that
fails is asked again until it answers or the run halts (`runner.persistently`,
`runner.Persistent`) and is never replaced by the plan's order or by an empty
result: `addressed.make_order` has no fallback for a failure. One the server
refuses (a 4xx other than 429) is asked `replies` times at most (a number of
the flow, three by default) and then fails
its document, which stays unfinished for a later run (owner decision
2026-11-09).

The sentences are HyDE sentences, as a document would print the value (owner
decision 2026-11-05, `runner.make_seek_probes`). Every field gets one written for
this document by the model, from its label, description and the names of its
list, from the example the spec gives of the field where the step that writes
the sentences has the rule `field_example` on (the input `example` of the preset
`sentences`, owner decision 2026-12-14; read with that step's own values,
whichever step asks the sentence) and from what the document says of itself
(`phrase_payload`,
`document_context`: a plan's municipality, a publication's title; owner decision
2026-11-09), and its label only where no sentence could be written. Each sentence
is traced as `seek_probe` and asked in its document's turn (see The adaptive
request limit). An order kept from sentences another phrase prompt wrote is made
again (`addressed.order_key`).

The order of a document is kept in `<harvest>/survey/<document id>.json` (keys
`key`, `complete`, `answers` and `order`), the order a list of piece keys per
field (owner kind, owner id and index of the piece in its passage). It is kept
under a key over the fields with their label and description and the size of the
pieces, and a kept order is read again only where its key is today's and it holds
exactly the pieces of the plan for exactly the fields asked
(`addressed.Orders`). `answers` says which fields each passage was read for, which
the passes over a stored harvest read (`surveyed.surveyed_owners`). The trace
event is `order` (`scope`, `passages`, `parameters` and `first`, the first five
pieces of each field). The statistics count it under `order`: documents, passages
and `readings_planned`, the passages times the fields. `scripts/probe_rows.py
--documents ... --survey` builds it for whole plans, and with `--read` reads them
as the run does.

### What the plan settles: its settings and its years

What a plan says once for all its values (that it dates its figures by one
base year, that its "CO2 emissions" include the equivalents, the unit of the
consumptions in a table) and the plan's own years are asked once per plan,
before its fields (`addressed.Reader.settled`, owner decision 2026-11-08). The
spec names them in its block `plan_fields` (owner decision 2026-11-10; before, the
profile's Python held them), each `{name, means, sentence}`:
`settings`, `base_year` and `target_year` (kwp names all three, scenarios the
settings only). An entry says what it is with `kind` (`settings` or `year`) and,
for a year, its `state` (`base`, `target`, any other word), so a key is free
(owner request 2026-11-14); the three keys say it by their name where the entry
does not (`spec.plan_field_kind`, `Spec.plan_field_of`). A spec has one field of
each kind and, for a year, of each state. A field under a key of the spec's own
is asked after those the rule `settled_fields` names. Each is asked as a field a document has once is (see A field a
document has once): the title page and the pieces a search with the field's
sentence finds best.

The settings are the lines the answers address. They are shown to every
request about a value's coordinates under the letter `F` and to the list
requests as `settings`, so that an answer may quote one and an entry may depend
on one (emissions given in CO2 equivalents). No setting is checked beyond what
every answer is checked against, and none names the coordinate it serves.

The years are every year the words of the base-year or the target-year answer
print, each with the line as its quote and its state (`base` or `target`,
`plan.bases`; a year both asked states give stays under each). They are shown to two requests only, the list request for a year whose words
print none and the last question of a year nothing found (see Asking a coordinate
of a value). The key `of` of the plan field of a year names which frame pairs are
the plan's own state and its target (owner decision 2026-11-10; until then the
profile's Python said it): kwp's `base_year` has `{"scenario": "status_quo"}` and
its `target_year` `{"scenario": "target"}`; scenarios has none, and a plan field
without `of` has no years of that state. `of` is allowed only at the two year
fields (`spec.YEAR_FIELDS`) and is checked strictly (`spec._validate_of`): each
coordinate has to be one of `coordinates.frame`, and each entry a key of its list in
every field that carries it. It is in no fingerprint and reaches no request. Only
the passes over a stored harvest (`--top-up`, `--top-up-open`) read it, through
`runner.year_states_of` and `topup.named_years_of`; a run that reads a document
asks the document its base and target years (the step "settled") and does not
read the rule. The trace event is `settled` (`settings`, the
number of lines, and `base` and `target`, the years).

A value's table sometimes names no year at all, only the plan's word for its own
state ("Basisjahr", "Ist-Zustand", "Bilanzjahr") or for its target ("Zieljahr").
A year answer whose quote carries the plan's word but not the number reads when
the number is one of the plan's years (`pipeline.named_year`, owner decisions
2026-09-22, 2026-10-06 and 2026-11-07): the model chooses among them, which state
the word means and which of several target years is its reading and is not
checked, and a year that both states hold is cited from the base state.
`merge_field` cites the line of the years request for the number, window
`["base_year", <index>]` or `["target_year", <index>]`, and keeps the row's own
line as `<axis>_link_quote` and `<axis>_link_source`.

A number carries `subject` (kwp spec): what tells it from its neighbours beyond
the other coordinates, in the plan's words, such as a building age class, a zone
or a network. It is read from the value's own place alone and names no node by
itself: only where different numbers meet on one identity does it split them
(`wording_key`, `profiles/kwp/kg.py`). A share carries `whole`, what it is a share
of. A number of a table row carries `head`, the words over its column
(`units.Passage.head_of`, put on the value by code when its cell is known): it
stays on the tuple and tells two numbers of one row apart in the graph
(`wording_key`). What still disagrees after the wording, rounding and trust stays
in the full graph as a node of its own, marked as contested, and stays out of the
strict graph (owner decision 2026-11-02).

### Finding a field's values in a piece

The reading proper (the preset `find` of "Ask the model", target `values` with
`keep: now`: `targets.values`, `targets.at_once`; prompt `extraction/find`, owner
decisions 2026-11-08). Every field is asked of every piece, best first
(see The order of a whole plan), one request per field and piece. The request
shows the field, what a value of it is (its `brief` where the spec writes one,
else its description), the headings up to the piece (`H`) and the piece's lines
with their addresses, and nothing else; a field with a list shows the list too
(see below). The reply is
`{"found": [{"at": ..., "words": ...}]}`: one entry for each value, its address
(the cell where the value stands in a cell line, else the line, a stretch where
it runs over several) and its words, the value alone, told cleanly (see
"Value and quote are apart"); an empty list says
the piece holds none. Every request that finds values (the presets find, docfield, works) shows
two example replies in its prompt: one with a find at the request's own first line
(a cell where that line has cells) and one with no finds
(`addressed.find_example`; the prompt places `{{example}}` and `{{nothing}}`,
`runner.system_text`).

A field with a list (value type `category`: a scenario's type, a study's
descriptor, sector division, sector, technology) is asked with its list in the find
and the docfield request, and the reply names the entry's number beside the
address and the words: `{"found": [{"entry": n, "at": ..., "words": ...}]}`
(`addressed.listing`, `Reader.listed`; owner decision 2026-11-09). A list is shown with every entry and what each means ("(means: ...)",
`Reader.list_of`). A list request that does not fit the window is asked in parts,
each entry under its number in the whole list: no part names an entry, the answer
is none; one names one, that one is the answer; several name entries, one more
request is asked over those entries. A list line split at its sentences shows, in
every fragment that does not begin with the entry's name, `<number> <name>
(continued): <fragment>`, and the words count in the room (`addressed.entry_picks`).
A list that cannot be split to fit ends that entry question as `too_long`, counted
and logged with the parameter, the coordinate and the wording; the run goes on. A number that is no
number of the list is `not_an_option` and is asked again in the follow-up. A find with its number needs no list request; a
find that names a group asks the member in a list request that shows only that
group's entries (see Entries of a list). No code reads a number by its place, and a table is read
like a section (owner decisions 2026-11-04 and 2026-11-05).

What the answer names is looked up and checked (`addressed.resolve`). An
address that names no line or cell the request showed is `not_an_address`;
words that do not stand in the line or cell they name, compared with the
whitespace, ligature and quotation-mark fold of `verify.flat` and without case,
are `words_not_in_line`, unless they stand there with what the rule
`answer_leaves_out` lets them leave out; words left empty are the cell's, or the lines' of a
stretch, and a single line without a cell needs words. Where the address names
a row and only one of its cells holds the words, the cell is that one. A number
is its words' one number, with its printed sign (`addressed.number_of`: "750.940
kWh" is 750940, "-1.155" is -1155, "800 / 750" and "2019 bis 2021" are none), so
a cell the model gave for two numbers is refused as `words_not_in_line` and
asked again. What does not hold goes back as often as the flow says (`follow_ups`,
once by default), each time in one request of its own, with its reasons (see
Asking again: follow-ups); what holds after that is
taken, what still does not is left, and both are counted per reason.

A value that holds becomes a claim (`Reader.claim`): the number or the words,
`value_raw`, its quote, its address `at` (the passage, the line, the cell,
the last line of a stretch) and, where it stands in a table cell, `head`. Its
quote is the line itself, the lines before it as well where one line is shorter
than the rule `quote_min_chars` (`verify.min_quote_chars()`), so that a quote names a place
(`units.short_quote`); a table row's quote is the row. A free-text value is its
own wording (`verify.wording_of`) and is not asked twice. A value of a list
field is the entry its find named, or `""` where it named none; a find that named a
group, or no number, asks the entry in a list request of its own (see Entries of a
list), and the fold keeps such a wording without an
entry (`unmapped:value`) as it does everywhere. A value is what its field asks
for and never a coordinate's answer: the year of a number is a coordinate, not a
value.

The check of a value is the harvest's own and comes afterwards, in the fold: its
quote stands in the passage the request showed, and its number stands in its
quote. Several finds of one line are several values, each its own claim; the
same value named again (same line, cell and words) is no new value. A value
that stands in the transcription of a figure is checked against that
transcription (`Passage.source`). The claim joins the batch of its field and
passage, so that the fold checks it there (`pipeline.route_claims`); a value read
twice from two pieces is one node in the kwp graph, which merges repeats.

A piece whose answer did not fit its room is asked again in halves of its own
lines, each with the lines every piece of its passage shows, until a single line
is a hole of its own (`targets.at_once`, halves by `Reader.halves`; owner decision 2026-09-12: a request is
split, never its answer rescued). A request that came to no reply leaves a hole
for its field and passage, `cut_off` where it did not fit and `no_answer`
otherwise, and the other pieces are read (`reading.Read.lost`,
`surveyed.taken_of`). A field with no value
in a passage and a piece of it that came to no reply is `unread` there, with the
first reason, and is not a plan that seems silent (`trust.parameter_states`).

A field a document gave few values for is read a second time (rule
`find_again_below`, 3 in the shipped flows, owner decision 2026-11-17;
`engine.Engine.find_again`). Where the first pass over a field's pieces found at
least one value and fewer than that many, the same requests are asked again over
the same pieces, and what the second pass finds joins the first pass's finds: each
find keeps its own quote, and a find at the same place (passage, line, cell and
words) in both passes is one value. A field that found nothing is not asked
again, since the document most likely does not carry it, and 0 asks no second
pass. The rule `find_again_way` says how the second pass asks: `generous` (the
standard) with the second wording of the find prompt, which asks for every value
the shown lines print, also where the model is unsure, each value it names being
checked like any other; `same` with the words of the first pass, which at a
temperature of 0 mostly answers the same. The first pass always asks in the
standard way, and the second pass is never answered from the run's cache of
requests. The trace notes it as a `second_way` event per field (finds of the
first pass, finds added, requests) and marks each request of it.

A parameter with the axis `qualifier` in kwp (approximate, at most, at least,
range low or high) reads it with the value (owner decision 2026-11-06). The two
ends of a range are linked by code, not by the model (`reading.link_ranges`,
tuple key `range`), and the compute step gives a number it works out the qualifier
of the rows it used (`profiles/kwp/compute.qualified`).

### The numbers no field took

Every number of a table or figure that no field's question took is counted, and
then asked which field it is (owner decision 2026-11-17, from the literature on
reading numbers: find every number, then see which no question took).
`addressed.numbers_untaken` goes over the plan's tables and figures after the
find steps. A number is a cell of a table row, or a line of a figure's numbers,
that prints a number other than a year (`addressed.printed_numbers`); a value
takes the cell its address names, or else the numbers of its line that print its
words, and a figure's line it stands at. Per kind (tables, figures) the passages
with numbers, their numbers and those no value took are written as the trace
event `untaken` per document, with the passages that have any, most first, and
`stats.py` sums them as `numbers_untaken`: it says where values may be missing
without a gold list.

The step `assign` (preset `assign`, target `assigned`, prompt
`extraction/assign`, rule `ask_untaken`, on in the shipped flows) asks for each
such number which field it is. The flow draws it as the frame `untaken_numbers`
between the find frame and the values frame: a loop over the variable `untaken`
(`addressed.untaken_items`, one item for each cell of a table row, one for each
number of a figure's line), side by side. The request shows the number's line
under the head of its table, the headings above it and the numbered list of the
spec's fields that read numbers; the reply is `{"entry": n}`, the number of the
field or 0 for none. An answer outside the list is `not_an_option` and is asked
again with its reason. Where a field is named, the number becomes a find of that
field at that address (its line and cell, the number as printed, its line as the
quote), is checked as every find is, and joins that field's finds of its
passage, so the values frame reads its coordinates and applies its checks like
those of any other value. The step costs one request for each such number, and a
plan with many cost or area tables has many; a profile without the prompt
`assign` asks nothing (`addressed.OPTIONAL`), and `ask_untaken` off leaves the
numbers unread. The trace event is `assigned` per document, summed by `stats.py`
as `numbers_assigned` (numbers asked, those that named a field, those that named
none). The step asks a number for its field, where the find step asks a field for
its numbers.

### A field a document has once

A field the spec marks `once_per_document` (a publication's title, its authors,
its organisation; kwp: the planning organisation) is asked once per document,
never per piece (the preset `docfield`, target `values` with `keep: gathered`:
`targets.gathered`, prompt `extraction/docfield`, owner decisions
2026-11-08 and 2026-11-09): the first request shows the field in full (its whole
description) and the title page (`T`); the pieces are those the search finds best
for the field's sentence, the run's budget of them (`search_pieces`, by kind as in
the search below: the box `order`, `Reader.shown_order`), `search_per_request`
to a request, and every find that holds is kept. A field with a list reads
`listed_field_factor` times the budget and shows its list, whose entry a find
names (see Finding a field's values in a piece). The reply is a list of finds, as
in the find request, and an answer that does not hold goes back as often as the
flow says (`follow_ups`). The three numbers are the flow's; where a setting names
one of them, the setting wins (see The flow file). In the scenarios profile the four study fields (`study_descriptor`,
`study_sector_division`, `study_sector`, `study_technology`) are `once_per_document`
as well. Each value found is a claim and is asked
its coordinates, like any other. A field nothing came of is a read without values,
`unread` with its reason where a request came to nothing. The trace event is
`docfield` (`parameter`, `values`, and `why` where a request came to nothing); the
statistics count `asked_once`. Asked among forty other rows, the same were left out:
in one probe the title in 17 documents, the abstract in 132 of 164.

### Asking a coordinate of a value

Every found value is then asked its coordinates (the frame of each coordinate and its step, the preset `coord`, target `dimension`
with `where: own`: `targets.at_own_place`, prompt
`extraction/coord`, owner decisions 2026-11-05, 2026-11-07 and 2026-11-08): each
on its own, one request for each, in the order of the spec's
`coordinates.order`, side by side with every other value. A request has no
history. Every coordinate is asked, scenario and year included, each for this
value alone: nothing is taken over from its table or its section, no coordinate is
read once for a whole table, and no request shows a pair (owner decision
2026-11-07). A coordinate the parameter lacks is skipped (`reading.slots_of`,
`reading.in_order`). The unit comes first for a number: the model copies
the printed unit into the words and the unit's list request chooses the entry of
the parameter's list, or `""` where none fits, and it is never refused. A
coordinate the spec derives (a `derive` block; kwp's `aggregation`) is
asked like the others, and is derived only where no request read it
(`fields.derives`, `fields.apply_derived`): the run does that once the reading is
done (`surveyed.derive_left`), `--top-up` after its sweep. `derive` is
`{"from": "unit", "value": ...}`, the entry every accepted unit fixes, or
`{"if": condition, "value": ...}`, the entry that holds where a condition about
the reading is met (owner request 2026-11-14; rows about the subject `reading`
only, no comparison that needs the graph: `spec.reading_condition_problems`,
`fields.derived_by_condition`, `fields.reading_facts`). A coordinate derived
under a condition takes the value's own quote and no wording.

**What the request shows** (`addressed.show_value`): the value, its words and its
address; its own place, which in a table is its row with the table's title and
head and in a section the sentences before and after its line; the headings up to
it (`H`, every heading up to it, its own last: `lookup.sections_up_to`; the work
coordinate is shown none); the title page (`T`); the plan's settings (`F`); the
field with what it means; the question of the coordinate (the spec's one
sentence); and `known`, what the value has read so far in the plan's words
(`runner.row_context`, the unit left out). Nothing else: a value or a coordinate
can only come from what the request shows, and whatever it shows may be quoted
(owner decision 2026-11-05).

**The answer** is `{"at": ..., "words": ...}`: the address of the line that says
the answer and its words, or `0`. A coordinate that may name several things (`several` on a list
axis, or a `merged` axis of names) answers `{"found": [...]}` and gives one row per
entry, each with its own address, checked on its own. The line the address names is the quote of the coordinate, the words are its
answer; `merge_field` checks them as it checks every answer: the quote stands in
what the request showed, long enough, and the answer stands in the quote; a
closed list's answer is one of its entries, found by the entries' list request
(see Entries of a list). An answer that does not hold goes back once, with its
reasons (see Asking again: follow-ups), and then ends `unbacked`.

**What a `0` leads to.** A coordinate whose own place does not state it goes on
to the search (see Searching for what a value's place does not say), which goes
with a sentence a request of its own writes (the preset `phrase`, target `sentence`), unless only
the place of the value can say it: the coordinates the spec names under
`coordinates.own_passage` or `coordinates.own_value` (owner decision 2026-11-06; kwp: `unit`, `what`,
`subject`, `aggregation` and `role` are `own_passage`, `qualifier` is `own_value`)
are never searched and end `unstated` where their place does not state them. A
number's year still open after the search is asked last with the plan's years:
the line of the value's place that names the plan's word for its state, and the
entry of the years the plan's settings gave (kwp's preset `last_year`, target
`plan_year_of_value`, `profiles/kwp/blocks.py`; its reply is
`{"at", "words", "entry"}`).

**A year.** The model looks for a year first, and the plan's years are shown only to the
last question of a year and to the list request below (owner decision 2026-11-07); a year is read where its number stands in its
quote. A year is a number in the rule `year_range` (see Numbers, years and
per-document lists). A year whose words print none, the plan's word for a state
alone, is asked among the plan's years (`Reader.plan_year`, a list request, the
preset `plan_year_words`, target `plan_year`). A year the plan states for a span ("im Mittel der Jahre 2019
bis 2021") is answered with its first year, and `until`, its last
(the words and dashes of a span are the rules `span_words` and `span_dashes`, built into `addressed`). The run makes one row per distinct year of the span (owner
decision 2026-11-07: "als ca. für jedes distinkte Jahr erfassen"): the first and
the last year are READ, each with the quote that prints it, the years between are
DERIVED from the span, and every row takes the marks the profile names where it
read nothing of its own (the rule `span_marks`, kwp `{"qualifier": "out:approximate"}`,
"ca."; `reading.span_rows`).

**A value read as no value of its field.** An axis with a list may name the entry
a value must have to be a value of its parameter at all, under the spec key
`"keep"` (`spec.Axis.keep`, owner decisions 2026-11-07); the spec refuses one that
is no entry of the list. The scenarios profile has two: the kind of a scenario
year, "scenario year" (OEO_00020097) or "other year", and the work of each of its
thirteen publication and study fields, "this publication" or "another work". Each
stands first in `coordinates.order`, so it is its value's first coordinate. A value read with
another entry (`fields.kept` False) is asked nothing after it, its other
coordinates `out_of_slice` (the way `closed` of the default drawing, a state box set to `out_of_slice`); a value whose entry stays open
asks the coordinates after it. A pass over a stored harvest asks a coordinate
knowing those asked before it, as the run does, so a condition on them holds there
as well (owner decision 2026-11-13). The graph takes a value only where every such entry
is read as the one to keep (`fields.in_parameter`; the graph's document condition `kept_coordinates`); the others stay
in the harvest and are counted among what is not in the graph by choice. Nothing
asks the field's values again after such a value.

**The quantity.** The coordinate `quantity`, where the spec's list is closed, is
chosen from the words the value was read with: its own designation (`what`, where it
was read), the head of its column and its unit go to the list request
(kwp's preset `quantity`, target `quantity`, `Reader.quantity`; owner decision 2026-11-08), and the line that holds the
designation, else the value's own, is its quote.

A coordinate's `value_raw` is asked only where the coordinate is a closed list or
a number (`fields.wording_asked`); a free-text answer is its own wording, and the
row keeps it beside the answer as `<coordinate>_raw` (`pipeline.merge_field`, owner
decision 2026-11-06). The parameter is shown by its `brief`, a paragraph on what a
value of it is, where the spec writes one, else by its description; a field asked
once of a document is shown in full (`addressed.field_shown`).

A free-text coordinate or value the spec marks `merged` (`"merged": "<kind>"`,
owner decisions 2026-11-06; scenarios marks the `scenario` axis and the value of
`scenario_label` `"merged": "scenario"`) is read as the document prints it, the
name with its line as its quote, as any free-text coordinate, and then asked
against the document's list of names (see The document's lists of names). The
spec refuses `merged` on anything but a free-text axis or a free-text value. A
value stated for several names is one row per name, each checked on its own;
asked for one name only, a value of several scenarios was left without one: on
one paper the scenario of a year was read 48 times instead of 129.

An axis with a list may say `"several": true` (`spec.Axis.several`,
`fields.Slot.several`, owner decision 2026-11-07; the spec refuses it on an axis
without a vocabulary): a place that names several entries of the list for one value
("Fernwärme + Gas-NT") gives one row per entry, each with its own address and
checked on its own, like a name of a `merged` coordinate. kwp marks `carrier`,
`sector` and `technology` of the five parameters that have them; scenarios marks
none.

An axis of names may list entries beside them under the spec key `"beside"`
(`spec.Axis.beside`, owner decision 2026-11-07), written uri to labels like a
vocabulary, with a definition; only a `merged` axis may, and only with keys starting
`out:`. The names request shows each entry with its meaning ahead of the names
(`fields.beside_names`). An answer naming the entry is stored as the `out:` key
(`pipeline.merge_field`, `pipeline.answer_in_quote`), with its wording in
`<axis>_raw`. A name stays a name: its own line must print it. The scenarios
profile lists two: `out:status_quo`, the way kwp's closed list has "Bestand", and
`out:several`, for a value stated for several scenarios that the text shown does
not name one by one (see Words for a group).

The reasons an answer does not hold are those of `schema.DROP_REASONS`: the
harvest's own and the two of an address, `not_an_address` and `words_not_in_line`.
A coordinate whose own request came to no reply is searched on like any other the
shipped flows have not read (owner decision 2026-11-13) and, where nothing else
closed it, ends `unanswered` (the state step `no_answer`); one that has no state
after every request ends `unanswered` as well (`pipeline.mark_unanswered`).

### Entries of a list

A wording that has to be one entry of a closed list is asked in a request of its
own (the preset `list`, target `entry`, a question asked inside the answer of
another: `Reader.entry`, prompt `extraction/list`, owner decisions 2026-11-08), once
per document, field, coordinate and wording, whichever value it stands with
(`Plan.lists`): the words, the question of the coordinate, the lines the words
stand in (and the title of their table), the plan's settings, and the list, each
entry under a number with what it means (`means`: the spec's `gloss` where it has
one, one line in the profile's language, else its English definition,
`fields._options`). The list is shown as it is, each entry by its name and what it
means and never with how the document named it before (owner decision 2026-11-09).
The request also says what the list holds (`holds`, `Reader.list_holds(kind)`: for the kind
`work` the spec's `works` name and meaning, for any other kind the label and short meaning
of the field whose `merged` is that kind; left out where no field reads such names, so
KWP's requests are unchanged; owner decision 2026-11-14). Without it the value itself (a
region, a year, a description) was taken as the scenario of a scenario-level value and made
a new scenario. The scenarios profile's coordinate question for `with: value` says that
words which only repeat the value are no answer (asked for the scenario of the region
"Asia", "Asia" is the value, not its scenario), the names prompt's 0 line names a region
beside a year, a number, a unit, a source note and a whole sentence, and the document-field
prompt says an entry is chosen by its meaning, also where the words differ from its name.
A value of a field with a list does not come to this request where its find named
the entry (see Finding a field's values in a piece). The reply is `{"entry": n}`, the number of the entry, 0 for
none, or a list of numbers where several may be meant (`several`). A list is shown with every entry and what it means, and a list that does not fit
the window is asked in parts as under Finding a field's values in a piece. Entries
may carry a `group` in the spec (an entry object may say `"group"`;
`fields.Option.group`); a find that names a group asks its list among that
group's entries only. A number that is no number of the list is asked again with the
reason `not_an_option` and then leaves the coordinate without an entry, which the
check ends as it ends any answer off its list. The unit is such a list, so is the
value of a category parameter and the quantity; so is the choice among the plan's
years of a year whose words print none. The prompts of kwp are German, those of
scenarios English. The axis fingerprint holds the gloss and the parameter's the
brief, so changing either moves the key of that question only.

### The document's lists of names

A coordinate or value the spec marks `merged` is read under the name the document
prints (an `out:` entry beside the names is no name and is not joined), and one
thing has several names: "the Zero Carbon scenario" in a sentence, "LCEO Zero
Carbon" in a table; one name can also stand for several things ("the EC LTS
scenarios"). The scenarios profile keeps a list of the document's scenarios and a
list of its works, built piece by piece while the document is read (`addressed.Names`,
`Reader.name_of`, the preset `name`, target `name`, a question asked inside the answer
of another; the scenarios preset `names`, target `value_name`, asks it for each value;
prompt `extraction/names`, owner decisions 2026-11-08). The
steps of the older flow, the request over all names, the embedding of every name
with its neighbours and the request that put the names together after the compute
step, are gone, and so is the matching of two wordings by their spelling.

A name is asked against the list so far: the request shows the name, the lines it
stands in, the work the value belongs to, and the list, each entry under its number
(the entries of a work under that work, "work: name"), with the entries beside the
names first, each with what it means. Where the rule `names_list_lines` is on (the
default; owner decision 2026-11-25) an entry of the document's list stands with the
line it was first read in, `1 REF (line: The reference scenario (REF) assumes current
policies.)`, so that two printed forms of one name are seen to be one; an entry read
without a line stands bare (`Names.shown`). After the names stand two fixed
entries, each under its number with what it means (`fixed_entries`, owner decision
2026-12-14): one for a name not on the list yet (`NEW`, the phrases `name_new` and
`name_new_means`), one for words that name nothing of the list's kind (`NONE`,
`name_none`), the second where the rule `name_may_be_none` is on. The reply is
always the number of an entry (`{"entry": n}`; a list of numbers where the field
takes a group, see Words for a group): the number of the first makes a new entry
of that name and work; with the number of the second (a source note, a year, a
number, a sentence) no entry is made, the value stays read with an empty note
(`value_means: []`, `scenario_means: []`) and the graph makes no scenario of it
(`profiles/scenarios/kg.py` `scenario_names`; owner decision 2026-11-09); a name
never asked keeps its own scenario. The words a value gives for a dimension that
goes by the list (`answers`) become no new entry where the rule
`names_new_from_coordinates` is off, the default: their list shows no entry for a
new name, and its entry for none, always shown there, says that the words name
none of the entries. What the same words were answered as a name holds for them. A new name whose work stayed open becomes an
entry of no work (work 0), not of this publication. A name is an entry where both name the same thing, a short and a long
form of one scenario, the same work cited twice; the same name in another work is
another entry, and two equal names of two works are two entries (nothing is merged
by its spelling); words such as "this report" or "we" name this publication. A name
is asked once per document, work, wording and kind (`Names.asked`). An answer that
is no number of the list, 0 and the word "new" among them, is asked again
(`name_not_listed`). A name the reply calls new is
asked once more, against the list as it is then, where the list has grown since the
request was built (two names asked at the same moment); the rule
`names_new_asked_again` (default on) switches that, the second request carries
`repeat: 1` in the trace, a name it still calls new becomes an entry, and new
entries are added one at a time. An entry belongs to the
work its value was read for (`Reader.work_of`): the list shows each entry under its
work, and the same name in another work is another entry.

The values of a field that is a name (a `merged` value, a scenario's own name) have
their coordinates asked before those of every other field of the document
(`Reader.__call__`), so the list is there when the other values need it. A row keeps its name and gets the entries it means under
`<coordinate>_means` (`scenario_means`), `value_means` for a merged value. The
harvest schema declares `_means` for merged slots only, and the key travels with its
coordinate wherever one is carried: the evidence keys of a row (`runner._EVIDENCE`),
the slot keys a top-up replaces (`topup.SLOT_KEYS`), and the keys `verify` drops
with an unbacked coordinate. A top-up pass does not run the names again, as it does
not run the compute step again; the graph reads a row without `_means` as the thing
of its own name. The trace writes `names_ask` per answered request (`kind`, the
number of entries shown).

### Searching for what a value's place does not say

A coordinate the value's own place left open (a `0` answer), and not one only the
place can say, is searched for in the rest of the plan (the box `order` and the preset `search` in a round, target `dimension` with
`where: hits`: `targets.over_hits`, prompt
`extraction/search`, owner decisions 2026-11-04 to 2026-11-08). Every search runs
with a sentence in the form of the plan, never with a question (HyDE). The `coord`
answer writes none: a request of its own, `phrase` (prompt `extraction/phrase`,
with the parts `with: question`, `with: headings` and `with: before`, and words
for `label` and `description`; target `sentence`:
`targets.sentence`, `targets.search_sentence`), writes
it from the field, the question, the value's words and lines, the headings up to
the value and what the document says of itself, once per document, field,
coordinate and wording of the value (kept in `plan.lists`); the trace writes it as
`phrase_ask` with the parameter and the coordinate. Without a sentence the search
goes with the field's sentence, and where no sentence can be had at all a question
may be searched, which the run counts (`question_queries`; owner decision
2026-11-08: a question may be searched where no sentence can be had).

The pieces are shown in this order, `search_per_request` to a request (the flow's
number, see The flow file), each request showing the value and its own place (as in the coordinate's request) and the
pieces under a letter of their own, with their kind, page and title:

1. the pieces right before and after the value's piece, one request (window
   `near`; `Plan.beside`), and after them the places the same dimension was
   read at for the table's or section's other values and the text pieces that
   name the table or figure (below);
2. the run's budget of pieces (`search_pieces`): the pieces of
   the passages the vector search finds best for the sentence, the best of each
   kind first up to its share (`search_tables`, `search_figures` and `search_text`:
   tables, figures, text, scaled to the budget), then the best of any kind up to the budget
   (`addressed.budgeted`), ordered once by the reranker with the same sentence
   (`Reader.shown_order`); window `found`.

The reply is the coordinate's reply, an address under one of the letters and its
words, or `0`, and may ask to fetch itself (`more`): the piece before or after the
last shown, a table or figure by its placeholder, the pieces a pattern stands in,
the pieces closest to a sentence of its own, which the next request shows first
(`addressed.GETS`, `Reader.fetch`; at most `search_per_request` pieces for a pattern or a sentence).
Pieces a reply fetches itself do not count against the budget, and no piece is
shown twice. The trace notes with each search request which pieces it shows
(`shows`): `near` for the pieces beside the value, `found` for pieces of the
budget, `fetched` for pieces the model fetched itself. The search ends when a find
holds (`read`), when an answer does not hold after its follow-ups (`unbacked`), or when nothing of the budget is left:
`exhausted` where pieces of the plan stay unshown (the finding is about the run),
`unstated` where every piece was shown (the finding is about the plan).
`--top-up-open` sets the budget to every piece (`runner.read_to_end`), so a
coordinate ends `read` or `unstated` there.

Beside the hits a search request lists an outline (the input `hit_outline` of the
step, `shows._hit_outline`): for each section a hit stands in, its heading and
under it every table and figure of that section the request does not show, each as
its placeholder and title line, so that the model can fetch one with `item`. The
outline is no place to answer from, since an answer is still a shown line, and
it is shown only where the answer may fetch an `item` (rules `fetches` and
`fetch_rounds`). Hit lines and pattern hits are whole lines.

Two kinds of piece come after the neighbours in that first request (owner
decision 2026-11-17, both counted in the trace as ways of the request). Sibling
places (rule `sibling_places`, 3 in the shipped flows): where the same
dimension was already read for another value of the same table or section, the
pieces it was read in come next, the one most values read it in first
(`Plan.note_read`, `Plan.read_near`, `engine.Engine.read_near`), since the
paragraph that names the scenario of one number of a table is the best first
guess for the others. Each value is still asked for itself and answers with an
address of its own; nothing is taken over from the sibling's answer. Text
pieces that name the table or figure (rules `item_labels` and
`mentioning_pieces`, 2 in the shipped flows; `Plan.mentioning`,
`engine.Engine.mention_pieces`): a text names the item where it prints the label
and the number of the item's title line as a word, "Tabelle 7" or "Abb. 3",
with a number taken whole ("Tabelle 4" is not "Tabelle 41" or "Tabelle 4.1").
The labels come in families by prefix: the label of the title or an abbreviation
of it, or the label the title abbreviates, so that Tab., Tab and Tabelle name
each other and Abb. and Abbildung do. Tables and figures are numbered each by
themselves, so "Abbildung 4" does not name "Tabelle 4". The pieces beside the
value, the sibling places and those already seen are left out, and both kinds
are counted against nothing: the budget below is the run's.

The box beside (`beside`) takes as many pieces on each side of the value's as the
rule `beside_pieces` says, 0 for none; switched to `own_piece`, it takes the
value's own piece whole between them, since the request at the value's place shows
only its line and the lines around it, unless a request of the coordinate already
showed that piece whole (`Plan.beside`, owner decision 2026-11-13). Where a step
writes a new search sentence from round 2 on (rule `phrase_anew` or the step's own
switch), the pieces of the search not yet shown are ordered again with the new
sentence before the next request, once for each new sentence (`SearchSupply`,
`Reader.rerank_left`).

### Fetching what a line points to

Where the document says a missing detail at another place or points to it ("see
figure 12", "(Prognos 2021)", a chapter named in a sentence), the model may fetch
that place itself (owner decision 2026-11-12). Besides the search, four requests
offer `more` with the same ways of fetching, each by its own value of the rule
`fetches` at its step (empty: the step fetches nothing):

- the request at the value's own place (`coord`, `targets.at_own_place`) and its
  follow-up: what it asks for comes first in the search after it, before the pieces
  beside the value (`CoordItem.fetched`, `SearchSupply.fetched`);
- the request of a field the document has once (`docfield`, `targets.gathered`):
  what it asks for comes first in the field's next request, beyond the field's budget
  and not counted in it (`ListSupply.fetched`);
- the request of a name (`names`, `Reader.name_of`) and of a cited work's detail
  (the preset `work_detail`, target `work_detail`): the same request is asked again with
  the fetched pieces under `passages`, each under a letter of its own, as often as
  the rule `fetch_rounds` says (`Reader.asked_with_fetched`), so that a short
  scenario name meets the sentence that explains it and a short citation the entry
  of the list of references; an answer may name a line of them, checked as always.

Where the rule `fetch_rounds` is 0, none of these requests may ask to see more
(`general.Ask.fetch`, owner decision 2026-11-13).

A reply may also ask for the section a line stands in, `{"get": "section"}` with
`id` the letter of a shown piece, the placeholder of a table or figure, or
neither for the value's own place (owner decision 2026-11-17, a way of the rule
`fetches`; `Reader.section_pieces`). It gets the pieces of that section from its
start, in the order of the plan, those not shown yet, as many as the rule
`fetch_section_pieces` says (5); a table or figure stands in the section of its
placeholder. A larger number shows more of a long section at once and makes that
request larger.

The rule `fetch_rounds_keep` says what a further round of fetching shows of what
was fetched. `all` (the standard) adds every round's pieces to the request, which
grows with each round. `last` shows the request's own pieces and those fetched
in the round just before, none of earlier rounds, and nothing is fetched twice;
an answer can only name a line shown in its own request, so a line of a dropped
piece cannot be cited. With one round, or none, both give the same request
(`Reader.asked_with_fetched`, `targets.fetched_again`).

A question about a dimension (`coord` at the value's own place, `search`) that shows
a figure whose picture the run attaches (`attach_images`) may also ask for that
picture, `{"get": "image"}` for the figure the value stands in, `{"get": "image",
"id": "B"}` for the figure under letter B (`addressed.IMAGE`, a way of the rule
`fetches`). The same request is then asked again with the picture beside its
message (`Reader.with_picture`; the runner sends it as an image part,
`addressed.PICTURE`) and with `image` under the figure's letter, and it may ask for
no picture: one picture a request, each picture once a coordinate
(`CoordItem.pictures`). The answer is still a shown line of the figure's
transcription, such as the legend line of a colour, and both checks apply as
always; the picture only helps to read what the transcription does not say. A
request may name a region of the picture too (rule `image_regions`, on in the
shipped flows, owner decision 2026-11-17): `"region"`, four whole numbers from 0
to 1000 for the left, top, right and bottom of the part it wants, the right one
past the left and the bottom past the top (`addressed.region_of`; any other
region is none). The region is cut out of the stored crop and sent at the size of
a whole picture (`runner._image_data_url`), so small writing such as a legend
comes sharper; off, the picture always comes whole. A
prompt tells a request about fetching only where its reply may fetch: the parts
`<!-- with: more -->`, `<!-- with: get_image -->`, `<!-- with: get_region -->` and
`<!-- with: get_section -->` follow the reply's form, not its payload (`runner.reply_offers`), and `<!-- with: image -->` the request that
carries a picture.

A find from another passage than the value's own is asked whether that place speaks
about this value (the preset `about`, target `keep_find`, prompt `extraction/check`, answer `yes` or `no`,
owner decision 2026-11-07), and a `no` drops it. The check is the profile's
choice: a profile that writes no `check` prompt does without it
(`addressed.OPTIONAL`). A find in the value's own passage needs none.

### Asking again: follow-ups

An answer that did not hold, whether a find, a coordinate, a list entry or a name,
is asked again as a request of its own, not as a message in a conversation, as
often as the flow says (`follow_ups`, once by default; 0 asks none;
`Reader._follow`, prompt `extraction/follow`, owner decision 2026-11-08: follow-ups
are requests of their own). The request is the request that went out, with the
instruction of its own kind, plus the answer that did not hold under `answer` and
what did not hold under `what`: for each refused entry its address, its words and
the reason in the profile's words (`wording.say`: `not_an_address`,
`words_not_in_line`, `quote_not_in_source`, `answer_not_in_quote`,
`not_an_option`, `name_not_listed`, ...); where the rule `answer_with` has an
answer name its line by its words, `not_an_address_quote` and
`words_not_in_line_quote` say the same and ask for the line under `quote`, so a
follow-up asks for what its request asked (owner decision 2026-11-12). The words
of the follow-up prompt follow the payload. Each further follow-up carries the answer before it and why it did
not hold. What holds after one is taken. What does not hold after the last ends
`unbacked` for a coordinate and is left for a find, and no further request
follows. The number counts the places that ask again: finds, document fields,
list entries, names, coordinates and searches, the work of a piece and the work
of a value. A request whose
reply is no object, an object without its key or cut off is asked again as every
request of the stage is (`runner.ask_in_grammar`, `_reply_fault`), the cause named,
and no JSON is repaired; the limits of that are in The adaptive request limit and
Requests the server did not serve. The follow-ups are traced as `follow_ask` with the
request they follow (`asked`) and counted under `follow`.

### The title before the list of works

Before the list of works is used, the step `publication_title` (preset of the
same name, request `docfield`, target `publication_title`,
`profiles/scenarios/blocks.py`; owner decision 2026-12-14) says what the
publication is called. Where the DOI the corpus index holds finds the
publication's record in the catalogue, it is the record's title, and the
catalogue step gives it as the value of `publication_title` as before. The
step looks up only through the run's hook (`Reader.catalogue`, the profile's
`completion.record_by_doi`), and only where the flow's catalogue step is on;
the editor's dry run keeps the look-up instead of making it.
Otherwise one request asks the DOI and one the title, each over the title page
(letter T) and the pages the publisher, a repository or the download put in
front of the publication, which stage 4 set aside (`Covers`, under a letter of
their own, input `cover`): the answer is an address, a title may run over
several lines (`T3-T4`), and words, checked as every value is. Each value read
is a value of its field with its line as the quote, kept beside the reads of the
fields (`doc.reads`), its work this publication, decided by the question
(`derived`), as the catalogue's values are. The title of the record a DOI read
finds goes before the title read. The first entry of the list of works is then
"this publication: <title>" (`Reader.titled`, `Reader.this_publication`),
"this publication" alone without one, never a line of the first page that may
be none of its title: in the corpus run of 2026-11-28 twelve publications were
described by the heading of an advert page or of a cut-off opening section,
and their own titles were read as another work. A field this step gave is not
asked again by `document_fields` (`Plan.given`). Switched off, the list starts
with "this publication" alone, and the two fields are asked with the others.

### Works beside the publication

A scenarios publication presents, compares, reviews or cites works beside itself,
and its values may be about any of them (the KWP profile has no works). The profile
names the field and the details of a work (the spec's `works` block; owner decisions
2026-11-08, h, and 2026-11-09, and 2026-11-10 for the move into the spec). Before any value is read, a step `works` (request `work`, target `works`, `profiles/scenarios/blocks.py`; prompt
`extraction/work`, optional like `names`) asks every piece once
which shown lines name another work whose results the lines of the piece state
(`found`: a cell, a line or a stretch and the work's name) and which line shows
that the rest of the piece is this publication's own (`own`: an address, or `0`).
Each name is asked against the document's list of works, whose first entry is the
publication itself (`Reader.name_of`), and the details of each new work that the
spec lists (`works.fields`, such as its title, organisation and year; the
scenarios profile lists none since 2026-12-14, owner decision) are asked side by side, one
`work_detail` step per detail (request `coord`, target `work_detail`), the question the profile wrote, the answer an address
and words. Those values are values of that work: their `work` coordinate is the
entry "another work" with the work's name under `work_means`. The harvest keeps
them, the graph does not, since `work` keeps this publication only (the document
condition `kept_coordinates`).

The work of a value (the preset `work_coordinate`, target `work_of_value`): a find whose lines cover the
value's line gives that work, read and quoted with the find's line, window
`["piece", 1]`; a find in a heading, or in a table's title or head or a figure's
caption, covers the whole piece. Else the `own` line gives this publication. Else
the value asks its own work as a choice from the document's list of works, a
`coord` request (preset `work_coordinate`) with `list` whose reply is `{"entry", "at"}`
(`addressed.work_choice_format`): the line the address names is the quote and the
wording of the work (`resolve` with `whole`, owner decision 2026-12-14); `0`, or
an entry without a line, leaves it
`unstated`, and a work is never searched. A scenario name that is an existing
entry of the scenario list takes the work its entry was read with when its own
work stayed open (window `["entry", 1]`). Only the 13 publication and study fields
and the scenario name have a `work` coordinate. The trace writes `work_ask` per
request and the event `works` (the entries of the list, the new ones).

### Words for a group

A value stated for a group of scenarios ("all scenarios", "the 2 °C scenarios") is
one row for each member the document names, not one row for the words (owner
decision 2026-11-08, i). The names request asks, where the field takes groups, for
the numbers of every entry the words mean; each member gets a row holding the
words under the entry beside the names for several scenarios (`out:several`) with
its own name under `<coordinate>_means`; where the spec lists no such entry the
row holds the words. Words that name an entry beside the names alone
(`out:status_quo`) give no member. A field takes groups unless its spec entry says `"takes_group": false`;
the rule `default_takes_group` is the default of an entry that says neither
(`Parameter.takes_group`; the scenarios profile: `scenario_abstract`, a description
of a scenario, which a group's words do not stand for): its words are then asked
for one name only.

### What a request shows

One request is an instruction and one user message (owner decisions 2026-11-07 and
2026-11-08, `thread.py`, `runner.make_asks`): the instruction is the prompt of the
request's kind, the message is its payload as JSON, and what a request is told is
exactly what its own task needs (each request gets the prompt that describes what it
is to do). A prompt file holds what every request of its
kind is told, then marked parts: `<!-- with: KEY ... -->`, what a field means that
only some requests carry, such as `headings`, `title_page`, `settings`, `known`,
`work` or `value`; it is part of the instruction of a request whose payload carries
one of those keys and of no other (`thread.Parts.system`). A prompt of the compute
step may also hold `<!-- follow-up: KEY ... -->` parts, the words of a message
following an answer; the run checks at its start that the compute prompt has words
for every field its follow-ups carry (`compute.FOLLOWS`) and stops with a
`LookupError` otherwise. A prompt may also hold groups of ways, words between which
a rule with choices chooses: `<!-- way: RULE=CHOICE -->` before the words of each
way and `<!-- /way -->` after the last, each marker on a line of its own
(`thread.chosen`). A request is told the way its rule has in the request's step, and
no marker; a group that lacks a way for a choice of its rule, names a choice the rule
does not have or a rule that is none, or is not closed, is an error when the prompt
is cut, before anything is sent (`thread.check_ways`). The prompts of the reading
(find, coord, docfield, search and list, and work in scenarios) ask for a line's
address in the way `answer_with=address` and for the line itself, character for
character, under `quote` in the way `answer_with=quote` (owner decision
2026-11-12: the prompts get a second wording of that sentence, the rule chooses
which is sent, and in the standard every request is asked word for word as
before). The room a request's instruction takes is measured with its longest way
(`thread.widest`). The prompt shows the reply of its request (the
`{{example}}`) where it has the place for it, written for this request with
exactly the keys its own grammar asks, an address shown by the first line of the
request's own passage (`runner.system_text`); a request that finds values (find,
docfield, work) shows two, `{{example}}` with a find and `{{nothing}}` with none
(`addressed.find_example`); a place without an example, or an example without a
place, is an error before anything is sent.

The prompts are one for each kind of request, `extraction/<kind>`: `transcribe`,
`find`, `docfield`, `coord`, `list`, `search`, `follow` and, where a profile
writes them, `check`, `phrase` (the sentence a search goes with; without it the
search goes with the field's sentence), `assign` (which field a number no
question took is; without it none is asked), and `names` and `work` for a run that builds
lists of names and works (`addressed.KINDS`, `addressed.OPTIONAL`). A profile whose spec names coordinates and
lacks one of the required ones is broken, and the run stops at the start and names
the prompt, as `spec.load` stops at a broken spec (owner decision 2026-11-04;
`runner.surveyed_flow`). The prompts are compact, the result first, and none shows a backtick in its
example, which the prompt says (owner decision 2026-11-06); no test reads a
prompt (owner decision 2026-11-05).

Every field a request carries is named in its instruction (owner request
2026-11-19): a field is named by a `<!-- with: key -->` part of the prompt, or by
its name in quotes in what every request of the kind is told (`thread.unnamed`).
A model told nothing of a field reads it as it likes. The search-sentence request
shows the field's brief like the other requests: its `description` input holds the
brief where the spec writes one, and the whole description where the rule
`field_text` says "whole". The `search` prompts of kwp and scenarios tell how to
fetch (`more`) only to a request that may fetch, in a `<!-- with: more -->` part,
as the built-in profile's does. The check is made before a run, in three places:
`docpipe preflight` (see The check before a run), the editor's check of a prompt
and the check of a flow (see [the editor](editor.md)).

The fields of a message are written in a fixed order, the rule `message_first`
(`runner.first_shown`, used where the runner writes a message and in the editor's
dry run; owner request 2026-11-19). Its default is `list`, `field`, `parameter`,
`label`, `description`, `names`, `holds`, `question`, `title_page`, `settings`,
`document`; every other field follows in the order of the step's inputs. What
stays the same over the requests of a field or a document stands first, so that a
server with prefix caching computes that beginning once: a list of a hundred
entries asked for twenty chunks is read once and not twenty times. The requests
show the same fields as before, in another order.

A request of the harvest carries no tools: what a search fetches (`more`) is a
reply key and no tool. The compute step is the one request with the tools of
`reading.Gathered` (see The compute step). Every request of the pipeline says
`tool_choice` none (`LLM_TOOL_CHOICE`, `llm_preflight.request_extras`; owner
decision 2026-11-08): an agent endpoint that carries a tool of its own was handed
figures by it, streamed more than 64 KB of tool-call arguments and ended on its
guard or the run's timeout.

### The run harvests from the survey

A run harvests each plan piece by piece (`runner.surveyed_flow`: its spec must
name coordinates), and then the profile must write the prompts `extraction/transcribe`,
`find`, `docfield`, `coord`, `list`, `search` and `follow`
(`runner.SURVEY_PROMPT_IDS`), `extraction/names` where its spec merges names or
its spec keeps a list of works (`runner.names_asked`, which reads the spec only), and may write
`extraction/check`, `extraction/phrase` and `extraction/work`
(`runner.survey_prompt_ids` lists the ones a profile has).
kwp and scenarios do, scenarios with `names`. A profile whose spec names coordinates
and lacks a required one is broken, and the run stops at the start and names
the prompt, for every run and every probe, as `spec.load` stops at a broken spec
(owner decision 2026-11-04). A spec without coordinates stops the run with an error,
and `docpipe doctor`'s extract line fails on it as well (owner decision
2026-11-08: the field-by-field flow is gone).

Per document the run (`surveyed.SurveyedHarvest`, `addressed.Reader`):

1. cuts the plan into numbered lines and pieces and has its figures transcribed,
   once per run (see Pieces and addresses, Transcribing the figures);
2. asks what the plan settles and its own years, where the profile names them
   (see What the plan settles);
3. orders the pieces for each field (see The order of a whole plan);
4. finds the works beside the publication, where the profile keeps a list of them
   (see Works beside the publication), and each field a document has once (see A
   field a document has once);
5. asks every other field of every piece, best first, and each value found its
   coordinates, one request each, searching where its own place does not say
   them (see Finding a field's values in a piece to Searching);
6. derives what the spec derives from the unit and counts what its requests came
   to (`asked`);

then folds the answers, runs the compute step and writes the file with its stamp,
as for any harvest. This flow writes no anchors, sends no frame request, builds no
map of places and has no slice gate (owner decisions 2026-11-04 and 2026-11-08): a
number is asked for its coordinates one request at a time, each for the value
alone. Every request goes through the one queue, served oldest document first
(`scheduler.py`). A profile with lists per document gets its own spec per
document, and the reading's batch carries it, so the fold checks against those
lists.

What a request could not read is a hole with its reason, not a plan that
seems silent. A reading that came to no readable reply goes as a
sentinel with `_why` cut_off or no_answer and `_parameter`, so a later pass
knows what to read again. A parameter without a row whose passages were holes
ends `exhausted` and not `unstated` (`trust.parameter_states`, with every passage the parameter was read in as
`sources_of`): `unstated` stays a finding about the plan. A field asked once for the
whole document that found nothing while pieces of the document were never shown to
it ends as the state rule `parameter_uncombed` says (`exhausted`), not `unstated`
(`Read.uncombed`, owner decision 2026-11-13). A request of this flow whose last attempt
ended on a 429, a 5xx or a timeout notes its document (`UNSERVED`,
`runner.Failures`), which is then not stamped, so a resume redoes it. A
request that timed out is asked again with the time of a repeat
(`EXTRACT_RETRY_TIMEOUT`, `scheduler.Repeats`), as every request of the
stage is: the eight-plan probe asked three times within the same 180 s and
lost the replies that take longer.

The stamp records the prompts of the flow the run harvested with (the optional
`extraction/work` and `extraction/phrase` where the profile writes them), and every
producer entry carries `flow` ("survey"; the stamps of older harvests say
"fieldwise"); it is recorded and
never compared (owner rule of 2026-09-10), so a stamp of the other flow does
not make a document stale. An order of part of a plan is kept beside the whole
one's as `survey/<document>.<scope>.json`, the scopes being `found`,
`parameters` and `rest`. A kept order is taken again only for the same pieces
and fields (`addressed.Orders`).

The passes over a stored harvest run the same drawing. `--start-at` reads the
passages earlier harvests found something in (scope `found`) and, for a
parameter none of them was asked, the whole plan beside them; the
stamp says the document was read in part, as before. `--top-up` and the first
half of `--top-up-open` ask a coordinate again as the harvest asks it
(`SurveyedHarvest.sweep` under `topup._sweep_one`): each stored value is put at
the line its quote stands in (`surveyed.locate_value`, the cell where one cell
alone holds its number or words; a value read with its address keeps it), and the
coordinates named are asked from there, own place first and then the search, with
the document's plan, its settings and years included. `topup.sweep_ask` hands
the rows of every passage over at once, and they are asked side by side where
the frame of values asks the values of a harvest side by side, each row as a
value of its own. There, and where the run has its threads (`runner.AHEAD`),
the dimensions of different parameters of a document go side by side as well,
each parameter's dimensions one after the other in their order
(`passboxes.by_parameter_beside`, the frame "each dimension" and
`reopen_closed`): two parameters share no row, while a request shows what its
row has read. What a dimension counts and the rows it makes refusals of come to
the document when every parameter has ended, the refusals in the order of the
dimensions, so the document ends as one dimension after the other would have
left it. The pass's restore rules are
unchanged. The second half of `--top-up-open` (`surveyed.append_unread`)
reads the passages no stored order covers plus the passages the file holds as
holes (scope `rest`), a reading's hole again for its own parameter alone; for a
harvest of the old flow, what its rows requests were shown counts as read.
`--top-up-parameters` (`surveyed.append_parameters`) reads the whole plan for
the gained parameters (scope `parameters`).

The server's window is measured over the prompts of this flow
(`runner.request_budget`, `runner.survey_prompt_ids`, see Configuration). The
trace names each request by its kind, `<kind>_ask` for `transcribe`, `find`,
`docfield`, `coord`, `list`, `names`, `search`, `check`, `follow` and `work`, each
with what its kind names: the field (`parameter`), the passage (`kind`, `owner`) and
the piece (`chunk`) of a `find` or a `work` (`parameter` "work"), the coordinate and the value of a `coord`, the
step (`group` or `plan_years`) of a `list`, the kind of names and how many were
shown of a `names`, the number of pieces a `docfield` or a `search` showed, and
the request a `follow` follows (`asked`). The harvest's events of a document are
`order`, `settled`, `works`, `docfield` (per field asked once), `read` (per field
and passage: `values`, `asked`, `failed` per reason, `unanswered`, and `unread`
with its `why`) and `asked` (once per reading: `requests` per kind, `refused` per
reason, `question_queries`, `chunks`, `scope`). The requests for a search sentence
(`phrase_ask`, with the parameter and the coordinate it is written for), the review,
the compute step and the steps that choose write `phrase_ask`, `review_ask`,
`compute_ask` and `choose_ask` (the last with its `step` and, for a follow-up, the
request it follows as `asked`; `runner._asked`, one per reply, with its tokens, the tokens the server's
prefix cache served among them as `cached_tokens`). Since 2026-11-17 a document
also writes `untaken` and `assigned` (the numbers no field took, and which of
them the step `assign` named a field for), `second_way` (per field read a second
time, `find_again_below`: finds of the first pass, finds added, requests) and
`transcribed_again` (the figures transcribed more than once); a request of a
repeated transcription carries `repeat`, its number. The events of the
field-by-field flow, `plan`, `anchor`, `frame`, `rows`, `field`, `sweep`, `drop`
and `places`, are written no more and stay in the schema for older traces, as do
the `comb`, `years`, `settings`, `naming` events and their requests of the flow
before 2026-11-08. `scripts/chat_view.py` renders a trace's requests as small chats
for reading; the code that reads the requests out of a trace, chains them and
filters them is `docpipe/editor/requests.py`, which the script and `docpipe edit` share. `stats.py` writes per run the requests per kind, every
`<stage>_ask` kind under its stage and the known stages (`schema.ASK_STAGES`) even
when they asked nothing, and the order, reading, piece, once-asked and works counts
(`stats.from_traces`, see Archive and stats). The cost estimate counts the
requests of every `<stage>_ask` kind and, in a trace written before 2026-11-08,
those of the `frame`, `rows` and `field` events (`estimate.TRACED`; a frame request
once, by its `frame` event, owner decision 2026-11-05).

### Numbers, years and per-document lists

A year is a number in the rule `year_range` (kwp: 1900 to 2100): a
coordinate answer outside it is a `wrong_type` drop. A profile whose rules leave it unset takes every whole number.

A printed sign is part of a number: `-1.155` backs -1155, and -1155 is not
backed by a quote that prints `1.155`. The signs are those of the rules
`plus_signs` and `minus_signs` (`verify._signs`), so a character added to
either is a sign wherever a number is compared. A dash after a letter, a digit or a
separator is no sign. The magnitude stays readable, so a positive answer still
stands in a quote that prints the number with a minus.

A number is compared in one spelling (`canonical_number`), read in the
convention of whoever wrote it. A plan writes the profile's decimal mark, the
sandbox writes as Python prints: the point is its decimal mark and it never
groups, so the `0.974` that `round(x, 3)` prints is no 974 (`numbers_in` with
`decimal="."`). Read as the plan, it refused 17 of 26 computed shares on one
plan. A number the model answers is spelled with the fifteen significant digits
a double holds: ten fixed places showed the binary noise of a large one, and
52678423.38 was never in its quote.

A profile may close a choice list per document (`document_axes`; the scenarios
profile closes its regions). `runner.fill_dynamic_axes` copies the spec with
those lists filled in, parameter and unit questions kept, and the document's
requests and its fold read the copy (`runner.spec_of`,
`runner.make_document_spec`). Stamps, fingerprints and the context budget stay on
the run's own spec.

### Searching: one embedding call for all searches

The searches of every document in flight ask for probe vectors at the same time.
`make_retrieve` embeds all probes of a search together (`embed_many`: the query
cache first, the misses in one call), and `runner.Coalescer` (`COALESCED`) joins
the calls of all threads: one worker embeds everything that has queued up while
the call before it ran, and hands each caller its slice. A failure of the call
reaches every caller in the batch.

The query cache key (`query_cache.make_key`) carries the embedding model, the
size of its vectors and how a vector is made: the backend, and for the api
backend the form of its request. The same model in this process and behind a
vLLM server (`EMBEDDING_BACKEND=api`, `EMBEDDING_API_FORMAT=messages`) gives
different vectors, so a query embedded one way is never compared with an index
embedded the other. The index a run searches is the one it is handed; the
vLLM-embedded indexes are searched with queries embedded through vLLM.

### The word index and the page index beside the vectors

Besides the vector search a search of the harvest asks two further routes, both
of which only put passages before the reranker and neither decides anything about
what a passage means (owner decision 2026-11-17; `runner.make_more_sources`).

The word index (rule `search_words`, 30 in the shipped flows) is the corpus's
FTS5 file built by `docpipe lexical`. Each sentence of the search is asked of it
for the document in hand, the lists are merged by reciprocal rank, and the first
`search_words` passages not already shown or excluded join the candidates, with
their content if the vector search did not hand them back. A vector search is
weakest where a sentence is most exact, at names, abbreviations and numbers, and
a word index is not. A corpus without a current word index is searched by its
vectors alone, which the log says once. The trace event is `words` (the passages,
best first).

The page index (rule `search_pages`, 5 in the shipped flows;
`docpipe/inference/pages.py`) holds one vector for each page of each document,
made from the page's image by the corpus's multimodal embedder, so that a search
sentence embedded as the harvest embeds it can be compared with a page. The
vectors of the sentences are the vector search's own, taken from its query cache,
so no sentence is embedded twice. The `search_pages` pages closest to the
sentences are found for the document, and the sections, tables and figures that
stand on them (`pages.passages_on`) join the candidates, so that a map or a chart
whose transcription lacks the detail is scored too. A page backs no value: the
reading still needs a line of a shown passage that holds it, and both checks stay.
A corpus without a current page index is searched without it, which the log says
once. The trace event is `pages` (the pages found and the passages added). The
index is built by `docpipe pages` (see [inference](inference.md)); 0 for either
rule leaves that route unasked.

The candidates of the vector, word and page routes go to the reranker together:
`rerank.pool_of` takes besides the best of each kind and those drawn the
passages named in its argument `also`, which is what the word and page routes
found. Without a reranker the lists are merged by reciprocal rank
(`hybrid.fuse`).

### Reranking a search

Two functions order what the harvest reads, both with the same reranker
(`rerank.Reranker`, Qwen3-VL-Reranker served by vLLM's `/rerank`, which reads each
text with a search sentence and scores the pair), both only where the run is given
`RERANK_BASE_URL`.

The passages: every search over a plan goes through one function
(`runner.make_more_sources`): the search of a field a document has once, of the plan's
settings and years, of an open coordinate and the `similar` fetch of a reply. The
vector search ranks the plan's passages for the search sentence, and given
`RERANK_BASE_URL` it hands the reranker, of each kind of that order, the best
`RERANK_POOL` passages and `RERANK_DRAWN` drawn at random from its places after them up
to place `RERANK_DRAWN_FROM` (rules `rerank_pool`, `rerank_drawn`, `rerank_drawn_from`:
the best 15 sections, tables and figures and 10 of each kind's places 16 to 100, owner
decisions 2026-11-13, "30 plus 20 je Art" and the same evening 15 plus 10, instead of the best 100 of the decisions of
2026-11-06 and 2026-11-08). The draw is the same for the same document and sentences, so
a search asked again draws the same passages, and a new sentence draws anew; a kind
with no more passages than that gives all of them, and a kind the pool leaves at 0
draws none. Those passages come back in its order, the rest after them in the vector
search's, so every passage is still reached. A search asks with several sentences;
each is one request over the pool, and a passage keeps its best score, as the vector
search keeps a passage's best. A figure goes with its picture where the run attaches
figures, any other passage as its text; the server cuts a pair that outgrows the model
to the model's length. Scores are kept for the document in hand and shared by the
threads (below), so a search asked again with fewer passages left scores nothing twice.
A search, an
embedding or a reranker request that the server failed (no reply, a 429, a 5xx) is
asked again until it answers or the run halts, `search_retry_most` times at most
where that rule sets a limit (`runner.persistently`, owner decision 2026-11-09), and
is replaced by no other order and by no empty result; one the server refuses is asked
`refusal_retry_most` times at most and then fails its document, which stays
unfinished. One that fails in our own code is asked again `other_errors_retry` times
(standard 0) and then fails its document the same way, the log naming the fault and
where it arose (owner decision 2026-11-12).

The pieces: the order of a plan's pieces for a field has the reranker score every
piece with each of the field's sentences (`runner.make_chunk_reranker`, a pool that
holds the whole plan), a piece keeping its best score, and a search for an open
coordinate or a field a document has once takes the pieces of the passages the first
function finds best, the run's budget of them by kind (`addressed.budgeted`: the
pieces of `search_pieces`, of which `search_tables`, `search_figures` and
`search_text` are the shares of tables, figures and text taken first, all
numbers of the flow; `runner.search_budget`), and has the reranker order them once with the search
sentence (owner decisions 2026-11-08 and 2026-11-09: pieces are ordered by the
reranker with the same sentence; `Reader.shown_order`). A piece goes as its text, a
figure's as its transcribed lines. The reranker scores the pieces of the harvest
(`rerank.pieces_of`: with heading, title and head; the flow's `piece_lines` is
read once for a ranking, not once for each of its passages), a passage counts
with its best piece, and a pair over the reranker's window (from the server's `max_model_len`) is
split into parts, each with the lines its piece carries, and counts with its best
part. The window and the frame of a pair are learned once per server and model
(`rerank.window_for`) and kept only when learned whole: a window or frame that
could not be learned is not kept, pairs go as they are, and the server is asked
again after `window.ASK_AGAIN_S` (60 s); one lookup runs per server and model at
a time and other callers wait for its answer. Nothing is sent with `truncate_prompt_tokens`. A failed reranker request is asked again
(`runner.Persistent`), and the pieces never stay in another order for it. A request
to the reranker has no time limit (owner decision 2026-11-13): one given up was
scored by the server all the same and, asked again, queued once more behind the ones
nobody waited for. The threads of a run share their scores (`rerank.Scores`): a pair
of sentence and passage is scored once for a document, a thread wanting a pair
another one is scoring waits for that answer, and a document's scores go when no
reranker is on it any more. Without `RERANK_BASE_URL` the vector search's order
stands.

### The reply grammar

A request goes out with `response_format`, a JSON schema built for its kind
(`addressed.found_format` for `find` and `docfield`, `coord_format` for `coord` and
`search`, `entry_format` for `list` and `names`, `year_format` for the last
question of a year, `lines_format` for `transcribe`, `about_format` for `check`,
`work_format` for `work`, `work_choice_format` for a value's own work and
`phrase_format` for `phrase`; the compute step's
are in `replies.py`): a find is a list of `{at, words}` (`{entry, at, words}` where
the field has a list), a coordinate's answer an `at` that is an address or 0 with its
`words` (a list `found` where it may name several entries, and `more` in a search),
a `phrase` answer `{"phrase": ...}`, a `transcribe` answer `{"caption": [...],
"numbers": [...]}`, a list's answer the
number of an entry or a list of them (and `"new"` for a name), and nothing beyond
that: `additionalProperties: False` throughout. vLLM generates the reply inside
that shape rather than around it, sent on every attempt. Nothing in the grammar is
a check: every key stays as optional as the prompt leaves it, and what the reply
says is still verified by `merge_field` exactly as before. Which entry a number
names, or whether an address names a shown line, is not in the grammar either: code
looks it up (`addressed.resolve`, `Reader._picks`).

Two rules set the form of the reply without changing what is checked (owner
decision 2026-11-17, measured as settings). `reply_order` says in which order a
reply writes its keys, which the grammar enforces: `address_first` (the
standard) writes the line before its words, `words_first` writes the words of
the value first and then the line that prints them, and the example the prompt
shows follows the same order (`addressed.in_reply_order`). `example_place` says
where a request shows the example of its reply: `prompt` (the standard) in the
system prompt, where the example carries the request's own address, so two
requests of a kind differ from that point on and the server's prefix cache
serves only the part before it; `message` keeps the system prompt's words and
names the keys `example` and `nothing` instead, and the example stands under
those keys at the end of the message, so the whole system prompt is the same
for every request of a kind and step and the server's prefix cache serves all
of it (`runner.system_text`, `example_keys`). Each `<stage>_ask` event of the
trace carries `cached_tokens` next to `prompt_tokens`, what the server served
from its prefix cache, and `scripts/prefix_share.py` totals the share per
request kind and step from a run's traces.

A reply that parses but lacks a key its schema requires at the top is not the
object that was asked for, and is asked again as `missing_key`, the retry
naming the key (`runner._lacking`, owner decision 2026-11-04). This holds for
every request of the stage that goes out with a schema: those of the harvest and
the compute step. A server that holds a reply to its
grammar never sends such a reply. A server that holds it to no schema, tested
with the schema sent five ways (`json_schema` with and without `strict`,
`json_object`, `guided_json`, `structured_outputs`), answered `{}` for tables
full of values, which then read as tables without any.

### Requests the server did not serve

Every client of the run (the requests of the harvest, the search sentences, the
review, the compute step) sends through one client (`runner.shared_http`),
which holds at most as many connections as the requests the run may have open
at once (`LIMIT.maximum`). With a pool per client, the connections a client had
opened stayed open while it sent nothing: a probe with 18 requests in flight
held 40 connections to the proxy, and the model server behind it, which takes
about 20 at once, refused the rest outright (1,110 requests of one probe).
Each request goes out through a client of its own that no other thread uses
until it is answered (`httpclient.Clients`), at most that many, each keeping
one connection open, and an idle one is taken without a lock: in one pool for
all, the thread that held the pool's lock looked at each idle connection's
socket in turn, giving the interpreter up for every look, and the senders of a
node check waited a sixth of their time for that lock (2026-12-09).

Every request loop of this stage hands a failed request to one rule,
`runner.Failures`, which reads the exception's HTTP status to tell three ends
apart. A failure that is the server's is asked again without a limit until the run
halts (`runner.Failures.attempts`, `runner.halted`: a stop signal or a server that
answers no more); a reply that cannot be read is asked again at most
`replies` times (a number of the flow) and then given up, the coordinate being
`unanswered` (owner decision 2026-11-09). A request that got no reply (no
connection, a connection broken off, a timeout: `providers.no_reply`) has no status
and is the server's: `server_side` is true, and the loop waits on the long curve,
`retry_wait(attempt, transport=True)`, rather than the short one a reply the
model got wrong gets (`runner.py`). Any other failure without a status is a fault
of our own code that built or sent the request, a `KeyError` or a `TypeError`: it
is asked again `other_errors_retry` times (standard 0), and a request not asked
again leaves its document unfinished like an unserved one, the run going on, a
later run reading the document again, and the log naming the fault with the place
in the code where it arose (owner decision 2026-11-12; until then such a fault
counted as the server's and was asked again without a limit). A 429, a 5xx or a timeout is `unserved`:
the server was asked and did not do the work, which says nothing about the
request, so it is `server_side` too, waits on the long curve, and ends the
request as unserved if the run halts while the last attempt still got it. Any other 4xx refuses
the request itself (`runner.refused`, its status read from the exception or
from its response): a request too long for the model, or one our code built
wrong ("System message must be at the beginning.", a probe of 2026-11-01).
It is asked again after the short wait, `refusal_retry_most` times
at most, and a request refused to the end leaves its document unfinished like
an unserved one: the stamp is withheld, a later run reads the document again,
and the log names the request and the server's reason (owner decision
2026-11-09, so that nothing is lost without a word and a code error does not
hold the run until its time ends). Its passage ends as `no_answer`. The
compute request waits by the failures alone: a round of code, of fetching or
of taking is no failure.

The rule stands once and not in each loop. Of nine loops three kept all of
it: the search-sentence requests asked a refused request again without a
limit, and the compute request asked again at once after a server error,
asked a refused request again without a limit and left its document stamped
as finished when no attempt of it was served. A source check holds every request of the stage to
the rule (`tests/test_failures.py`).

What an unserved end means depends on the request. A find or a document field's
request that ends unserved leaves a hole for the field and passage with
`_why: "unserved"` (`surveyed.hole`; the harvest schema's `_why` has four values:
`unreachable`, `unserved`, `no_answer`, `cut_off`; `docpipe/extraction/schema.py`),
which carries the cause to the stamp (`not_happened`). The other requests, the
coordinate, list, names, search, check and follow requests and the search-sentence
and compute requests, return nothing, as they do for any failure (a coordinate whose
request did not answer ends `unanswered`); what marks the document is
`Failures.given_up`, which counts it in the registry `UNSERVED` (`runner.py`), so
the document is not stamped and a resume reads it again. The search sentence the
run writes once per parameter belongs to no document and is counted under
`None`. The review is not counted there, as its end is told another way: it is a
pass over a written harvest whose row without a flag the next review reads again
(`review.py`).

A timeout counts because a server whose engine stopped taking requests keeps
its connections open until every request times out; those documents used to be
stamped with coordinates that were never read. It is recognised by the client's
timeout error (`openai.APITimeoutError`, `providers.ProviderTimeout`). A
connection that never arrived has no status and no timeout and stays
`unreachable`, under the more-than-half rule.

### The adaptive request limit

A fixed thread pool bounds how many requests can be sent at once; how many the
server can usefully answer at once moves with what is asked and with its own
queue. `throttle.start` (`throttle.py`) reads vLLM's `/metrics` every
`EXTRACT_LIMIT_POLL` seconds and steers one `AdaptiveLimit` every client waits
in (`runner._client`, `runner.py`), additive increase / multiplicative
decrease: it grows while the KV cache stays under `EXTRACT_LIMIT_KV_GROW` and
the limit is actually being reached, and steps back when the KV cache reaches
`EXTRACT_LIMIT_KV_HIGH` or the server preempts (`throttle.Controller.decide`,
`throttle.py`), and after a step back it is held `limit_hold_samples` looks.
Requests waiting at the server are no reason either way (owner decision
2026-12-12, "Bremse am Speicher"): with long prompts a request waits for the
server's step nearly always, and a limit that fell on two looks with any
request waiting held a scenario harvest at 16 requests for an hour
and a half while the KV cache of its server stood at 22 to 64 percent. With
`EXTRACT_LIMIT_TPOT_MAX` set, a sample whose mean seconds per output token lie
above it is a fourth reason; unset, the token time never steps the limit down,
since it grows with every sequence in the batch while the tokens per second of
the whole batch still rise. The limit starts at `EXTRACT_LIMIT_START`, moves in
steps of `EXTRACT_LIMIT_STEP` between `EXTRACT_LIMIT_MIN` and
`EXTRACT_LIMIT_MAX`, and is multiplied by `EXTRACT_LIMIT_BACKOFF` on a step
down.

A hosted API has no `/metrics` and no queue to read. There `throttle.start_hosted`
steers the limit with a `RateController` from what the API itself says, the 429
replies that close the provider's gate: it starts at the minimum, grows by one
step while every request is served and the limit is in use (not while the gate
is closed), and steps back by the back-off factor each time the API asks to
wait.

While the limit is on, the requests open at once are bounded by it, up to
`EXTRACT_LIMIT_MAX`, and not by the pools: the finds and the
coordinates of a document run side by side on a pool the size of the limit's maximum
(`runner.AHEAD`), the rule `compute_parallel` (`EXTRACT_FIELD_PARALLEL`) bounds
the questions of the compute step at once and is warned about where it is lower
than the limit's maximum, and the rule `documents_in_flight`
(`EXTRACT_BATCH_DOCS`) bounds the documents read at once. A
server of one's own with no `/metrics` gets no adaptive limit at all, the pools
alone deciding. The rule `limit_adaptive` (`EXTRACT_LIMIT_ADAPTIVE=0`) turns it
off (`runner.start_limit`, `runner.py`); `docpipe benchmark` holds both of its
runs to one request at a time through `limit_adaptive`, `documents_in_flight` and
`compute_parallel` (`docpipe/extraction/benchmark.py`).

While the limit is on, every model request of the run goes through one
dispatcher thread and one queue (`scheduler.py`), served oldest document first,
a document's rank being the order in which it first asked; a request that
belongs to no document, the one search sentence a run writes for a parameter and
keeps for every document, goes before every document. A search sentence written for one document waits in that
document's turn, although a thread of a pool sends it (`runner.document_anchor`,
owner decision 2026-11-07). The limit still
decides how many requests are open. A request's timeout starts when it is sent,
not while it waits, and a waiting request can be withdrawn (`Ticket`), after
which it is never sent. A request that timed out is repeated with the time of
a repeat (`EXTRACT_RETRY_TIMEOUT`), or with its own where that is longer; one
that ended on a server error keeps its time. The rule stands in the client
every request of the stage goes out on (`runner._client`,
`scheduler.Repeats`), not in each retry loop, where six of nine had lacked it:
a repeat is the calling thread's next request with the same messages, since
every loop asks again unchanged after a failure and with one more message
after a reply. A queue that can send no more ends every waiting and
every later request with the reason (`Scheduler._close`): its callers wait
without a limit, and a probe whose dispatcher had died stood two hours on a
node doing nothing until its time limit.

A request sent word for word a second time in the same document is not sent
(owner decision 2026-11-07, `scheduler.Once` in `Repeats`): it gets the first
one's answer, and one sent while its twin is still out waits for that answer.
Word for word is everything the request sends but its timeout
(`scheduler.request_key`). A request of no document, such as the run's search sentence, is
sent every time, and so is one whose twin ended without an answer. A request
names its document only while it is sent (`runner._for`), so a thread that
sent for one document leaves it behind for no later request. The answer
given again carries no usage (`scheduler.answered_again`), so no token is
counted twice; its event in the trace says `once`, and the stats count it
under `answered_once` and not as a request. A document's
answers are kept while it is read and go when it is done
(`scheduler.read_out`, called by `harvest_documents` for each document it
ran): a run reads many documents at once, and a fixed number of documents
kept would forget the answers of one still being read.

The same limit decides how many documents are in flight. `runner.document_room`
lets one more document start, one per look and a look every second, while the
model requests in flight stay below the limit; `harvest_documents` and
`topup.run_open` take it as `room`. A fixed count did not follow the load: 64
documents read to their end each held one request open and the server ran at a
fifth of its cache with nothing waiting. Planning sends nothing, so a document
that is still planning does not hold the next one back. Without a steered limit
(no `/metrics`, or `EXTRACT_LIMIT_ADAPTIVE=0`) the ceiling `EXTRACT_BATCH_DOCS`
alone decides.

### Counting the prompt

A request is sized to the window before it is sent, so the prompt has to be
counted. For a self-hosted server `runner.start_counting`, called at the start
of a run next to `start_limit`, loads the served model's own tokenizer
(`transformers.AutoTokenizer.from_pretrained(LLM_MODEL)`, from the local model
cache, `HF_HOME`) and sets `runner.PROMPT_COUNTER`, a `PromptCounter`. It runs the
messages through the model's chat template with the `chat_template_kwargs`
every request carries and counts the tokens exactly; a crop still counts
`IMAGE_TOKENS`, the most one can take. Threads count side by side: a fast
tokenizer's `encode_batch` reads the tokenizer without changing it and lets go
of the interpreter lock while it counts. A slow tokenizer (Qwen4's is one) is
not safe to share between threads and holds that lock while it counts, so it
counts in worker processes (`counting.Workers`), each with the tokenizer loaded
once, as many as the job has cores but two: with 16 threads, Qwen4's tokenizer
counted 107 search prompts of 3,000 tokens a second under one lock, against
1,758 for a fast tokenizer of the same words. Counted one at a time under a lock, 3.6 ms for a search
request of 3,500 tokens, the whole run sent at most 275 requests a second, and
the node check of a rehearsal kept 216 rows open with two requests
in flight. A tokenizer that cannot be loaded ends
the run at that point, before the first request; the run counts once through
the worker processes there, so workers that cannot load a slow one end it as
well. A model whose tokenizer is
program code of its own repository (Qwen4's is) loads only where the rule
`trust_remote_code` (`LLM_TRUST_REMOTE_CODE=1`) allows that code, as its server
does; off, the default, loads only tokenizers transformers knows. A hosted API (its tokenizer is
its own) and a recorded run (nothing is sent) keep the old estimate, characters
divided by `PROMPT_CHARS_PER_TOKEN`, estimated high.

Every request is sent, however short the answer its step asks for. It is not
sent only where the window does not leave its answer the least room
(`runner.least_room`): the answer it asks for, or the rule
`least_answer_tokens` (512) where it asks for more. Such a request counts as an
answer that was cut off, which its caller divides where what it shows can be
divided (rule `split_cut_off`). This holds for
the checks that a find speaks about the value (256 tokens), the search sentence
(300) and the assignment of a number no question took (256) as for the rest
(owner decision 2026-11-25).

The estimate ran short on tables of figures, where every digit is a token of
its own: requests went out one token over the window and were refused. On
vLLM before 0.28 a refused request that carried a crop also broke the server's
multimodal cache (CVE-2026-105753), after which the engine took no more
requests, which is how requests came to time out in bulk (see the unserved
rule above). vLLM 0.28 and later recover: a request that hits a stale cache
entry fails once.

### Value and quote are apart

Owner decisions 2026-11-24, for every profile, kwp included. Only the quote must
be character-exact: it is the line the model's address names, and it is what the
reader sees as evidence. The value must not be invented, but it is told cleanly,
without the artefacts of its line: a footnote mark, the text around it, the
hyphen and space a line end left in a word. From the line "Jane Q. Doe1,* and John
Smi- th2 are with" the values are "Jane Q. Doe" and "John Smith"; the prompts of
`find` and `docfield` say so, with such an example of their own profile.

The rule `answer_leaves_out` (`verify.left_out`) says how much the words of an
answer may leave out of the line they are taken from:

| Choice | The words stand in the line when |
|---|---|
| `words` (the standard, every profile) | every word of the answer stands in the line, in the same order; the line may print more between two words, and inside a word only characters that are neither letters nor digits may be missing |
| `marks` | the same, but between two words the line may print only characters that are no letters (a footnote mark, a line number) |
| `nothing` | the words stand in the line as they are |

Under no choice is a letter or a digit added, changed or put in another order. A
number stays the number the line prints: with its sign and every sign between its
digits, and never a piece of a longer number ("12" stands in neither "1.155,2" nor
"312", "4.5" not in "45", "-5" not in "5"); an answer without any letter is a
number alone and stands in its line as it is, so the numbers of a profile are read
as before. A word is looked for as a value has always been looked for in its quote,
as a run of characters: the line may print a letter right at it, the footnote mark
"a" of "Garciaa,b" or the next word where the space between two is lost. An accent
counts for nothing on either side, since one a text layer tore off its letter is
found only so; case is folded unless the rule `match_case` says it counts. The name
of an entry of a list is looked for as it is, and a longer entry of another option
at the place of a wording still wins.

Every place that holds an answer's own words to its quote asks the same question
(`verify.said_in`: as they are, or with what the rule lets them leave out), so that
none refuses what the reading took: the reading of a find (`addressed.resolve`,
`words_not_in_line`), the check of a value (`verify.value_in_quote`), of a
coordinate (`pipeline.answer_in_quote`), of a print that no entry of its list fits
(`pipeline._print_read`, the unit), of the plan's word for a year
(`pipeline.named_year`) and of a review answer (`review.backed`). They stay the two
checks the owner allows, the quote stands in a shown line and the answer stands in
the quote; the rule only widens what "stands in" means for words. No new reason for
a refusal comes with it.

A text value that left something out of its line keeps the line's own wording
beside it: `value_raw` holds "John Smi- th" where the value is "John Smith", the
stretch of the line from the first of its words to the last. A value that stands
in its line as it is has no `value_raw`, whatever marks stand right at it, as ever.

The request for a field asked once per document can also show the spec's example
of the field (rule `field_example`, off in the default profile and in kwp, on in
the steps `publication_title`, `document_fields` and `sentences` of the scenarios
profile), and so can the request that writes a field's search sentence. It is a
part of its own
beside the field (`example`, the input `field_example` of the presets `docfield`
and `sentences`):
the line a document prints (`line`) and the values it gives (`values`; a value of a
list as its words and the name of its entry, `entry_name`, since an answer names an
entry by its number in the request's list), `addressed.field_example`. Only a
request that carries one is told what it is (the part `with: example` of the
prompt). It says what a value of the field is more plainly than a description and
takes room in each request that shows it.

### Merging a coordinate

`pipeline.merge_field` folds each field's answers onto the open rows,
holding every answer to the two clauses the value's own quote is held to:
its cited passage sits verbatim in a shown source, and it contains the
answer, with a floor of the rule `quote_min_chars` so that a quote names a place.
Those are the check for a quote (`pipeline.py`). Where the place is looked for is
the rule `check_quote_shown` (`pipeline.place_of`): on, the standard, a quote has
to stand in a shown source; off, a quote that stands in nothing shown is looked
for, character for character, in every passage of the document, the first passage
in the document's order that holds it is the value's place and source, and a quote
that stands nowhere falls all the same (owner decision 2026-11-12). The same rule
places a number the calculation takes (`reading.passage_of`) and a find whose
quote stands in another passage than the one asked (`addressed.resolve`, the find
then read as one of that passage); the quote is checked at its place either way
(`verify.verify_tuple`). An address that names no shown line is asked again
whatever the rule says. Without its own `value_raw`
wording, a closed-list answer's quote is checked against every spelling the
spec lists for the chosen option, not only its label: the real classes
carry the ontology's English names, which stand in no German plan, and
corpus_m5 had dropped 284,643 quantity answers on exactly that gap before
this widened (`answer_in_quote`, `pipeline.py`, owner's decision
2026-09-13); a wording that is given still has to stand in the quote
itself (as it is, or with what `answer_leaves_out` lets it leave out, never for
the name of a list's entry). A wording speaks only for a choice from a list: a
text answer is its own wording and has to stand in its quote itself, whatever is
written beside it (owner decision 2026-11-04). The same holds for a name on an axis
of names: its own quote prints it and its raw is the name itself. Only an
entry listed beside the names (`Axis.beside`, `fields.beside_names`; below,
Coordinates) is read from a wording: the answer naming it is read where its
`value_raw`, or else one of its spellings, stands in its quote
(`pipeline.answer_in_quote`), is stored as its `out:` key, and keeps the
wording in `<axis>_raw`. A year counts only where its own four digits stand in the quote
in one run, so "2.022 MWh" no longer backs the year 2022 though a dated
"31.12.2022" still does; and a spelling counts only where no longer
entry of another option of the same list stands at that spot, so a bare
"MWh" is not backed by a passage's "MWh/a", though the chosen option's
own longer spelling still is (`stands_in`, `pipeline.py`, owner's
decision 2026-09-23). A closed-list coordinate answers a third clause
too: naming one of
the list's own entries, by label, spelling or URI, or it is never marked
read (`option_named`, `not_an_option`, `pipeline.py`, the owner's
rule of 2026-09-11). The same rule holds for the value of a category
parameter: the list request shows its list and takes one entry, or `""` with the
wording in `value_raw` (see Entries of a list), and an answer
that names none of the list's entries is never marked read (`not_an_option`). A
row that reads no entry keeps its wording, is refused for its value (`value …
not in vocabulary`). Which table the
passage belongs to, how far from the row it stands and which column of a
table it heads are the model's reading, not a rule. Failures are recorded
separately, `unquoted` against `unbacked`, so a retry can name what to fix. A
coordinate already read once is never overwritten by a later window
(`pipeline.py`). A wording naming no token of the option
it claims is counted `raw_foreign` rather than trusted silently.

### Folding and verification

`pipeline.fold_claims` hands every claim to `verify.verify_tuple`, the
last check against the spec's closed lists and the literal source text. A
number is compared digit for digit after `canonical_number` normalises
locale grouping and decimal marks; a category or text value is compared
case- and whitespace-folded against its own wording, through `verify.flat`, or
with what `answer_leaves_out` lets a wording leave out (`verify.left_out`)
(`verify.py`): a category's wording is its `value_raw` where one is given,
any other value's is the value itself (`verify.wording_of`, owner decision
2026-11-04). A category value that is none of its list's entries is
refused (`value ... not in vocabulary`), and a grown list reopens that
answer space for `remap` (`refused_spaces`); a value left out with its
wording in `value_raw` is the answer that no entry fits and is kept. The set of numbers a quote is checked against,
`numbers_in` (`verify.py`), also credits the year of a dotted
German date, "09.12.2025" or "03.2030", since read as one token it is the
ungrouped number 09122025 and the year it plainly prints would otherwise
be missing from that set: 12 years were dropped so on the corpus_m5
canary. That fold now runs `unicodedata.normalize("NFKC", ...)`
first and maps the quotation-mark, dash and thin-space variants and the
soft hyphen onto one spelling each, and drops the markup of a transcribed
table, a `<br>` and the `**` of bold, before the existing whitespace
collapse: the passage comes out of the PDF and the quote out of the
model, through two different encoders, and a ligature, a decomposed
umlaut or „Bestand" against "Bestand" used to read as two different
sentences. Not a new check: the shape both sides of the one existing
comparison are brought into. Measured on corpus_m5, before this fold
existed: 1,458 claims were refused as `quote not found in the source it
cites` and 17,422 values were downgraded to `unbacked` for exactly this
gap between two encoders.

A quote that is not in its source is refused: the request asks the model
again with the reason while it can still answer (the follow-up, see Asking again:
follow-ups; for a coordinate `merge_field` checks it as the answer comes), and
nothing rebuilds a quote from the source (owner decision 2026-11-05:
the check is only whether the quote the model gave stands in the text it
was shown). A verified tuple's tier comes from its source
alone, not whether the quote could be placed on the page:
`text_located` for prose, `visual_source` for a table transcription or
figure description or transcription, an uncheckable model reading of a picture. A prose
quote that could not be placed on the PDF page still keeps the
`text_located` tier; it only gains a `not_located` flag (`verify.py`).
Non-fatal findings are carried as flags: `computed`
(a sandbox result checked against its own printed output), `catalogue` (a
value a profile looked up outside the document, below),
`not_located`, `unmapped:<axis>:<wording>`, and, for an amount over a
span, `period:unstated` when the spec says the entry chosen for the unit
names no period (`names_period: false`).

### The compute step

A value read from a passage is what stands there, so from where it stands
nothing is ever missing: of six test cases the rows prompt of the time took the
sandbox in none, a request of its own naming the number wanted in four. A tool is used where a
question stands open, so this step asks that question itself (owner decision
2026-11-02). It runs inside the run, after a document is folded and before its
file is written (the preset `compute`, target `computed`, a step at the end of the
flow, `flow.ENDS`; `runner.make_computer` builds the first message of each question
from the step's inputs, `compute.py`), and works from rows that
passed `verify_tuple`. The step does not exist for a profile that names no open
question (`compute.py` of the profile, `questions`) or writes no prompt
(`extraction/compute`), or for a run without a sandbox: a number the model works
out itself has no evidence, and the log says that the run computes nothing
(owner decision 2026-11-13). A stop during the step leaves the document unwritten,
like one half read.

kwp names two kinds of question (`profiles/kwp/compute.py`):

- **A share without its absolute number:** a `share` with its year, scenario and
  `whole` read and no amount of the same carrier, sector and technology in that
  frame. Every amount in that frame that covers it is offered, and the share is
  asked with none offered too: the model says which number is the whole, takes
  it from a passage of the plan (see below), or says there is none (owner
  decision 2026-11-05). On eight plans 71 percent of 3,323 shares had their
  absolute number printed and 13 percent had a total but no absolute number; in
  a sample of 12 of those, about 7 totals fitted. In the probe of 2026-11-03
  every wrong whole was a total of another scope, all final energy for a share
  of the heat only or the heat consumption for a share of the district heating's
  generation, and the right one had not been offered.
- **Parts without their sum:** a sum closes exactly one axis (`carrier`, `sector`,
  `technology`, or the area, where sub-areas are told apart by name), so the parts
  agree on everything else and none says it is the total. Parts may stand in
  several passages. Only an amount over a span qualifies, `integrated` in the
  spec: two peak loads do not add up. An `out:` quantity is a number the gate
  closed and is no part.

A zero is neither a part, a share nor a total: it adds nothing, and rows of it
fill plans' tables.

A sum over passages must not count one statement twice (`one_statement`): the
same part with the same number, within the graph file's rule `rounding_tolerance`, in two
passages or under one quote, in any unit, since `value_target` is compared. The
most precisely printed of them stays. Two rows of one passage under two quotes
are two rows. A set whose largest number is the sum of the others has printed
its sum under another word and is not asked. What cannot be told by machine stays
with the model and its prompt: a part contained in another, alternatives of one
plant, a list of only the largest parts. A part missing from the numbers is not
taken from a table instead: the sum would not follow from the numbers it names.

Each question is a conversation of its own. The run keeps a conversation for each
value in progress, up to the rule `conversation_kept_values` (20000; 0 never
clears): when a value is asked while more are held, all the conversations are
cleared at once and the values in progress restart with an empty one. The log
says so and the run's statistics count it (`conversations_cleared` in the
trace). The request names the number wanted,
the numbers with their quotes and what was read about them, and their passages;
parts in different units are shown in the unit of the first. It has the
tools of the plan's text (`reading.Gathered`, owner decision 2026-11-05): under `more` the
model asks for the next or the previous section, a table or figure by its
placeholder, a list of the passages matching a pattern, a list of those nearest
a sentence it writes as the plan would print it (`similar`, ranked as the
search ranks the plan; the list shows its passages, not the sentence), or a
passage of such a list, whole where it fits the window and else in parts, and
what came of it follows the answer that asked for it as a
message of the same conversation (`more`, `hits`, `not_found`, owner decisions
2026-11-07). A passage that does not fit the room is shown in parts, the first now
and the others when the model asks for them with `{"get": "part", "id": ..., "part":
n}`; each part carries its heading and its entry says "n of m". A part shows the
fixed lines (title, head, foot lines) and the rows its rows stand under (group rows
and indented parent rows), as the pieces of the index do, and keeps its own line
numbers. A part the model asks for that no longer fits the room left now is split
anew together with the parts not shown yet, at that room: the parts shown keep their
numbers and the count grows; a part that the new split left empty is answered as
`unknown`. A hit starts at the part that holds its line, found by its line number
(`lookup.hit_line`). A hit list (a pattern or `similar` list) that does not fit is
shown in parts too, each list under its own id (`L1`, `L2`, ...) with `part` ("n of
m") and `total`, the next part fetched with the same ask, `{"get": "part", "id":
"L1", "part": n}`; a hit that does not fit alone is missed as `too_long`, never cut.
The fit check of a fetch judges the follow-up message as it is sent
(`Gathered.fetch(..., render=parts.follow_up)`). A round that fetched something
new is no attempt; the window bounds how many there are. The trace field `searched` counts searches, not the parts
of their lists. For a share the model may take its whole from a
passage it was shown, `{"take": {...}}` with the parameter, the number, one of
its units, a quantity from its list with the plan's word for it, and a quote.
It names no passage: the number is read from the passage its quote stands in, of
all the request showed (`reading.passage_of`), as the quote of a value is (owner
decision 2026-11-05): a passage, its title, a hit's line or title, each under
the passage it was shown with (`reading.Gathered.evidence`), so a whole may
come from the line of a hit the model never fetched. It is read like any other
(`verify_tuple`: the quote in the passage, the number in the quote, the unit
one the parameter accepts), its quantity like any coordinate
(`answer_in_quote`), and year, scenario and area are the share's
(`take_whole`). A number taken follows the answer that took it as
`{"numbers": [entry]}` after the words `compute_taken`, the next `N`, and
stands in `numbers`; one not taken is told why. It is an input of the computed
row and no row of its own. The model answers with `{"action": "python", "code":
...}`, the sandbox runs the code with `numbers`, `sources` (the passages shown
and fetched) and `tables` as in the chat, and its output, whole, follows the answer
that ran it, in the words of the `compute_output` phrase, which say what the
result looks like. Then the model answers `{"value": ..., "used": [...]}`, or
`{"value": null}` where there is nothing to compute. For a share the answer also quotes, from the passage of
the whole it chose, what that whole is (`quote`). The quote is checked like any
other, that it stands in that passage, and one that does not is told and asked
again (`unquoted`); no wording of the share is compared with it, since a whole
named in other words is the same whole (owner decision 2026-11-05). The quote is
kept on the last run as `cited`. A number without a code run that succeeded is
asked for again, told why. At most `EXTRACT_CODE_ROUNDS` runs; a share answered
from anything but one total makes no row.

The answer becomes a claim like any other and goes through `verify_tuple` under
the quote and passage of one of its numbers: the anchor, the share itself or the
first part. Its coordinates come from its numbers by code and are not asked. A
share's row takes parameter, quantity, unit, year, scenario and area from the
total, and carrier, sector, technology and `subject` from the share. A sum's row
keeps what its parts share, its closed axis is the total with state `derived`, and
its `subject` is `unstated`. `compute` holds the runs, and the last one the numbers
it was worked out from, each with quote and source, and what they make
(`expected`, the question's `makes`: the share of its one total, or the parts named
added up). The row is flagged `computed`, so it never stands above a printed number
in `settle`, and it is refused like any other when its value is not in the code's
output (`computed_in_output`). It is refused as well when it is not what its inputs
make, to the rounding it is written with: 116.1 stands for 116.05 to 116.15
(`computed_from_inputs`, owner decision 2026-11-03). Code that summed a column of
its table printed 1,948 t/a beside inputs of 20,345 and 1,399 t/a. A number worked out in a sandbox without naming its
inputs is held to its output alone.

The request runs these checks before it takes an answer, while the model can
still answer them (owner decision 2026-11-05). It folds the claim the same way
(`pipeline.fold_claims`) into a report of its own. A refusal goes back to the
model with its reason (`compute_rejected`), and the question is asked again, as
for any other fault. Run only once the conversation had ended, the checks refused
68 computed shares and 30 sums of an eight-plan probe, and the model never heard
why: a number not in the code's output, not what its inputs make, or no number
at all. Locating the quote only marks a row and refuses none, so the trial fold
goes without it. A question whose every answer is refused ends `unanswered`.

Two questions of one document that come to the same number with the same
coordinates are one statement, and the second row goes (profile `same`, owner
decision 2026-11-03). kwp compares every axis but `subject`, whose wording tells
only different numbers apart, as in the graph, and the number in its target unit
within the rule `rounding_tolerance`. One plan printed 27 % twice in one table row, and
both shares came to 116.1 GWh.

The time limit of a calculation, the rule `code_timeout_s`, goes to the sandbox
service with the code. The service runs for the smaller of that limit and its own
maximum, which stays the operator's, and answers with the limit it used
(`timeout_s`); a log line says where that was less than the rule asked. The
client waits the limit plus the rule `code_answer_wait_s` (30 s), since the
service answers only after the code ran and what it left was cleared.

A run the sandbox itself fails (no answer, an error of the service) is sent again
as often as the rule `code_resend` says; code that failed is not, since it fails
the same way again, and its error goes back to the model. Where the sandbox still
fails, the model is not told, the question ends `sandbox_failed` without a row,
and the log and the trace (`error`, `where: compute`) say so
(`code_exec.run_code`, owner decision 2026-11-13).

The trace has a `code` event per run and a `compute` event per question with how
it ended: `read`, `refused`, `same`, `none`, `too_long`, `unanswered`, `stopped`
or `sandbox_failed`,
and what it fetched, searched, took, was refused to take and misquoted, and how
many answers the row's check refused (`rejected`) with the last one's `reason`. The
stats count them as `computed_questions_by_kind_outcome`. The sandbox takes one
container at a time by default; `KWP_SANDBOX_PARALLEL` on the service and
`CODE_EXEC_PARALLEL` in the run widen that for a machine that has the cores.
The service keeps its containers for as long as it runs, one per
`KWP_SANDBOX_PARALLEL` (owner decision 2026-11-03), and clears each after a run:
every process but the container's own and every file in the work dir and the
temp dirs but the venv. A run then costs about half a second. A fresh container
per run cost two to twelve seconds from an image store on a network disk. The
service answers only once every container stands, which takes about half a
minute each, one after the other (`KWP_SANDBOX_READY_TIMEOUT`): a run that came
earlier made a container of its own while podman was still starting, and failed.
Under apptainer (`KWP_SANDBOX_BACKEND`) the containers are instances of a SIF
that stand in under a second each. A run there has a wrapper (`SUPERVISE`)
that sets its data limit and its time limit and is the subreaper of all the
run starts: a process the run left in a session of its own or behind a
double fork comes back to it, and it ends only when none is left, so the
run's output is closed when the run ends. Without it such a process went to
the instance's init, held the output open, and the service waited for it
(a rehearsal). The wrapper reports a run ended by a signal as 128
plus its number, as podman does, and a run it stopped at its time limit says
so on stderr; a call of apptainer that outlived its limit is killed with its
process group, and its output is let go after `PIPE_WAIT` seconds. The
clearing is the same as under podman and runs in the instance without the
wrapper, since it kills every process but the instance's own, and an
instance whose clearing failed is started anew before it serves again.

### Completing a document from outside it

After the compute step a profile may complete a document's rows from outside
the document (`runner.make_completer`, `profiles/<name>/completion.py:
complete(report, spec, db=)`, with the run's database for what the profile
looks up there), in the run and in the probe alike. Each lookup is
traced as `completion` with what it came to, and `stats.py` counts them by
outcome. scenarios looks up title, DOI, year and authors (see the profile): what the front
pages do not print and, where a DOI the publication carries itself finds the
record (the one the corpus index holds, or one read on a front page), what the
graph rule `catalogue_first_fields` names whatever they print (owner decisions
2026-11-24). From the record that is taken, the one such a DOI finds or else
the one the title finds, the fields of the profile rule `catalogue_adds`
(scenarios: `study_organisation`) get the record's values beside the printed
ones, once (not again where a record has given a value), each with what the
catalogue says it is (`catalogue.institution`); the outcome of the step names
them under `added` (owner decision 2026-11-25). A key to the record is always a row about this publication, never a
DOI read for a work it cites. Such a row is built like a computed one: its quote and its
passage are the read value it was looked up with, the record stands beside it
(`catalogue`), and the flag `catalogue` makes it a D. A looked-up row is about
this publication, so its coordinate `work` is decided by rule (state `derived`,
`THIS_PUBLICATION`) and not copied from the row it was found with; `fields.kept`
counts such a coordinate like one read.

### Trust levels

`trust.trust` grades every accepted tuple deterministically, from what
the harvest already recorded, no further model call and no tuned
threshold. Level A: its own text states it, every coordinate read.
Level B: the same, from an image transcription or a model-transcribed
page. Level C: open, a coordinate nobody read (`exhausted` or `unanswered`) or a number read off a figure's image that no text states (`read_off`, owner decision 2026-11-07), which is also what a value read from a figure's transcribed lines is flagged (`drawn`, owner decision 2026-11-08, see Transcribing the figures), and nothing that speaks against what was read. Level D: in
doubt, one of the following holds: a coordinate the sweep could not back, a
computed number, a second reading that came to something
else, or a contested identity decided at graph build time; a value that is
both open and in doubt is a D. A C wants its gap filled, a D wants a person
to look at what was read. Where a coordinate's
passage stands is no reason. A second
reading from `--review`, described under The passes that revisit a harvest,
never raises a level and marks nothing `corroborated`: it reads the same place
again, and one place counts once.
`trust.document_summary`
folds one document's tuples into a closing line, its level distribution
and reason counts. See [how much of a value the run can stand
behind](../contract/trust.md) for the full list.

### The harvest file, the stamp and the trace

Before any of that is computed, `runner.finish_document` calls
`pipeline.drop_repeats` (`pipeline.py`), which removes a row that
agrees with an earlier row of the same document in every field but
`provenance`: the same reading written twice by two different requests
is one reading, not two, and counting it twice would throw off the
parameter states and the summary computed next from it. `provenance` is
left out of the comparison because it is about the writing and not the
reading; the first of a repeated pair is kept, so the file stays in the
order the harvest produced. Measured on corpus_m5, which ran with no
such pass: 1,152 of 62,290 tuples were repeats, in 192 documents, up to
77 in one plan, and one office name written eleven times.

`pipeline.write_report` writes one document's tuples, refusals, parameter
states and closing summary to a temp file and only replaces the real
`.jsonl` once complete, so a killed process cannot leave a truncated
harvest; every rewrite in this stage follows the same rule, and none replaces
a file without first keeping the old one (see Archive and stats). The stamp is
withheld until `runner.finish_document` decides a harvest genuinely
happened, not merely that a file was written, and it removes an earlier
stamp before it writes the file (`runner.py`); see Failure modes
for when it withholds one. What the stamp records,
`_stamp_current`, is deliberately not one hash over the whole spec file:
`spec.fingerprints` computes one sha per question, so `runner.stale`
names exactly which one moved. The earlier whole-file design cost this
project directly: one new vocabulary spelling made all 1,082 documents
stale at once, about 93 GPU hours to re-read a corpus over one word
(`remap.py`). The coarse `spec` key is compared only while no finer
key exists; once fine keys exist, a changed value and a dropped
question are both checked. A parameter added to the spec is the one change
that leaves a stored stamp without a key altogether: `parameter/<uri>` is
absent from it, the document reads stale in that key, and a harvest would
read it again from its first passage for the sake of one parameter. A
resume that finds such a document says so beside the usual warning, naming
the parameters and `--top-up-parameters` (`already_done` in `runner.py`), and that pass appends them without reading the
document again where nothing else moved. The `value/<uri>` key of a category parameter
counts the classes of its list and their spellings, which is all the rows
request shows the model, and not their definitions. A stored scenarios stamp
written while the definitions were counted holds another digest, so it reports
that key stale once: `--remap` settles it with no model, and `--force-stale`
first would read the documents again for nothing.

The stamp also names the PDF. `document` holds the sha256 and the size of the
file as the database recorded them (`stamp_record`), and that sha256 is
compared (`document_moved`): where the stamp and this run both carry one and
the two differ, the document is stale as if an ontology key had moved. The run
names it in a warning ("another PDF than the one it was read from"), skips it,
and reads it again only under `--force-stale`, which stamps it anew. A stamp
without the key is not compared, and neither is a document whose database row
holds no checksum, so no existing corpus turns stale by this. The checksum is
the one the database took when it first met the file (`Documents.sha256`,
filled by ingest, or once for a row from before the record). Ingest does not
refresh it when a file is replaced under the same name: it only warns when the
size differs. So the comparison can fire when the `Documents` row is made anew,
after a rebuild of the database from a changed PDF, and not for a file edited
in place. The stamp also records, under the same `document` key, the holes the document
had when it was read: the tables and figures stage 5 left without content, which
the run reads with the document (`runner.note_documents`, registry
`docpipe/extraction/holes.py`; owner request 2026-11-19). A dimension whose search
found nothing in such a document ends in the state of the case
`unstated_with_holes`, and a field with no value and nothing refused in
`parameter_with_holes`, both `exhausted` by default (see
[the states](../contract/states.md)): what is not found may stand in what has no
content. A hole that has content since makes the document work again
(`runner.holes_filled`, `runner.already_done`): the next harvest reads it without
`--force-stale`. A top-up and a remap never read a PDF, so they neither earn nor lose
the key; the pass that appends a parameter holds the stamp against it, leaves a
document whose PDF moved stale as a whole, and never writes it. `docpipe
estimate` counts such a document as stale the way the run does. Beside every harvest sits
`trace/<document>.trace.jsonl.gz`, on by default and disabled with
`EXTRACT_TRACE=0`; stages 4 and 5 write their request logs in the same line form in each document's folder, `refinement.trace.jsonl.gz` and `visuals.trace.jsonl.gz`, with events of their own kinds that name the document by its folder (the trace record schema below is the harvest's). Every event that reports a model request carries the
request as it was sent (`input`) and what came back (`output`: the reply, or
the error the request ended in), taken where every request of the stage
passes (`scheduler.Repeats`, `trace.exchanged`) and put into the next event
of the same thread that reports it (owner decision 2026-11-05). With it go the
request's times in seconds since the epoch, to the millisecond (owner decision
2026-11-07): `asked_at`, when the caller asked; `sent_at`, when the request
left the run's queue for the server, absent where no queue held it; and
`answered_at`, when its answer or its error came. Without them a run could not
say why on average only 2.7 requests were with the server at once, whether
they waited for a place or asked one after another. A text the
requests of a document repeat, such as a system prompt, a reply format, a
passage, a list of options or a picture, stands once in its trace as a
`piece` event that the requests refer to by hash; a JSON payload is split at
its top-level keys first, where one of the trace's writings (`trace.DUMPS`)
made it, and a text whose form none of them writes (the harvest indents its
messages by one) is not read as JSON at all; `trace.sent` puts each request
back together character for character. The readers (`trace.lines`, `trace.files`,
`trace.path_of`) also read a trace an earlier run wrote uncompressed as
`<document>.trace.jsonl`, and stop where a killed run left the file.
One thread writes every file (`trace._write_all`, owner decision 2026-12-08,
"Ja, wie die Ernte"): a thread that traces hands its line over and goes on.
With every line written under one lock by the thread that traced it, the
threads of a node check waited three quarters of their time for that lock,
since its holder gave the interpreter up for the compression and the disk
while it held it (31,487 requests over the stored harvest of two plans,
2026-12-09). The writer writes the lines of a document it finds waiting in
one go; `trace.flush`, `trace.close` and `trace.set_head` wait until every
line handed over before them is written, and the end of the process writes
what is left.

The trace holds what a run needs to be reconstructed (owner decision
2026-11-14). It opens with one `run` event per document: the code's true commit
(read from the archive's export-subst stamp by `docpipe/_revision.py`, so a
tree without a `.git` still names it), the image's revision, the profile, the
models of the requests, the embedder and the reranker, every rule in effect
with where each came from, and the flow's drawing. What the editor never
shows is written blank: a rule that says it is a secret (`secret`, such as
`llm_api_key`), and a name no rule defines that ends as a secret's name does
(`settings.SECRET_NAME`); an address keeps its host but not the user and
password before it. Every other rule is written whole, `max_tokens` too, and
a long value is a `piece`.

- **Requests.** Every request event carries `rid`, its number within the
  document. A follow-up, a re-ask with a picture and a re-ask with fetched
  pieces carry `of`, the `rid` of the request they follow. A request of "Ask
  the model" also carries `blocks` (a letter to the kind, passage, first and
  last line and first number shown), `pieces` (kind, passage, piece index,
  search id and place of each piece it showed) and `sid`, the search that
  fetched its pieces.
- **Searches.** A search has a number, `sid`. `search` holds its sentences,
  what it is for (a box, parameter, coordinate, value or owner), its budget and
  its shares. `vector` holds, per kind, the places of the vector search up to
  the rule `trace_vector_places` (default 100) as passage and similarity, the
  count per kind, the passages left out, whether the sentence's vectors came
  from the cache or were embedded, and the milliseconds. `rerank` holds the
  level (passages or pieces), the model, the pool rule, the drawn passages, the
  draws, `upto`, the hash of the seed, the pool in its new order with its
  scores, the count of the rest, the pairs scored, kept and waited for, and the
  milliseconds. `words` and `pages` hold what the word index and the page
  index added to the search (rules `search_words`, `search_pages`): the
  passages, or the pages and the passages standing on them, and the
  milliseconds. `pick` holds the pieces taken, each with its place in the
  search order and the vector place of its passage.
- **Finds.** `finds` says what became of each find of an answer: its address
  and place, whether it was held or why not and, for a coordinate, the answers
  and states; `stage` is `values`, `coordinate` or `keep`, and `of` names the
  request.
- **Flow.** `step` is written for every node that ran: node id, kind, box,
  where, whether its condition passed it, the way of an "if", the turns and why
  a round ended (`used_up`, `stop`, `no_draw` or `most`), the items of an
  "each", whether it failed, when it started and the milliseconds. `outcome`
  says what a question of "Ask the model" came to: box, target, the requests
  asked, the refusals by reason, and whether it was answered, its finds, zero,
  another passage, follow-ups and any refusal.
- **Asking again.** `retry` is written each time a request, a search, an
  embedding or a rerank is asked again: what, the attempt, why (`server`,
  `refused`, `form` or `ours`) and the seconds waited. `fetch` says what an
  answer asked to see itself and the pieces each ask gave, `of` the request.

Every tuple, refusal, parameter state and summary line is checked
against the published schema before it is written:
`_harvest_validators` builds one `jsonschema` validator per branch from
`schema.build(spec)["harvest"]`, run by `check_against_schema` inside
`finish_document` on every call carrying a spec (`runner.py`), and
by the pass that appends a parameter before it writes. A
row the schema refuses is counted
and logged as an `invalid` trace event, never withheld, since blocking on
a schema mismatch would turn a documentation defect into a data loss.
The preflight (`docpipe preflight`, see The check before a run) calls
`schema.build` directly, ahead of any run, to confirm a profile's published
schema file is current (`preflight.audit`, the checks `schema present` and
`schema current`). `python -m docpipe.extraction.schema <name> --write` writes
that file into the profile's directory, from the spec the profile names
(`extraction.SPEC_PATH`), wherever it lies.

### The passes that revisit a harvest

Each of these passes is a flow of its own, `top_up`, `top_up_open`,
`top_up_parameters`, `remap`, `recheck`, `review` or `start_at` (and `example`,
which runs a field's example), a file under `flows/` of the default profile
(`docpipe/extraction/passflow.py`, `passboxes.py`) that a profile may replace by
a file of the same name. The second reading and the example are steps of "Ask the
model" there (the presets `review` and `example`, targets `review_marks` and
`example_proposal`); a pass runs such a step by its target's `pass_run`
(`passflow.act_of`), and `runner.make_review_asker` and
`compile.cli.ask_for_example` build their first message from the step's inputs. Each switch of the call (`--top-up`, `--top-up-open`,
`--top-up-parameters`, `--remap`, `--recheck`, `--review`, `--node-check`, `--start-at`) runs
its flow, and `--flow NAME` runs any flow by name, `main` being the harvest. The
Flow tab of [the editor](editor.md) draws and edits them.

Six passes act on a harvest already written, without starting a
document over from its first passage, and they differ in what they cost
and what they may touch. What changed decides which one applies:

```mermaid
flowchart TD
    change[Something changed] --> kind{What changed}
    kind -->|A vocabulary label or class| remap[remap: no model; the harvest, the spec and, for lists closed per document, the database read-only]
    kind -->|One parameter's or one axis's own question| sweepable{Is it one sweepable coordinate}
    sweepable -->|Yes| topup[top up: resweep only that coordinate, needs the model]
    sweepable -->|No: a frame axis, a gate, or a dynamic axis with no list| stale[The document stays stale as a whole: the next harvest redoes it]
    kind -->|A parameter the spec has gained| added{Did anything else move}
    added -->|No, or only a sweepable coordinate| append[a new parameter: append pass, needs the model]
    added -->|Yes: a reworded or removed parameter, a list, the PDF, rows derived otherwise, no per-parameter stamp| stale
    kind -->|Nothing in the spec: the run left coordinates open or passages unread| open[top up open: ask the open coordinates again to the end of the document and read the passages never asked, needs the model, no stamp key moves]
    kind -->|A prompt's wording or the served model| noted[Recorded in the stamp, never compared: nothing is forced]
    kind -->|Only the serializer or the graph mapping| serialize[serialize again: no harvest touched]
```

| Pass | Needs | May touch | Leaves the stamp |
|---|---|---|---|
| `--recheck` | No model, no GPU, no index; the corpus database, read-only, where the profile closes lists per document | Every tuple's coordinates | Clears every stamp in the directory (unless `--keep-stamps`), except a document left alone |
| `--remap` | No model, no GPU, no index; the corpus database, read-only, where the profile closes lists per document | A category coordinate's mapped class | Writes forward only the answer spaces it fully settled; a document left alone keeps its stamp |
| `--top-up` | The model, the FAISS index, the embedder, the database | One named coordinate of every row that has it | Writes forward only the exact stamp keys it could settle, and none when one of its requests ended on a 429 or a 5xx, timed out, was refused to the end or failed in our own code |
| `--top-up-parameters` | The model, the FAISS index, the embedder, the database | Nothing that is stored: it appends the rows, refusals and state line of each parameter the spec gained, and builds the summary line again | Writes forward the keys of the parameters it appended and of the questions the addition alone moved, and none for a document it did not read completely |
| `--top-up-open` | The model, the FAISS index, the embedder, the database and the harvest's traces; a document without a trace is skipped | The coordinates a stored row left `exhausted`, `unanswered` or `unbacked` (an answer replaces the block, a coordinate still open keeps its old one), and it appends the rows of the passages the harvest never asked | Moves no key; enters `top-up-open` and `rest` in `producers`, and a document whose list holds `rest` is not read again |
| `--review` | The model, and the crops for image-attached prompts | Only a row's `flags` | Adds `review/prompt` and `review/model`, compared by nothing |
| `--node-check` | The model, the FAISS index, the embedder and the database | Every filled row: a dimension that does not hold becomes `unbacked` and is asked again with the search, as is every coordinate left open; a value that does not hold becomes a refusal for `unbacked` where its second reading does not agree | Moves no key; enters `node-check` in `producers` |

`--recheck` (`recheck.py`) reapplies the answer-in-quote rule to the
wording and quote already on disk: a coordinate whose quote does not
contain its claimed answer is stripped back to `unanswered`; on a
corpus written before the rule existed, 27.6% of years cited a passage
with no year at all (`recheck.py`). A stripped
coordinate can only be repaired by a real harvest, so `recheck.run`
deletes every stamp by default; `--keep-stamps` keeps one that no longer
matches the file. Where the profile closes lists per document, each file
is read against its own document's lists, so the pass then opens the corpus
database read-only; a document whose lists cannot be closed is left alone,
stamp included, and counted under `fields.LISTS_UNREADABLE`. `--remap` (`remap.py`) re-resolves a coordinate's
recorded wording against today's vocabulary instead, with no model: a newly listed wording is rewritten and its
stale flags dropped, one in neither list or with none recorded is left
as it stands, and a refusal a grown list might now place keeps its axis
stale, since only a real harvest turns a refusal into a tuple.
`stamp_forward` writes forward only the answer spaces a file fully
settled. A category value is written as the class name in `value` and the
class in `value_uri`, which the graph reads: the remap takes the wording from
`value_raw`, or from the answered name where none was kept, compares
`value_uri` and moves that one. A row whose wording is in no list is counted
`not listed`, so its document stays stale in that key after the remap, and is
what `--force-stale` is left for. A list the profile closes per document is
that document's own, so the remap reads it as the recheck does: against the
document's lists, the corpus database open read-only, and a document whose
lists cannot be closed is left alone, stamp included, under
`fields.LISTS_UNREADABLE`. Against the spec's lists alone the wording of a
region group the document names would find no entry, since the entry exists
only in that document's list.

`--top-up` (`topup.py`) is the one pass that is not free: it costs a
model call, but only for the coordinate a stamp says moved, asked as the
harvest asks it, one request per value (`surveyed.SurveyedHarvest.sweep`,
see The run harvests from the survey). `actionable` blocks the whole document the
moment a changed key names anything other than one sweepable
coordinate: a key naming no coordinate the spec still asks blocks
outright, and so does one naming a frame axis, or, unless allowed, a dynamic axis
with no per-document list, since sweeping it empty would demote a class
to a wording (`topup.py`). A parameter the spec has gained is not
a coordinate and does not block: the keys that only the addition moved
are taken out of the list before `actionable` sees it, so this pass
neither blocks on them nor writes them
(`topup_parameter.explained_keys`, `topup.py`). A document in
which every moved key is of that kind is counted `left to
--top-up-parameters` and left as it is; one with a moved coordinate
besides is swept for that coordinate, and the keys of the addition stay
stale in its stamp for the pass that appends the parameter.
`--top-up-key` names one axis
coordinate, `axis/<uri>/<name>`, or `slot/unit`, the unit of every
numeric parameter, swept parameter by parameter since a stored row
already knows its own (`targets_of`, `topup.py`); nothing
sweeps every asked coordinate of every row at once any more. `reopen` strips one coordinate's keys before
the sweep runs; `restore` puts the old block back unless the fresh
sweep genuinely improves on it. A coordinate the spec derives from the unit is
asked as in the harvest and derived only where no answer was read
(`fields.derives`, owner decision 2026-11-07). A top-up whose own requests ended on a
429 or a 5xx, timed out, were refused to the end or failed in our own code
leaves the file's stamp as it was, so the next top-up asks
again; the stat lines count it as `stamps left, a request ended on 429 or
5xx` (`topup.py`). A row whose passage no longer carries
its stored quote is left untouched, and top-up traces land under their
own `trace-topup/` directory, `open_trace` first closing any file an
earlier directory left open. Its documents go side by side, as many as the
server has room for, as the harvest reads them (the setting `parallel` of
the step `stored`, `passflow._beside`; owner decision 2026-12-08, "Ja, wie
die Ernte"). A re-swept `year` that neither the value's place nor the
search reads is asked last with the plan's base and target years, as in the main
harvest: the sweep asks the document's plan (`SurveyedHarvest.plan_of`), which asks
the plan's settings and years once, so a re-swept year that names only "Basisjahr"
or "Zieljahr" still reads. `named_years_of` (`topup.py`) still rebuilds the
document's base-year and target-year pairs from the frame's own readings already
sitting in the harvest file and sets them on the batch, which the sweep of this flow
does not read.

`--top-up-parameters` (`surveyed.append_parameters`, with the rules of
`topup_parameter.py`) is the pass for a parameter added to the spec after
documents were harvested. Such a parameter leaves every stored stamp without its
`parameter/<uri>` key, and the resume can answer that only by harvesting the
whole document again, every parameter and every coordinate of it. The pass asks
for the new parameter alone: per stored document it orders the whole plan for
the new parameters only (scope `parameters`), reads every piece for them and
asks the coordinates of what it found, searching where the place does not say
them, as the harvest does. It asks nothing
again for a stored parameter, for a coordinate of a stored row or for a refusal of
the first pass. Like `--top-up` it needs the model, the index, the embedder and
the database. It runs in the harvest's own loop and not beside it: `main` hands
`surveyed.ParameterPass` to `harvest_documents` in place of the harvest's
`harvest_document`, so the pools, the stop, the dead-server cut and the exit code
are the harvest's. It is refused together with `--top-up` (the parser ends with
exit 2 and nothing runs); `--top-up-key` belongs to `--top-up` and this pass does
not read it. `--document` restricts it as it restricts the harvest, `--force` and
`--force-stale` change nothing for it, and a document with no harvest file in
`--out` is left to the harvest, the log saying how many
(`topup_parameter.with_harvest`). Its traces go to `trace-topup/` and never into
the harvest's `trace/`, which the run does not open (`TOPUP_TRACE_DIR`).

Whether a document may be taken is decided by its stamp alone
(`topup_parameter.addition`, `classify`). A parameter is new when its
`parameter/<uri>` key is absent from the stored stamp, and reworded when
the key is there and differs; the stored `axis/<uri>/..` and `value/<uri>`
keys are not asked for that, because `--remap` writes them for every
parameter of the spec, read or not. What the run would stamp for the spec
as it was before the addition is then held against the stored stamp, and
every key that still differs is something other than the addition. The
document stays stale as a whole, which is not a failure and nothing is
asked about it, when it has no stamp, an unreadable one or one without
per-parameter keys; when a parameter was reworded, renamed or removed;
when a key moved that names no sweepable coordinate (`topup.actionable`:
the question for the parameter, a value list, a frame axis, a dynamic list
with no per-document list) or the PDF moved (`document`); or when the
new parameter would change which parameter a stored row derives to
(`derivation_moved`: a new numeric parameter that shares a unit with a
stored one leaves a unit two parameters accept, a second text parameter
leaves a wording two parameters could hold, `fields.derive_parameter`).
A moved coordinate of a stored parameter does not block: it is left to
`--top-up` and this pass never writes it. A document with a new parameter
whose lists cannot be closed is a failure and not left stale.

What the pass writes is kept apart from what was there. The file becomes
every stored line as the same bytes in the same order (a line that is no
JSON stays as it is and is counted), then the new tuples, the new refusals,
one `parameter_state` line for each new parameter, and the summary last,
built again over every tuple and refusal the file now holds
(`topup_parameter.appended_lines`); the old summary is the one line
replaced. The refusals of the first pass are not revisited: a value
refused then for want of the parameter stays a refusal, the summary counts
it and the log says so once. The rows go through the harvest's own fold,
`runner.fold_answers`, so the checks are the harvest's own and the pass
has none and no reason of its own. A new row equal in everything but its
provenance and its `<axis>_producer` pointers to a new row before it
(`drop_repeats`) or to a stored tuple (`drop_stored_repeats`) is not
written again, and no stored tuple is ever removed.

The harvest is narrowed to the new parameter: `runner.narrow_spec(spec, uris)` is
the spec with the new parameters only, so the order, the finds and
the coordinates ask nothing of a stored parameter, and no row of a stored parameter
can arise and no filter on rows is needed. `fields.is_wording` is asked of that narrowed spec too,
which is where it differs from a harvest: a digit string is a number only
in a spec with a numeric parameter, so for a new text parameter in a spec
that has numeric ones, the narrowed spec has none and a digit string the
model answers for it is a wording there, held to the rule that a wording
stands in its own quote. 

What the stamp gets is what the pass answered for and nothing else
(`stamp_forward`): `parameter/<uri>`, `value/<uri>` (where the parameter has
a list) and `axis/<uri>/*` of each new parameter, `slot/parameter` and
`slot/unit` where the addition alone moved them, and the sentences the
document was searched with as `question_text/` keys. Every other key stays as it was, so a key the pass
did not answer stays stale for the pass that can, and the whole-file `spec`
sha moves only when nothing else is stale. The pass also enters itself into
`producers` as `{pass: "top-up-parameter", parameters: [uris], frame}`
beside the version, time, model, provider and prompts that `runner.producer`
records; `frame` says where the frame of the rows came from, `the survey of the new
parameters` (entries of older harvests say `none` or `stored rows, then asked
over the new passages`). Every coordinate of an appended row carries
`<axis>_producer`, the position of that entry. The entry and the pointers
are written before the keys, as the coordinate pass does.

A document is written only when the new parameters were read completely.
A request of any kind that ended on a 429 or a 5xx, timed out, was refused to the
end or failed in our own code, more than half the
sources never reaching the server, not one batch answering
(`runner.not_happened`, which `finish_document` asks too), or an order
that raised leave the file and the stamp as they were
and count the document as failed; the run then ends with exit 1. So does a
document whose lists cannot be closed, one whose file holds the state line
of only some of its new parameters, and one whose stamp could not be
written after its file was. A document left with batches never harvested,
by a stop or a dead server, is written nowhere and adds no failure of its
own. As in the harvest, the stop (143) or the dead server (1) decides the
exit code, a replay that asked something its cassette does not hold ends
with 1. The
`parameter_state` line is the marker of the one window the pass has,
between the file and the stamp: a file that already holds the state line of
every new parameter and a stamp that lacks the key is completed with no
request, and a file from before state lines existed holds none, which says
the parameter was never read there and the pass runs. After a pass the
stored stamp has the key, so a second run finds no new parameter in it,
sends no request about the document and changes no byte. The run ends with
one line per count, each saying what it counts, such as `documents
appended (documents)`, `tuples appended (tuples)`, `refusals appended
(refusals)`, `tuples identical to a stored tuple, not appended (tuples)`,
`stored refusals not revisited (refusals)`, `parameters read (parameters x
documents)`, `documents left stale as a whole (documents)` and `documents
not read completely (documents)`.

Who wrote what is recorded, and compared by nothing. The stamp's `producers`
list names every pass that wrote into the harvest, in order, the harvest
first (`runner.producer`); entries are only added, so a position stays valid.
A top-up enters itself in every document it touched that has a readable stamp,
whether or not it earned a stamp key and also when some of its requests ended
on a 429 or a 5xx, and writes `<axis>_producer` on each coordinate whose new
reading stands: the position of its entry. That includes a derived coordinate
and one the spec gained since the harvest; where the old reading is restored,
the old block comes back with its old pointer. The pass that appends a parameter
enters itself only in a document it read completely, and writes the pointer on
every coordinate of the rows it appended; its entry names `parameters` and
`frame` besides. A `--review` enters itself for a
document where it flagged a row and a `--remap` for one where it carried a key
forward; neither writes a pointer, because neither reads a coordinate again.
A coordinate with no `<axis>_producer` was read by the harvest. A position
the stamp has no entry for, which happens once `--recheck` has deleted the
stamps, reads as unknown and never as the harvest (`fields.reader_of`). The
PROV-O file of a graph gives a coordinate with a pointer an activity of its own
(see [the knowledge graph](graph.md)).

`--review` (`review.py`) differs from the other five: it writes only
`review/prompt` and `review/model`, recorded and never compared, so it
never makes a document look stale. It rereads a harvest's values of levels
C and D once more, over a window narrowed to the value's own two legal
passages, a self-consistency check rather than an independent opinion.
Only a disagreement counts as a trust reason; an agreement marks nothing,
since it reads the same place again and one place counts once (owner decision
2026-11-05). The second reading goes to
`review.csv`, never onto the tuple itself. A value is read against its
document's own lists, and a document whose lists cannot be closed is left
alone, as in `--recheck`.

Three further scripts, `curation_list.py`, `harvest_compare.py` and
`trace_report.py`, read a harvest and print or write a report, described
under Modules; none writes back into one.

### The check of a value once read (step `check_value`)

The harvest checks each value as soon as its dimensions are decided, in the
value frame right after the coordinate frame (box `check_value`,
`engine.Engine.box_check_value`, `check_row`), with the same request as the
pass below: the row as JSON and the text around each quote. A dimension that
does not hold is asked again at once through the steps of the coordinate
frame, the request showing `earlier_answer_not_held`, and checked once more;
where it does not hold again it is `unbacked`. A value that does not hold is
read a second time over its passage and section (`review.review_row`) and
refused for `unbacked` where that reading does not agree. A check with no
reply leaves the row as it is. A value is also held to the conditions of the
ontology (owner decision 2026-11-17, `engine.Engine.conditions`, called in
`check_row`). The rule `value_bounds` gives a field the most its value may be in
the field's own unit, such as a share, which is a part of a whole and so at most
100 %; a value above it breaks `over_bound`. The rule `part_of_whole` names, per
axis, the entry of a dimension that is the whole its other entries are parts of,
such as the total over all energy carriers: a part greater than its whole among
the values of the document read so far, every other entry of the field the same,
breaks `part_over_whole`. Compared in the field's own unit and on the closed lists
and numbers of the field alone, not on its free words; each value is noted for
the values read after it. A value that breaks a condition is read a second time
through the same review request and flagged `condition:<name>`, and nothing is
removed for it. Both rules are empty in the default profile and filled in kwp
(a share at most 100, the total of carriers, sectors and technologies as the
wholes). A field the document has no row of is not
read again here; the next run asks it. The run gives its reader what the
check asks with (`runner.make_value_checking`); the pass below stays for
harvests written before the step.

### The check of the filled nodes (`--node-check`)

Every filled row of a stored harvest is checked once,
with a small context first. The step "Check of a filled node" (preset
`node_check`, target `node_checked`, `passboxes.box_node_check`) shows the
model the row as JSON (its value and each read dimension, with wording and
quote) and, for each quote, its whole piece with the title, head or heading
(`piece_lines` lines), not a stretch of characters around it;
no search and no other passage (`runner.make_node_check_asker`,
`runner._node_check_payload`). The model says for the value and for each
dimension whether that text carries it, and why not. The rows of a document
are checked side by side, as a stream of requests (`inflight.each`), as many
at once as the run's request limit allows (`Run.box_requests_at_once`), and
so are the second readings of the values that did not hold; what an answer
changes is changed in the order of the rows, as one check after another
would have left it.

What holds stays as it is. Only what does not hold is asked again, with the
search, since only then can a search bring anything:

1. A dimension that does not hold becomes `unbacked`, an open state. The
   steps after the check (`open`, then `take_back`, `better` and `derive`
   for each dimension) ask it again as `--top-up-open` asks an open
   coordinate, reading the document to its end, together with every
   coordinate the harvest left `exhausted` or `unanswered`. Where nothing
   better is found it stays `unbacked` and out of the graph. The rows of a
   dimension are asked side by side, every passage's rows in one pool
   (`runner.AHEAD`), wherever the drawing's frame of values asks the values
   of a harvest side by side (`together`, `engine.Engine.sweeps_together`);
   each row's own coordinates stay one after the other (owner decision
   2026-12-08, "Nicht immer messen, einfach schneller machen": a
   rehearsal swept about 3,800 open coordinates of one plan one
   after the other and ran out of its 30 minutes). The dimensions of
   different parameters go side by side too, each parameter's one after
   the other (`passboxes.by_parameter_beside`, owner decision 2026-12-08,
   "Ja, wie die Ernte": a rehearsal asked its four documents'
   dimensions one after the other, 36,039 requests in 21 minutes, 28 a
   second against the 130 of its harvest). And the documents go side by
   side, as many as the server has room for, as the harvest reads them (the
   setting `parallel` of the step `stored`, `passflow._beside`): a
   rehearsal still checked its four documents one after the other
   and asked 27 a second.
2. A value that does not hold is read a second time over its passage and
   the section above it (`review.review_row`). Where that reading agrees it
   stays; where it does not, the row becomes a refusal for `unbacked`, with
   the old row as its claim.
3. A node no reply came back for is left as it was, and the stamp is not
   carried on for its document.
4. A dimension asked again is shown why its earlier answer did not hold:
   the request carries `earlier_answer_not_held` (the answer, its quote and
   the reason of the check; show `not_held`, kept in `passboxes.NOT_HELD`
   and not on the row). Every other request is word for word as before.
5. A field the document has no row of is read over the whole plan and its
   rows appended (`missing_fields`, then `read_parameters`, then `replace`
   with `how: append`, producer `node-check-fields`), where its last state
   is open or it was never asked. A field whose last state is `unstated`
   stays empty.

The log line of the pass keeps the gaps apart: those the run did not manage
(coordinates still open) and those the document does not state
(`unstated`, never asked again). The graph is written and held against its
shapes afterwards, as after any pass (`--serialize`).

### Open coordinates and unread passages (`--top-up-open`)

A harvest ends a coordinate `exhausted` where its budget ran out before the
document did, and a reading that came to no reply leaves a hole.
`--top-up-open` revisits a harvest for both, without harvesting it again and
without moving a stamp key, since no question changed.

First every coordinate a stored row left `exhausted`, `unanswered` or
`unbacked` (`topup.OPEN`, chosen by `topup.open_coordinates`) is asked again
as the harvest asks it, `topup._sweep_one` (`SurveyedHarvest.sweep`), the search
running until every piece of the plan was shown (the harvest's budget of
pieces per search, `runner.search_budget`, does not apply: `runner.read_to_end`). An answer replaces the open block,
`unstated` after the whole document included; a coordinate still open keeps its
old block, so a cut-short run leaves the file as it was. Documents are swept side
by side, as many as the server has room for and at most `EXTRACT_BATCH_DOCS`
(`passflow._beside`, the setting `parallel` of the flow's first step, with
`runner.document_room`), and so are the rows of one dimension within a document
(`SurveyedHarvest.sweep`) and the dimensions of different parameters
(`passboxes.by_parameter_beside`), since each row's sweep to the end of the plan
is many requests one after the other. Its trace goes to `trace-open`.
Every file it replaces is archived first, under the pass name `top-up-open`.

Then the passages the harvest never asked for values are read
(`surveyed.append_unread`, `surveyed.UnreadPass`, scope `rest`): the passages
no stored order covers, such as those outside the found places of a harvest read
in part, plus the passages the file holds as holes; a reading's hole is read
again for its own parameter alone. For a harvest of the field-by-field flow,
which has no kept order, what its rows requests were shown counts as read: the harvest's trace
says which (`trace/<name>.trace.jsonl.gz`, or `.trace.jsonl` from an earlier run,
every `rows` event's sources, `topup_rest.owners_in`, `topup_rest.read_owners`).
The rows found are read to the end and appended behind the stored
lines, a row equal to a stored tuple left out
(`topup_parameter.drop_stored_repeats`). A document with neither a kept order nor a
trace is skipped and counted. Each pass enters the stamp's list of producers
(`top-up-open`, `rest`); a document whose list holds `rest` was read to its end
and is not read again (`topup_rest.read_to_end`). This pass's trace goes to
`trace-rest`, because a trace is truncated by the next pass that writes it.

### Starting at what was found (`--start-at`)

A harvest says which passages carried something, and a run that starts from
nothing does not use it: of the 24,308 passages of corpus_m7_100 (100
documents), 7,229 gave a tuple. `--start-at HARVEST` (repeatable, the places
add up) is a harvest that begins there (`found.py`). A found place is a passage
a stored row stands in, a stored row was refused in, or a coordinate of a
stored row was read in; on corpus_m7_100 that is 8,634 passages. Only the place
is taken and never an answer, so it outlives a change of a prompt, the
ontology or the graph: the model reads the passage again and every check runs
as ever. `surveyed.take_found` reads the pieces of these passages (scope `found`) instead
of the whole plan, then asks the coordinates of what it found as any run does;
there is no rest of the document and no stage of its own in a search, so
`unstated` keeps its meaning.

A number in a passage no harvest found anything in stays unread. The stamp
says so with the producer `harvest-found`: a run without `--start-at` harvests
such a document again (`read_in_part`), and `--top-up-open` reads the passages
no harvest found anything in and enters `rest`, after which the document counts as
whole. A document is read in full as in any run when no stamped harvest holds it,
when nothing was found in it, or when it no longer holds every place. HARVEST
has to be another directory than OUT, and the flag does not combine with a
top-up.

A found place stands only for the questions asked when it was found. A
parameter no stamped harvest of the document was asked, because its stamp
has no `parameter/<uri>` key for it (`Found.gained`, the same test as
`--top-up-parameters`), is read over the whole plan as in any run, beside the found places
(`surveyed.take_found`, its `also`; owner decision 2026-11-03). A stamp without per-parameter keys says nothing and gains no
parameter.

### Archive and stats

**Nothing is replaced unkept.** Before a run replaces a harvest `.jsonl`, a
stamp or a trace file, `archive.keep` copies the file as it was to
`<its directory>/archive/<pass>-<run start>/<name>`, once per run: a pass that
rewrites a stamp three times keeps the stamp it found. The pass is `harvest`,
`harvest-found`, `top-up`, `top-up-open` or `top-up-parameters` (named by `runner.main` through
`archive.begin` once it knows which documents it will touch); `--remap`,
`--recheck` and `--review`, which run before that point, and the identity pass
keep under `write`. The hooks stand in `pipeline.write_report`, the stamp write
in `runner`, `topup`, `remap` (`enter_producer`, `stamp_forward`, the rewrite),
`review`, `recheck`, `identity`, `topup_parameter` and `trace`. The archive sits
beside the harvest and not in it, so a reader that lists `*.jsonl` or
`*.stamp.json` in the harvest directory never sees it. A pass that went wrong is
undone by copying its folder back. Nothing deletes an archive.

**Where a harvest is hard.** After every harvest or top-up run,
`runner.write_stats` writes `<harvest dir>/stats/<pass>-<run start>.json`
(`stats.py`) from the harvest files and the trace directories of the run, and
logs one line with the open coordinates per axis. A failure to count is logged
and never fails the run. Each count says what it counts:

| Key | Counts |
|---|---|
| `documents` | harvest files counted, documents |
| `tuples` | tuple lines in them, tuples |
| `coordinates_by_parameter_axis_state` | coordinates, per parameter, axis and state |
| `documents_by_open_share` | documents, with their open coordinates (`exhausted`, `unanswered`, `unbacked`) and asked coordinates, the hardest first; `derived` and `out_of_slice` are not asked |
| `read_with_wording_off_the_list` | coordinates read as an entry although the wording is none of its spellings (`<axis>_raw_foreign`), per axis, entry and wording |
| `read_as_total` | coordinates read as `out:total`, per axis and wording, including numbers a plan does not split by that axis at all |
| `requests_and_fills_by_axis_stage` | requests of the trace's `field` events and the coordinates they filled, per axis and search stage; empty for a trace written after 2026-11-08 |
| `dropped_answers_by_axis_reason` | answers dropped, per axis and reason, from the `drop` events of older traces |
| `answers_outside_the_list` | `not_an_option` drops, per entry given and wording |
| `places_maps` | maps of places, one per document: `documents` mapped, `complete` of them, `passages` read, `windows` (requests) asked, `places` taken, `dropped` and `unread` requests, and `places_by_axis`, places per axis; only in traces written before 2026-11-08 |
| `windows_withdrawn_unsent` | search windows asked ahead and withdrawn before they were sent; only in older traces |
| `coordinates_taken_from_their_table` | coordinates a row took from the reading of its table, without being asked; only in older harvests |
| `computed_questions_by_kind_outcome` | open questions of the compute step, per kind and how they ended |
| `passages_planned_by_origin` | passages planned, per origin: a search or a found place; only in traces written before 2026-11-08 |
| `requests_by_stage` | per stage (`<stage>_ask`): `requests` that got a reply, their `prompt_tokens` and `completion_tokens`, and `answered_once`, requests answered with the answer of the same request sent before in the document, which were not sent |
| `requests_at_once` | requests with the server at once: the `mean` over the time from the first one sent to the last answer and the `most` at one moment; `seconds_with_the_server` (sending to answer) and `seconds_waiting_for_a_place` (asking to sending), all and `by_stage` (`stats.at_once`). Every event that reports a request counts, whatever its kind: `<stage>_ask` under its stage, an error that left a request without an answer under the stage it names, any other (`frame`, `rows`, `field`) under its own kind; an answer given again (`once`) and an event without times (a trace from before 2026-11-07) count in none |
| `order` | documents ordered, their `passages` and `readings_planned`, the passages times the fields (passages x fields) |
| `reading` | `readings` (one field in one passage), `unread_by_reason` (`cut_off`, `no_answer`), `values` read (values), `coordinates_unanswered` (coordinates) and `refused_first_by_reason`, what a first answer was refused for, per reason (finds, answers) |
| `pieces` | `documents` read piece by piece, the `chunks` (pieces) they were cut into and `question_queries`, the searches made with a question for want of a sentence in the form of the plan (searches) |
| `asked_once` | the fields a document has once: `fields` asked (fields x documents), `values` read (values) and `unread`, fields a request came to nothing for (fields) |
| `works` | `documents` with works, `works` (entries of the lists, each document's own publication included) and `asked_their_details`, new works asked for their title, organisation, year and short name (works) |
| `numbers_untaken` | per kind (table, figure) the `passages` with numbers, their `numbers` (cells and figure lines that print a number other than a year) and the `untaken` ones no value's address names; `by_document` the same per document with its passages `[kind, id, untaken, numbers]`, most untaken first |
| `numbers_assigned` | `documents` where the step `assign` asked, the numbers `asked`, those that `named` a field and those that named `none` (numbers) |
| `figures_transcribed_again` | `documents` with figures transcribed more than once, the `figures`, the `requests` beyond each first transcription, the `lines` of numbers matched across the transcriptions and the `numbers_changed` that differ from the first transcription's |

The same file can be made for any harvest by hand with `python -m
docpipe.extraction.stats HARVEST_DIR [--trace DIR ...]`, trace directories
relative to the harvest (default `trace`), under the pass name `stats`. It
checks nothing and decides nothing; the wordings it lists are candidates for a
spelling or a class the vocabulary lacks.

### A column of one's own

A profile asks what its spec asks, and a spec comes from an ontology. A
question of one's own, put to a few documents to see what the plans say, has
no place there. `docpipe column NAME DESCRIPTION [--dir FOLDER]` writes the
spec of one such question into a folder of its own, and the rest is commands
that exist, each given the folder's names:

```bash
docpipe column "Renovation rate" "How many percent of the buildings are renovated each year"
docpipe compile examples scratch/renovation_rate/draft.json --profile P
docpipe compile apply scratch/renovation_rate/draft.json --out scratch/renovation_rate/spec.json --profile P
docpipe extract DB INDEX scratch/renovation_rate/harvest --spec scratch/renovation_rate/spec.json --document ID --profile P
docpipe export scratch/renovation_rate/harvest --out scratch/renovation_rate/values.csv --profile P
```

`column` writes `draft.json` with one text parameter: the label as typed, an
identifier made from it (lower-case letters and digits and `_`; umlauts lose
their dots and a sharp s is dropped, so "Größe" gives `gro_e`), the description
as given (at least as many words as the spec loader asks of any description)
and no axes and no example. The folder is `scratch/<identifier>` unless
`--dir` names one. It lists what the draft still lacks, prints the next
commands, and writes a `.gitignore` of `*` beside the draft, since the folder
will hold passages of the corpus; an existing `.gitignore` is left alone. A
draft that exists already or a name with no letter or digit ends the command
with exit 1 and nothing written. `compile examples` proposes the one example a
spec needs from the corpus and needs the profile (its prompt), a processed
corpus and a model; it sends at most the rule `ask_attempts` requests for one
passage (the first, and those that say what was wrong with the reply before); the proposals go to a review file beside the draft, and
`compile apply` writes the spec only from one a person set `"accept": true` on.
The folder then holds `draft.json`, the review file, `spec.json`, `harvest/` and
`values.csv`.

`extract --spec FILE` reads FILE instead of the profile's spec, for the harvest
and for `--review`, `--top-up`, `--top-up-parameters`, `--recheck` and `--remap`. It asks what that file's `plan_fields` and
`works` say, no longer what the profile's Python said; a file without them has none. The harvest has its
own folder, stamps and query cache: OUT has to lie strictly below the
folder FILE lies in, or the run ends with exit 2 before anything is written, so
it cannot land beside a profile's harvest, nor overwrite one under `--force`.
That is a convention and not a guarantee: a spec file kept high up, in the
working directory itself say, allows any OUT below it. The harvest checks the
column as it checks every value, that the quote stands in a shown passage and
the answer in the quote, and nothing more; a text column's answer has to stand
in the quote as the document writes it.

The folder is not meant for the graph, and that is an agreement of the workflow
and not a lock. Nothing hands it to the serializer; given to `--serialize` it
would not be read, since the graph is written from the profile's own spec (kwp's
writer fails on a parameter it does not know), and `--serialize` with `--spec`
says so in a warning and goes on. Other limits of a column:

- A spec without `coordinates` stops the run (see The run harvests from the survey),
  and the draft `docpipe column` writes names none, nor does `compile apply` add
  any: until the spec names them, a column of one's own cannot be harvested.
  The prompts are the profile's, German for kwp.
- Under scenarios the `document_axes` hook reads the corpus database's section,
  table and image texts of every document, so the run needs the database layout
  that profile expects.
- `docpipe export` has no `--spec`. The values table is right, with the
  identifier in `parameter` and an empty `label`; `export --what states` under
  kwp lists every kwp parameter as `never_asked` for each document and the
  column with an empty label, and `--parameter` names the column by its
  identifier, not its label.
- A model answer whose quote is in no passage is refused before its parameter is
  known, so the document's state for the column reads `unstated`, not
  `unbacked`, with no refusal counted.
- `--spec` is offered by `extract` alone, not by `estimate`, `preflight`,
  `doctor`, `serve` or the chat. A `--spec` file that does not exist ends in a
  traceback.

### What names a row, and who words the stage's own sentences

A row points at its passage with the database's own ids (`provenance`:
`owner_kind`, `owner_id`), and those are counters: build the chunks of a
document again and every section, table and figure gets new ones. What does
not move is what the row says. `identity.tuple_id` names a row from the
document, the quote and the value as it was written. It survives a re-chunk,
and a re-harvest that reads the same thing gives the same name, so a
decision, an export and a provenance record can hold on to it. After a
rebuilt database, `docpipe reanchor DB HARVEST_DIR` (`--dry-run` to look
first) finds each row's passage again: the one passage of its kind in the
document that carries the quote. Neither adds a key to a row or judges one,
and a row whose passage is not found again is left as it is and counted.

The sentences the stage writes itself outside its prompts (why an answer was
not taken, what was wrong with a reply that could not be read, how the closed
list names a meaning) go back to the model in the next request, so they are
in the language of the prompts and belong to the profile: its
`prompts/extraction/phrases.json`, where a profile that extends another one writes only
the ones it words differently (`wording.py`, `docpipe/phrases.py`). One of them, `frame_options`,
is not a sentence but the key under which a request lists
the entries of a closed coordinate (`contract.py`). Two more are keys and no prose either:
`option_means` and `option_spellings` are the keys under which an entry of a
closed list goes to the model, `means` and `spellings` in every shipped profile
(the built-in one, kwp and scenarios; kwp and scenarios used to say them in
German). An entry with a definition goes out as `{"<label>": {"means":
<definition>, "spellings": [...]}}`, one without as `{"spellings": [...]}`, the
entry for "not stated" carries `means` alone, and a list none of whose entries
has a definition is a plain label to spellings. The review and the chat's
coordinate question take the list from the same place (`Slot.answerable`), so both
carry the two keys; the harvest's list request shows its entries numbered, each with
what it means and no spellings (see Entries of a list). Nothing else in a request of kwp or scenarios changed, the
stamp does not carry the keys, and so a changed word is neither a `--remap` nor
a re-harvest. Whether the model reads the options the same under the English keys shows in
the next run's summary line.

### The prompts: the core's contract text and a profile's parts

Two prompts of the stage, `review` and `example` (the last is read by `docpipe
compile examples`), are written in two halves. `docpipe/extraction/contract.py`
is the core's half. Its templates lie in
`docpipe/extraction/contract/<language>/<name>.md`, one for each of the two
prompts in German and in English (the templates of `rows`, `field` and `frame`
went with the field-by-field flow on 2026-11-08), and each says what that request
has to say of every corpus: the shape of the reply, that the quote stands in a
shown passage, that the answer stands in the quote. `languages()` and
`template_names()` list what is there, `read()` reads one template and checks it
as a template, and `language_of()` gives the language a profile's parts files are
in, from `extraction.CONTRACT_LANGUAGE` of the profile that holds them
(`Profile.own`, so it is not inherited). `facts()` gives the values a template
names and does not type: the least length of a quote (the rule `quote_min_chars`),
the word for "not stated" (`fields.UNSTATED`) and, from the profile's
`prompts/extraction/phrases.json`, the two keys of an option, the gloss and the spelling of
the closed list's entry for "not stated" and the key under which a closed
coordinate's list goes. Only the facts a prompt names are read, so a profile whose
phrases are incomplete is told so by the prompt that needs them and by no other.
A phrase that is worded differently changes the sha256 of the prompt that names
it, which the stamp records and never compares.

A profile's half is its parts file: the role of the model for this corpus, its
examples, the sentences about its own tables, and, for a sentence of the
template that fits it less well, a part of its own in place of that block. A
profile leaves out the blocks of a template it never had with `without` in the
front matter, and only blocks the template lists as omittable. What a parts file
holds and what the loader refuses is on [profiles](../profiles.md) (The
extraction prompts) and the mechanism is on [the core's modules](core.md)
(Composing a prompt). The loader composes a prompt when it is loaded, so each
request builder sends the composed text, and a prompt that cannot be composed
stops the run before the first request.

Every other prompt of the run is the profile's own file in full, with no
template: `transcribe`, `find`, `docfield`, `coord`, `list`, `search`, `follow`,
`check`, `phrase`, `names` and `work` (where the profile asks names and works) and
the compute prompts
(`runner.SURVEY_PROMPT_IDS`, see The run harvests from the survey and What a
request shows for their marked parts). What each shipped profile
words itself and what it leaves out is in its parts files and is listed by
`scripts/render_prompts.py` (see [Running the pipeline](../running.md)). The
built-in profile, in English, takes the template's sentences for every block of
the two prompts. The two German profiles keep their own noun in what is about
their corpus (the role, the examples), and the contract sentences of the German
templates call a document "Dokument". See [kwp](../profiles/kwp.md) and
[scenarios](../profiles/scenarios.md).

### The check before a run

`docpipe preflight [PROFILE ...]` (`preflight.audit`) holds a profile to what a
corpus run rests on before a GPU is spent. It prints one line per check, takes
the profile in effect when none is named, and ends 1 when a check fails, which
a line marked as a warning does not. A profile may be named by its directory,
as for `--profile`. A name that is no profile is one failed line
(`profile found`); a profile the audit cannot get through is one failed line
(`the audit ran to its end`), the tables of the other profiles are still
printed, and the command still ends 1. It reads what the run reads: the spec
the profile names (`extraction.SPEC_PATH`, and no other: a profile that names
none fails on `spec present`, as the built-in profile does, also when an
`extraction_spec.json` lies beside it, and the line says so), the anchors
prompt (one that cannot be loaded fails its own line and every line about
what it has to hold; a parts file that cannot be composed with its template
fails with the error that names the part, the profile and both files; the prompts
of the harvest are checked by the run at its start, see The run harvests
from the survey), the drawing of the graph (`map` of the
profile's `graph.json`, held to the spec, the shapes and the bricks as the run
holds it by `graph.check`; a field the spec does not ask or a brick no code
has fails `graph drawing`) and, for a profile that has a `vocabulary` module, its
ontology pin; a module that has `check` but not `load` or `foreign_labels`
fails `vocabulary module is whole`.
The line `every request names what it carries` builds every request of a dry run of
the profile's flow on a plan made of the spec's examples, in both ways of
answering (`docpipe/editor/flowtry.py`), and fails for a request whose instruction
does not name a field it carries (`thread.unnamed`); it names the kind and the
field.
The keys of a request and of a reply belong to the stage and are checked by
name. A passage a prompt has to hold belongs to the profile, in the language
of its prompts, and is declared in `extraction.PROMPT_CHECKS` as entries
`(what is checked, prompt id, passage, has to be there)`; a profile that
extends another one inherits the checks until it declares its own. An entry of
any other shape is named as a failure and not run (`preflight.prompt_checks`).
`scripts/preflight_profiles.py` runs the same checks for the two profiles kept
in this repository, `kwp` and `scenarios`: one line per check for each.
`scripts/render_prompts.py` is the other look at a profile's prompts before a
run: it renders them before and after a change and sets the text, the window
and the passages per request of the two sides next to each other (see
[Running the pipeline](../running.md)). The cut of a text into sentences and the
diff by sentence it writes are `docpipe/editor/sentences.py`, which the script
and `docpipe edit` share.

Two lines read more than the keys. `every shape property is asked or left out
on purpose` holds the shapes of the profile's graph against its spec, the way
`docpipe compile diff` does: the properties no parameter asks, and no arrow
of the graph file's drawing writes, are warned about unless the profile has recorded them in
the rule `not_extracted`, a table from `(shape, property)` to a sentence of
reason (scenarios declares 20; kwp none). Where the shapes are is the profile's
own too, `extraction.shapes_files`, a callable that returns the files of its
last refresh (both profiles name them: the shapes of the last refresh, kwp's the MHPKG
shapes). The line only warns. It is skipped, and says so, for a profile
without that hook or without a refresh, without a shapes
file or without `rdflib`; a hook that raises, a file that does not parse, an
entry that is no pair with a reason and a record that is no mapping at all
(which covers nothing and is named once) are warnings of their own. An entry
that is stale, for a property no shape has any more, is warned about nowhere.
`definitions agree with the pin` names, as a warning, the classes whose
definition in the spec is not the pin's (the same notes `vocabulary --check`
prints, see [the knowledge graph](graph.md)); a spec's own words are never a
difference, and the line is skipped for a pin that lists no terms.

How precision and recall are counted and how a recorded run is made again
without a model is on [measuring a harvest](evaluation.md); how the values
are handed on is on [handing the values on](serve.md).

## Data model

A harvest line is one of four kinds, named by its `kind` field.

| Kind | Carries | Written by |
|---|---|---|
| `tuple` | A resolved value, every filled coordinate (`_state`, `_raw`, `_quote`, `_source`, `_window` each; a window is `own`, `near`, `found`, `base_year`, `target_year` among others, and for a work `piece` or `entry`), an evidence tier, non-fatal flags, provenance, its `at` (the address of its place: passage, line, cell, last line of a stretch) and `head` (the words over its table column), and `drawn` where a figure's value was read from lines a model wrote or from a description | `verify.verify_tuple`, folded by `pipeline.fold_claims` |
| `refusal` | The raw claim plus a reason from a closed family | `verify.verify_tuple`, or `pipeline.route_claims` if unroutable |
| `parameter_state` | One line per spec parameter, whatever it came to: its state (`read`, `unbacked`, `exhausted` or `unstated`) and its tuple and refusal counts. The pass for a new parameter writes one for each parameter it appended and takes it as the proof that the parameter was read | `trust.parameter_states` |
| `summary` | The document's trust-level distribution and reason counts, the image origin and `unlisted_units` (numbers read with a printed unit that is no entry of their list, per printed unit), the last line | `trust.document_summary` |

A refusal whose claim carries `_harvest_failed` is a sentinel: a passage the
run never got an answer for. Its `_why` is one of `unreachable` (the request
never arrived), `unserved` (the server answered 429 or a 5xx, or the request timed out), `no_answer`
(the model answered nothing, the server refused the request with another
4xx, or the request failed in our own code) and `cut_off` (the reply did not fit and there was nothing left to
split); a trace `error` event with `kind: gave_up` carries the same value as
`why`. `scripts/harvest_report.py` counts the sentinels of a harvest by these
four causes (`SENTINEL_WHY`, `scripts/harvest_report.py`) and marks any
other value as unknown.

A coordinate's own `<name>_state` is one of seven values, each a
different kind of finding.

| State | What it says |
|---|---|
| `read` | Answered; the cited passage carries the answer |
| `derived` | Not asked: the spec decided it from the row itself |
| `unstated` | Answered: the value's own place does not state it and, after the search, no piece of the plan does. Final once the search for the coordinate showed every piece of the plan; a coordinate only the value's own place can say (`own_passage`, `own_value`) is `unstated` as soon as that place does not state it |
| `unanswered` | No reply answered it |
| `exhausted` | Still open when the run's budget ended: a search that had asked its `budget` of requests before every piece of the plan was shown, a coordinate whose request came to no reply, or a reading hole that left the parameter without a value |
| `unbacked` | Answered, but no shown passage carried it, it was another row's, or (a closed list) it named none of the list's entries, and still did not hold after its follow-up |
| `out_of_slice` | Never asked: a coordinate with an entry a value must have (`keep`) read the row as no value of its parameter, or no parameter of the spec could hold it |

The resume stamp, `<document>.stamp.json`, is a flat dict: `spec` (the
whole file's sha; see Method for how it is compared), `slot/parameter`
(the value question itself), `slot/unit` (the unit question and its
entries, only where a spec has a numeric parameter), `parameter/<uri>`
and, where it has one, `value/<uri>` per parameter, `axis/<uri>/<name>`
per axis; these are the keys `stale` compares, with `document`, the sha256 and
size of the PDF (absent for a database that records none), of which it compares
the sha256 alone. `value/<uri>` counts the classes and their spellings and not
their definitions. `model`, `anchors`, one entry per
prompt of the run, `question_text/<key>`, `review/*`, `docpipe` (the version)
and `producers` (every pass that wrote into the harvest, in order; a pass that
asks a model names its model, its prompts and the numbers of the flow it read
with, `numbers` and `flow_file`, see The flow file) are written
into the stamp too, so a reader can place a harvest, and are never
compared. A stamp of an older release also carries `extraction/harvest`; it
stays valid and stays as it is. A coordinate a top-up read again, and every
coordinate of a row the pass for a new parameter appended, carries `<name>_producer`, the position of
that pass in `producers`; the harvest writes none. An entry of the second
pass also carries `parameters` (their uris) and `frame`. A trace event is one JSON
line, `{"t": kind, "doc": document_id, ...}`, of one of the kinds
`schema.py`'s `trace_schema` lists: the harvest's `order`, `settled`, `works`, `docfield`, `read`, `asked`,
`seek_probe` and `completion`; `compute`
once per open question of the compute step, `code` once per sandbox round,
`coord` and `refusal` per folded tuple or refusal, `invalid` from the schema
self-check described under Method, `error`, one `<stage>_ask` per answered
request of each stage (`ASK_STAGES`), and `piece`, a text the requests of the
document repeat; since 2026-11-14 also `run`, `search`, `vector`, `rerank`, `pick`,
`finds`, `step`, `outcome`, `retry` and `fetch` (see The harvest file, the stamp
and the trace), and since 2026-11-17 `untaken`, `assigned`, `second_way`,
`transcribed_again`, `words` and `pages` (see the sections of their steps). The events of the field-by-field flow, `plan`, `anchor`,
`frame`, `rows`, `field`, `sweep`, `drop` and `places`, are written no more and
stay in the schema for traces of before 2026-11-08. An event that reports a model
request (every `<stage>_ask`, and an `error` of kind `exception`) carries the
request as sent (`input`) and what came back (`output`).
`review.csv` carries one line per
field a review asked about, named by `review.COLUMNS`; it holds passages whole.

A harvest directory (`out`) holds, per document,
`<name>.jsonl`, `<name>.stamp.json`, `trace/<name>.trace.jsonl.gz` and
`survey/<document id>.json`, the order of its pieces, and `transcripts/<document id>.json`, the caption and the numbers its figures were transcribed into; per run, `query_cache.db`; and,
only after a pass over a stored harvest, a trace directory of its own beside
`trace/`: `trace-topup/` after `--top-up` or `--top-up-parameters`, `trace-open/`
and `trace-rest/` after `--top-up-open`, each holding `<name>.trace.jsonl.gz`.
`--review` also writes `review.csv` at the top. Every run adds
`stats/<pass>-<run start>.json`, and every run that replaces a harvest, stamp or
trace file keeps the old one under `archive/<pass>-<run start>/` (see Archive and
stats). Neither directory holds a `*.jsonl` or `*.stamp.json` that a reader of
the harvest would list. A harvest from before 2026-11-08 also holds `anchors.json`
and `places/<document id>.json`.

## The flow file

How a document is read is a drawing, and the numbers that bound it stand beside
it, in one file of the profile, `flow.json` (`extraction.flow`; `docpipe edit`
has a Flow tab for it, see [the editor](editor.md)): `{"numbers": {...},
"flow": [...], "parts": {...}}`. The drawing is a tree of boxes (`extraction.blocks`, the library
of kinds: the document, the cutting into pieces, an ordering of pieces, a
question, a check, a state, the writing and so on) and frames: "each" (for each
thing the document settles, field, piece, value or coordinate, optionally side by
side and only where a condition holds), "round" (at most N times or until the
supply is used up, with a stop condition) and "if" (ways under conditions, the
last without one). The run does exactly this drawing (`extraction.engine`); there
is no second order in the code. A box has settings (`set`), may have values of
its own for the numbers it takes (`own`: in that box the own value wins over the
named number), a condition (`when`) and may be switched off (`off`) where its kind
allows it; a box that is off is not there for any check of the drawing.
Conditions are rows, each saying what it is about, which of its properties, a
comparison and a value, joined by all or any (`extraction.conditions`). A
condition about the answer reads the answer of its own item; where no box of that
item asked, nothing came back. An own check is a box that refuses an answer where
its condition holds; the answer is asked again with its sentence, and its
refusals are counted as `check:<name>`. A field of the spec may carry checks of
its own the same way (`checks`: `[{name, refuse, sentence}]`, owner request
2026-11-14): after the flow's, they refuse a value the questions that find values
(`find`, `docfield`) came back with, and no question about a dimension is
checked by them. They only refuse more; the two fixed evidence checks are
unchanged, and the shipped specs carry none. A field's checks enter its
fingerprint.

Every step takes named inputs and gives named outputs, the variables of the
flow (`extraction.variables`: the document, the chunks, a field, the search
hits, the answer, the values, ..., each with a JSON schema; owner decision
2026-11-12). What may stand where follows from them alone (`flow.availability`):
a step that takes a variable no step before it gives is refused with that
reason, and only writing the harvest is fixed, once at the end. A variable lasts
for the item it was made for, or for the whole document where its step says so.
Every step that asks the model is the one box "Ask the model"
(`{"box": "ask", "preset": NAME}`), and a step of it has five parts
(`general.parts_of`): the request (the kind it is in the log, whose rules and
numbers the step reads: `Preset.kind`, `rules.step_kind`), the prompt, the inputs
(each a variable and how it is shown, `shows.build`), the reply (the form of the
answer, `forms`) and `into` (what becomes of the answer, the target, `targets`).
The presets (`presets.PRESETS`, `Preset`) fill the five parts for the questions
of the two use cases: `transcribe`, `sentences`, `docfield`, `find`, `coord`,
`phrase`, `search`, `about`, `assign`, `list`, `plan_year_words`, `name`,
`compute`, `review` and `example`; what a step sets of its own wins over its preset.
`general.Ask` and `general.ask_step` send the request. Beside them the library
has general steps (`extraction.general`): ask the model with a prompt of the profile or a text of
the step's own (`ask` without a preset; an input named as `{{key}}` or `{{key.field}}` is
written into the prompt and not into the message, the answer has the form of
its JSON schema, drawn in the editor, and goes into a variable or into values
of a field, each held to its line like every value; the model may be allowed
to fetch what a line points to), search the document with a text (`retrieve`),
order chunks by a text (`rerank`), set a variable, keep the entries of a list a
condition holds for, join lists, a step in Python (`python`, `run(inputs)`
returning a dict, run in the run's own process) and a loop over any list
(`"each": "list"` with `list` and `as`). A condition row may be about any
variable (`"of": "var"`, its path as `is`). The default profile has a general
prompt for each kind of question (`prompts/extraction/`), which a profile
replaces with its own. The shipped flows draw the step `assign` in a frame of its own, `untaken_numbers`
(`"each": "list"` over the variable `untaken`, `"together": true`), between the
find frame and the values frame, so that a number it names a field for is a find
of that field before the values are read on (see The numbers no field took). A rule a question step reads is read at `ask` as well,
a rule of the search at `retrieve` and `rerank` (`ruleset/kit.py`,
`with_general`).

The steps only one use case needs are presets and targets of its profile
(`profiles/<name>/blocks.py: PRESETS`, `TARGETS`, each target with the code of
its step): the works of a chunk, a detail of a cited work, the work of a value
and the entry of a scenario's name for scenarios (`works`, `work_detail`,
`work_coordinate`, `names`), what a number is and the year among the plan's years
for heat plans (`quantity`, `last_year`). The page offers the general boxes and
those of the open profile (`blocks.offered`), and a flow cannot take a preset of
another profile. A question asked inside the answer of another (a list entry, a
name, the plan's year of a wording, whether a place speaks about the value: the
targets marked `nested`) is asked as the step after the asking question that has
its target, "Choose the list entry" for the list entry, else as the first of them
in the flow, else as its preset (`engine.Engine.nested_node`, `general.nested`).

A step or a frame may also carry `rules`: a value of its own for each rule it
reads (the rule's `steps` say which steps read it; the rules of the graph file
count too, `flow.known_rules`). While the step runs, its value lies over the
run's, the innermost frame's over the outer ones'. Read in order, a rule's
value is the step's, then a setting of the start (the environment or the
project file), then the profile's `rules.json`, then the default profile's.
Every value of the reading is such a rule: the core's are declared in
`docpipe/ruleset/*.py` (what a rule is: `ruleset/kit.py`) and gathered by
`docpipe/rules.py`, a profile's own in `profiles/<name>/rules.py` and its
values in its `rules.json`. `rules.get` reads a value where it is used, never
while a module loads. A rule that has no `steps` is the run's only and is read
as the run's whatever step asks. Values of the machine (a model's address, key,
slots per model, connections; `Rule.machine`, `Rule.secret`) are set only in
the project file `docpipe.toml`, which git ignores, never in a rules file and
never at a step. Several rules choose a second way of reading and stand off by
default (for example `conversation`, `answer_with`, `repair_replies`,
`outside_list`); the help of each in its module says what it does. The
catalogue search is the box `catalogue`, after the step `compute` at the end (`flow.ENDS`), with
settings of its own; switched off, nothing is looked up. The steps that choose
(below) follow it.

The steps that choose (`extraction/choices.py`, owner decisions 2026-11-25) ask
what only shows once a document is read. Each is a preset of "Ask the model"
whose request is `choose` (target `chosen`, input show `question_part`), a step
of the flow's top after `catalogue` and before `write` (`flow.ENDS`), and a flow
may have several. `runner.make_chooser` runs them in `verify()` after the
catalogue step, on the rows as the fold, the calculation and the catalogue left
them: a profile's `choices.py: QUESTIONS` maps a preset to
`questions(report, spec)`, a list of `Question` (what it shows, the form of its
answer, how its answer marks rows); a function that takes a third argument
`fields` is given the fields its step reads. A step has two settings
(owner request 2026-11-27): `fields`, the fields of the Spec it reads, by their
names separated by commas (the profile's default where empty), and
`questions_run`, whether its questions are asked side by side (the default) or one
after the other, each after the answer to the one before has come. The questions
of one step are asked as that setting says, each with the prompt its preset names (`Preset.prompt`, read by
`general.parts_of`; the kind `choose` has no prompt file of its own, and the
editor's Flow and Prompts tabs go by that prompt, `blocks.prompt_id_of`). An
answer naming a number the request did not show, or one twice, is asked again with
the reason `number_not_shown`, as often as `follow_ups` says. Nothing is removed
and no row changes its state: an answer writes only a mark on rows (`value_long`,
`value_short`, `value_chosen`, `value_place`, `value_same`; a question nobody
answered leaves its rows as read). The trace writes `choose_ask` per request,
with the `step`.

The default profile's file is the whole flow, `numbers`, `flow` and `parts`,
drawn with the general boxes only. Steps that several frames go through stand
once, as a part (`parts`: a name and its steps), and each frame that goes through
them names it in place of its steps (`"part"`, with a `"prefix"` for the ids of
its copy; owner request 2026-11-19, point C2 of the review of that day,
`extraction.flowparts`): the steps for one value are the part `value`, used by
the frame of the fields a document has once (`document_values`, prefix
`document_`) and by the frame of the values of its pieces (`values`), so a change
to them is made once. A profile that extends it may have a `flow.json` of its own
that holds the `numbers` it sets differently, laid over the inherited file number
by number (`flow.load`), and the `changes` it makes in the drawing it inherits: a
step set to other settings (`set` with `to`), inserted (`insert`, with `after`
a step or `into` a frame and its `way`), moved (`move`) or removed (`remove`),
named by its id, in the drawing or, with `"part"`, in a part, where it changes
every frame that uses it; `define` gives a part of its own. A `flow` in place of
changes is a whole drawing of its own. kwp makes three changes (a third way of
`coordinate_way` for what a number is, and the year among the plan's years),
scenarios nine (a third way for the work of a value, the entry of a name after
the check of a value, the works of a chunk after the sentences, the document
fields, and the four steps that choose, after the catalogue); a change to
the default's drawing reaches both. The run reads the drawing with every part
drawn (`Flow.tree`), and the fingerprint of the flow is that of this drawing, so
the same drawing written with parts or without has the same. The file is read
strictly: an unknown key, a key written twice, a number that is no whole number or
below its least, a change that names no step or part, and a drawing the run could
not do (`flow.problems`: a box
where it cannot stand, a round that may not end, a frame of coordinates without
a state, a condition about something not there yet at its place, a step that
takes what no step before it gives, a box of another profile, the writing not
once at the end) are refused by name, each at its box. A box that is on and asks a request
whose prompt the profile does not write is refused as well
(`flow.prompt_problems`).

There are nine numbers, all whole numbers, each counting something: lines of a
piece (`piece_lines`), pieces of a search (`search_pieces`),
the shares of a search's pieces that come first from tables, figures and text
(`search_tables`, `search_figures`, `search_text`), pieces one request of a search
shows (`search_per_request`), the times a field the document has once reads the
pieces of a search where its values come from a list (`listed_field_factor`),
the times a request whose answer did not hold is asked again (`follow_ups`) and
the replies out of their form a request takes before it is left unanswered
(`replies`). The values of the default profile stand in its file and nowhere in
the code.

Four settings win over the files: `EXTRACT_SEARCH_PIECES` (`search_pieces`),
`EXTRACT_SEARCH_SHARES` (three numbers, tables, figures, text), `EXTRACT_SEARCH_CHUNKS`
(`search_per_request`) and `EXTRACT_MAX_RETRIES` (`replies`). They have no default
of their own; where one is unset the profile's file says the number, and
`docpipe config` shows the flow's value with the origin `flow.json of <profile>`
(`flow.in_effect`). The four settings cover six numbers; the other six have no
setting. A profile's file wins over the default's.

A run takes the numbers once at its start (`runner.take_flow`, in `main()` and in
`make_harvest`) and logs them once per change as `flow: name=value ... [origin];
...`, each number with where it comes from, so that the log of a job says what it
read with. Each pass that asks a model writes the numbers it read with into its
entry of the stamp's `producers` (`runner.producer`): `numbers`, every number in
effect, a setting that won over the file among them, and `flow_file`, the sha256
of the flow's files. They are there for a reader and are never compared: a
changed number makes no harvest stale (`runner.stale` compares the question keys
only). They are not among the keys of the run (`runner._stamp_current`), so a
pass over a stored harvest, a remap or a top-up, neither carries them forward
nor finds them changed, and the entry of the harvest keeps the numbers the
harvest read with.

## Configuration

| Name | Kind | Default | Effect | Where read |
|---|---|---|---|---|
| `EXTRACT_MAX_RETRIES` / `EXTRACT_RETRY_TIMEOUT` | env var | none (the flow's `replies`) / `600` | `MAX_RETRIES`: replies out of their form a request takes before it is left unanswered; a failure that is the server's is asked again until the run halts (`runner.Failures.attempts`). Where it is set it wins over the flow's `replies` (see The flow file). `RETRY_TIMEOUT`: client timeout (seconds) the repeat of a request that timed out gets, every request of the stage alike; a request's own longer time stays, and one that ended on a server error keeps its time | `runner.py`, `runner._client`, `scheduler.Repeats` |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` / `LLM_TIMEOUT` | env var | `http://localhost:8000/v1` / `EMPTY` / `Qwen/Qwen3.5-122B-A10B-FP8` / `180` | The address, the key and the model name every request of the stage goes out with (the model name is written into the stamp), and the client timeout in seconds, which starts when a request is sent and not while it waits; a retry after a timeout gets `EXTRACT_RETRY_TIMEOUT` instead | `runner.py`, `runner._client` |
| `EXTRACT_RETRY_WAIT` / `_MAX` / `EXTRACT_TRANSPORT_WAIT` / `_MAX` | env var | `2` / `6` / `15` / `120` | Seconds before the next attempt. The short curve, `RETRY_WAIT` times the attempt up to `RETRY_WAIT_MAX`, follows the model's own mistake. The long curve, `TRANSPORT_WAIT` doubling per attempt up to `TRANSPORT_WAIT_MAX`, follows a request that never arrived or ended on a 429, a 5xx or a timeout; every step that asks a server waits by the same two curves (`providers/patience.py`) | `patience.retry_wait` |
| `EXTRACT_SEARCH_PIECES` / `EXTRACT_SEARCH_SHARES` / `EXTRACT_SEARCH_CHUNKS` | env var | none (the flow's `search_pieces`) / none (its `search_tables`, `search_figures`, `search_text`) / none (its `search_per_request`) | The budget of every search, read by `runner.search_budget`: how many pieces a search for an open coordinate or a field a document has once shows (a field with a list reads `listed_field_factor` times as many); how many of them come first from tables, figures and text, scaled to the budget (the setting lists three whole numbers in that order, such as `20,15,15`), the rest being the best of any kind; and how many pieces a request shows. A setting that is set wins over the flow file (see The flow file). A coordinate whose budget ends with pieces unshown is `exhausted`; `runner.read_to_end` sets the budget to every piece for `--top-up-open` | `runner.make_reader`, `engine.Engine.box_order`, `addressed.Reader.shown_order` |
| `EXTRACT_BATCH_SOURCES` / `EXTRACT_BATCH_CHARS` | env var | `6` / `14000` | Passages and characters of passage text a value request was sized for; they only enter the context budget (`runner.context_budget`) | `runner.py` |
| `EXTRACT_PRIOR_MAX` | env var | `24` | Earlier values a request was told it has; it only enters the context budget (`runner.context_budget`) now | `runner.py` |
| `EXTRACT_MAX_SOURCE_CHARS` | env var | `16000` | The longest stretch of passage text a request was sized for; it only enters the context budget now. A table's parent section is shown whole | `runner.context_budget` |
| `EXTRACT_CODE_ROUNDS` | env var | `2` | Sandbox rounds a compute question may spend on a self-checked value | `runner.make_computer` |
| `RERANK_BASE_URL` / `RERANK_MODEL` / `RERANK_POOL` / `RERANK_DRAWN` / `RERANK_DRAWN_FROM` / `RERANK_API_KEY` | env var | empty / `Qwen/Qwen3-VL-Reranker-8B` / `30` / `20` / `100` / `EMPTY` | The vLLM server whose `/rerank` orders the pieces of a plan for each field and every passage search (empty: the vector search's order, the plan's order without the search), the model it serves, how many of the best passages of each kind a passage search hands it, how many more of each kind it draws at random and up to which place it draws them (the order of the pieces scores every piece and draws none) | `rerank.py`, `runner.make_more_sources`, `runner.make_chunk_reranker` |
| `LLM_TOOL_CHOICE` | env var | `none` | The `tool_choice` every request of the pipeline sends; `none` keeps an agent endpoint from calling a tool of its own, empty or `off` sends none | `llm_preflight.request_extras` |
| `CODE_EXEC_PARALLEL` | env var | `1` | Code runs one run has out at the sandbox at a time; match the service's `KWP_SANDBOX_PARALLEL` | `runner.SANDBOX_SLOTS` |
| `EXTRACT_FIELD_PARALLEL` | env var | `192` | The rule `compute_parallel`: the questions of the compute step at once. With the adaptive limit on, the limit (`EXTRACT_LIMIT_MAX` at most) bounds the requests, and the finds and coordinates of a survey run on a pool sized to the limit's maximum (see The adaptive request limit); the documents at once are bounded by `EXTRACT_BATCH_DOCS` (`documents_in_flight`) | `runner.make_computer`, `runner.start_limit` |
| `EXTRACT_ATTACH_IMAGES` / `EXTRACT_LOCATE` | env var | `1` / `1` | Off, respectively: no crop attaches to a transcription or review request (no `images/` dir needed), and a figure stands as its description, or `make_locate` returns `None`, no quote placed on the page | `runner.py` askers, `runner.make_locate` |
| `EXTRACT_IMAGE_MAX_SIDE` | env var | `1280` | Longest side, in pixels, of a crop that rides along with a request; a larger one is shrunk to it, and the tokens counted for a crop follow from it | `runner._image_data_url`, `runner.IMAGE_TOKENS` |
| `EXTRACT_LOCATE_MAX_PAGES` | env var | `3` | Pages of the PDF tried, the section's first page first, to place a quote's highlight rectangles before the quote gets the flag `not_located` | `runner.make_locate` |
| `EXTRACT_LOCATE_CACHE_PAGES` | env var | `512` | Pages of words `make_locate` keeps across documents; a cache hit is a dict lookup and takes no lock, only a miss enters MuPDF under one | `runner.make_locate` |
| `EXTRACT_CONTENT_CACHE_OWNERS` | env var | `300000` | Passages whose text a run keeps in the one store every thread shares (the rest of the document, parents, owner sources, more passages); each is read once, past the bound the oldest goes, `0` keeps all | `runner.make_shared_content`, `runner.main` |
| `EXTRACT_BATCH_DOCS` | env var | `256` | Most documents in flight at once under rolling admission, largest first by section count, filename breaking a tie; within that ceiling, which only guards the runner's memory, a document starts while the model requests in flight stay below the adaptive limit (`document_room`). A finished one is written at once and the next starts, so no document waits on a group | `runner.main`, `runner.harvest_documents`, `runner._documents` |
| `EXTRACT_MAX_MODEL_LEN` | env var | `32768` | Fallback context window a request's answer room is sized against; overwritten by `set_model_len` from the server's own preflight report where it gives one | `runner.set_model_len`, `runner.answer_room` |
| `EXTRACT_RETRY_TEMPERATURE_STEP` | env var | `0.1` | Sampling temperature of a retried attempt raised by this step, once per unreadable reply, capped at `1.0`; every retry loop of this stage applies it | `runner.retry_temperature` |
| `EXTRACT_TRACE` | env var | `1` | Off, every trace call returns immediately and no trace file is written | `trace.py` (`ENABLED`) |
| `EXTRACT_SERVER_DEAD_AFTER` | env var | `180` | Seconds the model server may stay silent to the health probe (`GET /models`, every 15 seconds; not run for a hosted API or a replay) before the run ends as for a dead server: what is harvested is written, the rest is not, exit 1 | `runner.watch_server` |
| `EXTRACT_SHOW_UNPARSABLE` | env var | `20` | How many unreadable replies of a run the log shows with their start and finish reason; the cause is logged for every one | `runner._unparsable` |
| `EXTRACT_LIMIT_ADAPTIVE` | env var | `1` | `0` turns off the adaptive request limit, the scheduler and the pool of the limit's size; the other pools alone then bound the requests | `runner.start_limit` |
| `EXTRACT_LIMIT_START` / `_MIN` / `_MAX` / `_STEP` / `_BACKOFF` / `_POLL` | env var | `128` / `16` / `512` / `8` / `0.8` / `5` | The adaptive limit (see The adaptive request limit): where it starts, its floor and its ceiling in requests, the requests it grows by, the factor it is multiplied by on a step down, and the seconds between two looks at the server. A hosted API starts at the floor | `throttle.py` |
| `EXTRACT_LIMIT_KV_GROW` / `_KV_HIGH` / `_TPOT_MAX` | env var | `0.80` / `0.92` / unset | KV cache fractions: the limit grows only below the first and steps down at the second. `TPOT_MAX`: seconds per output token above which a sample steps the limit down too; unset, the token time never does | `throttle.Controller.decide` |
| `EXTRACT_PROVENANCE` | env var | `1` | `0`, `false`, `no` or `off` writes no provenance file (`<graph>.prov.ttl`) beside the graph | `provenance.enabled` |
| `--document ID` / `--force` / `--force-stale` | CLI flag (ID repeatable) | none / off / off | `--document` restricts a run to named ids; `--force` redoes every document, `--force-stale` only those `stale` | `runner.main`, `runner.stale` |
| `--image-root` / `--pdf-root` | CLI flag | profile's processed dir / none | `--image-root`: crop directory for `EXTRACT_ATTACH_IMAGES`. `--pdf-root`: the PDF directory the `Documents` table names. A quote of a section's text is looked up on its page there, the highlight rectangles go into the row, and a quote not found on the page gets the flag `not_located`; without the option no quote is looked up, and tables and figures are never compared with the PDF. It also names `ROOT/processed` as the crop directory unless `--image-root` is given | `runner.main`, `resolve_image_root`, `make_locate` |
| `--spec FILE` | CLI flag | none (the profile's `SPEC_PATH`) | The spec of a column of one's own, read instead of the profile's, for the harvest, `--review`, `--top-up`, `--top-up-parameters`, `--recheck` and `--remap`. `OUT` has to lie below the folder of FILE (exit 2 before anything is written), so the harvest has its own stamps. With `--serialize` it is not read: a warning says so (see A column of one's own) | `runner.main`, `runner.run_spec_path`, `scratch.folder_problem` |
| `--recheck` / `--remap` / `--keep-stamps` | CLI flag | off | Runs `recheck.run` / `remap.run` over `--out`, no model needed, though both open the database read-only where a profile closes lists per document; `--keep-stamps` (recheck only) leaves stamps instead of clearing them | `runner.main`, `recheck.run`, `remap.remap_file` |
| `--top-up` / `--top-up-key KEY` | CLI flag (KEY repeatable) | off / none named | Runs `topup.run`, needing the model and index; `--top-up-key` restricts the changed keys swept to the named coordinates | `runner.main`, `topup.actionable` |
| `--top-up-parameters` | CLI flag | off | Appends the parameters the spec has gained since a document was harvested to the harvest in `--out`, per document, with the harvest's own loop, instead of harvesting it again; needs the model and index. Refused together with `--top-up` (exit 2); `--top-up-key`, `--force` and `--force-stale` change nothing for it; its traces go to `trace-topup/`. Exit 1 when a document was not read completely, and nothing is written for it | `runner.main`, `topup_parameter.append_document` |
| `--review` / `--review-limit N` | CLI flag | off / `0` | Runs `review.run`, one request per value of level C or D, up to N total | `review.run` |
| `--profile NAME` | CLI flag | `$DOCPIPE_PROFILE` | names the profile whose spec, prompts and hooks the run reads; the stage refuses to run without one, in a line naming the available profiles, and `__main__.py` binds the flag before `runner` is imported | `runner.main`, `docpipe/profile.py` |
| `--serialize TTL` / `--print-context-budget` | CLI flag | none / off | `--serialize`: no harvest, hands `--out` to `serialize.run`, which calls the writer of the drawing of the profile's graph file. `--print-context-budget`: prints the tokens, per request, that the largest request of a harvest needs, then exits | `serialize.run`, `runner.main` |
| `--also-harvest DIR` | CLI flag, repeatable | none | With `--serialize`: a further harvest directory of the same plans, whose rows are compared with this run's numbers and never written; a node another run disagrees with is marked contested in the full graph and left out of the strict one, and the graph log counts it (see [the knowledge graph](graph.md)) | `runner.main`, `acrossruns.read_runs`, `graph.Writer._across_runs` |
| `--no-provenance` | CLI flag | off (the file is written) | With `--serialize`: no provenance file beside the graph, as `EXTRACT_PROVENANCE=0` | `runner.main`, `provenance.enabled` |
| `FRAME` | profile hook | none | The frame coordinates (kwp: scenario and year): the plan's years date them, and `--top-up` blocks a changed key that names one (`runner.main`, `topup.actionable`). No coordinate of a plan closes a row: `SLICE`, `READ_IN_FULL` and `kept_quantities()` were deleted on 2026-11-10, and what closes a row now is a coordinate with an entry a value must have, the spec's `keep` at a coordinate (`fields.kept`, `fields.closed`; the scenarios spec uses it for `work`), which gives the state `out_of_slice` | `runner.main`, `topup.actionable` |
| `PROMPT_CHECKS` | profile hook | the extended profile's, else none | Entries `(what is checked, prompt id, passage, has to be there)`: passages the profile's prompts have to hold or must not. Read by `docpipe preflight` and by nothing in a run | `preflight.audit`, `preflight.prompt_checks` |
| `not_extracted` | profile rule | none | A table `(shape, property)` to one sentence of reason: the properties of the profile's shapes it leaves out on purpose, so that `docpipe preflight` does not warn about them. Scenarios declares 20 | `preflight.not_extracted`, `preflight.shapes_verdict` |
| `shapes_files` | profile hook | none (the check is skipped for a profile without the hook or a refresh) | A callable that returns the SHACL files the profile's graph is held against, those of its last refresh. Each profile names the SHACL files of its last refresh (kwp the MHPKG shapes) | `preflight.shapes_verdict` |
| `ALT_LABEL_LANGUAGE` | profile hook | required by the profile's `vocabulary` module | The language tag of the alternative labels a vocabulary snapshot keeps: `de` for kwp, `en` for scenarios and the built-in profile. An alternative without a tag is written in the language of its term's label (English in the OEO): where that is this language it stands beside the tagged ones, elsewhere it is kept only where none is tagged in this language. The core fixes none | `profiles/*/vocabulary.py`, `ontology.build` |
| `span_marks` | rule | none | What each row of a value stated for a span of years takes where it read nothing of its own: a mapping from a coordinate to its entry, kwp's `{"qualifier": "out:approximate"}` (see Asking a coordinate of a value) | `runner.span_marks_of`, `reading.span_rows` |
| `flow.json` | profile file | the default profile's whole flow | The drawing of the reading and the numbers that bound it, the steps several frames go through once as a part (`parts`); a profile that extends another writes the `numbers` it sets differently, laid over the inherited ones, and the `changes` it makes in the drawing it inherits (`flowparts.apply`). `piece_lines` is the lines of a piece a plan is read in, and it moves the key of a kept order (see The flow file and Pieces and addresses) | `flow.load`, `runner.take_flow`, `addressed.order_key` |
| `plan_fields` | spec block | none | What a plan settles for all its values and its own years, each asked once, as a field a document has once: a mapping of a key to `{name, means, sentence, kind, state}` (`settings`, `base_year` and `target_year` say their `kind` by their key, any other key has to say it: `settings` or `year` with a `state`; one field per kind and state; kwp all three, scenarios the settings only; in no fingerprint; `of` at the two year fields says which frame pairs are that state, read only by the passes over a stored harvest; see What the plan settles) | `spec.load`, `runner.make_reader`, `addressed.Reader.settled` |
| `works` | spec block | none | The field that finds the works a publication presents, compares or cites beside itself, and the question asked of each new work for each of its fields, `{name, means, fields: {uri: question}}` (scenarios; a question for a uri the spec does not have is refused; in no fingerprint; see Works beside the publication) | `spec.load`, `runner.make_reader`, `runner.names_asked`, `profiles/scenarios/blocks.works` |
| `beside` | key of a parameter with `vocabulary_dynamic` | none | The `out:` entries a list closed per document always has beside the names the document gives (scenarios: `out:multiregion` and `out:other` for `scenario_region`); in no fingerprint | `spec.load`, `runner.fill_dynamic_axes` |
| `decimal_mark` | rule | `.` (kwp sets `,`) | `,` or `.`: how the profile's documents write the decimal, which decides what the digits alone leave open ("3,251" is 3.251 or 3251); any other value is an error | `verify.decimal_mark` |
| `document_axes` | profile hook | none | A callable `(connection, document_id)` that returns `{axis name: {uri: [labels]}}`, the closed lists of the spec's dynamic axes for that document (scenarios closes its regions); every batch of the document carries the spec with them | `runner.fill_dynamic_axes`, `runner.make_document_spec` |
| `document_context` | profile hook | none | A callable `(connection, document_id)` that returns `{"name": ...}`, what the document itself contributes to the sentence it is searched with (the municipality); the caption of the first passage found is added to it | `runner.document_anchor` |

The context budget (`runner.context_budget`) is the tokens one request of
one prompt needs at worst. Its payload term is the largest of the widest
single parameter, which a request planned for one parameter carries whole,
all parameters' class lists together, which a request planned for no
parameter carries at once, and the widest slot a request offers, its
options with their definitions as the model reads them (`runner.field_slots`).
For scenarios that slot is the value of `study_sector` asked again, 154
entries in 63,230 characters. The budget adds three shows that nothing bounds,
each the largest of any current document, counted off the database in one pass
(`runner.shows_tokens`), in words times `window_words_per_token`: the headings
(every section title, as the line a request shows it), the whole title page (every
line of page 1, or of the page `title_page_also` names) and the hit outline (every
table and figure of a section, as `shows._hit_outline` lists them). The title page
and the outline are added only where the flow shows them (`shown_by_flow`:
`context_budget` and `request_budget` take them as `title_page` and `outline`), and
the doctor's extract line (`doctor._extract_budget`) passes the same numbers
(`runner.headings_tokens`; `extract --print-context-budget`). A run needs the largest of these budgets over
the prompts it sends (`runner.request_budget`, `runner.survey_prompt_ids`): one
for each kind of request of the harvest (`addressed.KINDS`), the check and the
names where the profile writes them. The review
prompt has a line of its own in the doctor and does not count. That number, in
tokens per request, is what `--print-context-budget` prints, what the doctor's
extract line shows and what the check of the served window before the first
document holds the server to: it is what the model server's `--max-model-len` has
to cover (the number is the one `--print-context-budget` prints for a profile and
moves with its prompts and its lists). A profile with several
long lists, as scenarios has, can therefore need a window above the 32768 that
`EXTRACT_MAX_MODEL_LEN` falls back to.

## Failure modes

A claim is refused, not silently dropped, whenever `verify.verify_tuple`
finds a fixed problem: the value is not a number where required, a required axis is missing or outside its own
list, the quote is missing, too short, or not found in its source even
after repair, or the value does not occur in its own quote. `pipeline.route_claims` refuses a
claim before verification when it names no real source and quotes
nothing found in any of them. A category or axis value the model chose
that is outside the spec's vocabulary is not refused outright, unless
the axis is required: it is kept with its wording and flagged
`unmapped:<axis>:<wording>`, since refusing every unforeseen spelling would
shrink the harvest on exactly the wordings a vocabulary review most needs. A
unit is treated the same way and never refused (owner decision 2026-11-07): a
number whose unit is no entry of `units_accepted` stays read with its printed
unit, flagged `unmapped:unit:<print>`, without `value_target`.

In the search, a find that does not hold is told once with its reason in a
follow-up and, where it still does not hold, the coordinate is `unbacked`; since
2026-11-13 that no longer ends the search in the shipped flows: the round beside,
the search on and the search round stop only at `read`, so an `unbacked`
coordinate is searched on and keeps that state only where nothing else is read. A
piece that holds no answer lets the search go on, until every piece of the plan was
shown (`unstated`) or the budget of pieces is spent with pieces of the plan unshown
(`exhausted`); a search request that came to no reply goes on with the next pieces.
From round 2 on the search round writes a new search sentence (`search_anew`). A
dimension printed only at its line (`own_only`) ends `unstated` where it is printed
with the number itself (`own_value`) and its line does not give it; any other is
shown its own chunk whole, without neighbours, in a round of its own first. The
box beside shows the value's own chunk whole between its neighbours. A reply that
does not parse, is empty, or arrives as a non-dict is shown back to the model
whole with what was wrong (`runner.asked_again`), as the model's own turn above
the correction: the harvest's corrections (the phrases `syntax` and `outside_text`
of the extraction phrases) name only the place and the message and no longer quote
the reply, so it stands in the request once. Where that does not fit the window,
the request starts anew with its cause named in one sentence (phrase
`asked_anew`). No JSON is repaired.

At the document level, `finish_document` writes the JSONL file every time
and withholds the stamp entirely, forcing a full redo on the next run, in
three cases, which `not_happened` tells apart and the pass that appends a
parameter asks as well: more than half a document's planned sources came back
from a server it could not reach (the rule `unreachable_share`, `0.5`), not one batch
answered at all, or any one of its requests ended on a 429 or a 5xx, timed out, was
refused to the end or failed in our own code. The last
count adds the `unserved` sentinels to the document's entry in `UNSERVED`,
which the callers pass as `lost`; one is enough, because such a request was
never answered and nothing says it cannot be.
Only a resume, not a byte count, tells these cases apart from a genuinely
finished document. In all three cases an earlier stamp is removed before the
file is written: it vouched for the file this one replaces, and left in place
it would have a resume skip a document whose stamp was just withheld. The
removed stamp, like the replaced file, is kept under `archive/` first.

`finish_document` returns whether the document is stamped, and a document
written but left unstamped is a failed document. `verify`, the step in `main`
that folds a document's answers and calls `finish_document`, hands the value
on, `harvest_document` returns `(stamped, failures)` with one failure added
when the document is not stamped, `harvest_documents` adds the failures up,
and `main` returns 1 when there are any. The exit code is 1 for a document
written and left unstamped as it is for a server that stopped answering.

`harvest_document` of `runner.main` harvests a document from its order to its
file (`surveyed.SurveyedHarvest`, see The run harvests from the survey). A
document a stop or the dead-server cut left unfinished is not written at all and
adds no failure of its own; the dead server or the SIGTERM that left it decides
the exit code. A step that raised ends the document: `harvest_documents` counts
the failure and logs it, nothing is written, and a resume harvests the document
again. The pass that appends a parameter (`surveyed.ParameterPass`) and the pass
that reads unread passages (`surveyed.UnreadPass`) take the place of
`harvest_document` in this loop and return `(written, failures)` the same way, so
`harvest_documents` and `main` count them by these rules.

A time limit ends a run the same careful way. `install_stop_handler` puts a
SIGTERM handler in place, so that a time-limit trap or a manual kill sets
`STOP` instead of letting the interpreter die where it stood. Documents run
under rolling admission, `harvest_documents`, as many in flight as the server has
room for (`document_room`) and at most `EXTRACT_BATCH_DOCS`. A model server that
stays silent to the health probe for `EXTRACT_SERVER_DEAD_AFTER` seconds ends the
run at once (`watch_server`): what was harvested is written and stamped, the rest
is not, exit 1. Once `STOP` or a dead server sets `Halted`, no new document
starts and a document already in flight is cut at its next request. Such a
document is not written, so a resume harvests it whole instead of the run
stamping it as though every request had come back. Once `STOP` is set the run
logs, closes the trace and exits hard with `STOPPED_EXIT` (`143`) rather than
waiting on the threads still open, which are not daemons and could hold the
process for minutes.

Among the six maintenance passes, `--recheck` and `--remap` never call a
model, so their only failure mode is a coordinate they cannot settle,
left open rather than guessed at; `--recheck`, `--remap` and `--review` also leave
alone, stamp included, a document whose lists cannot be closed. `--top-up` blocks an entire document
the moment a changed stamp key names anything it cannot sweep, and a
re-swept claim the verifier refuses keeps its prior reading.
`--top-up-parameters` leaves a document stale as a whole, with no failure,
when anything but the addition moved, and writes neither file nor stamp for a
document whose new parameters were not read completely, which ends the run
with exit 1 (see The passes that revisit a harvest). `--top-up-open` keeps the
old block of a coordinate it could not settle, skips a document with no trace
of what was read, and writes nothing for a document whose unread passages it
could not read completely, which ends the run with exit 1 as well. `--review`
never overwrites a value; a row
already flagged `review:` is never asked twice, and a reply the model
never sends leaves no trace, so the row is offered again later.

## Measured behaviour

- The kwp spec's numeric units, nine for energy and forty-two for
  emissions, share not one spelling; on Kassel not one of 559 accepted
  tuples contradicted its own unit, yet asking the model to choose the
  parameter anyway cost 322 of 1,043 field windows, 30.9%, and 18.0 of
  187.5 field minutes per plan, before the unit was used to derive it
  instead (windows of the field-by-field flow, removed on 2026-11-08): the
  unit is asked first, as its own coordinate, and `derive_parameter` settles the
  parameter from the entry chosen, or, for a wording, from the spec's one text
  parameter (`fields.py`).

## Modules

`spec.py` loads and validates a profile's contract into `Spec`,
`Parameter` and `Axis`, and computes the per-question fingerprints the
stamp is built from; every other module imports it. `fields.py`
computes a tuple's deterministic skeleton, its slots, from the spec
alone, and defines the seven coordinate states.

`pipeline.py` holds the helpers of the fold: routing a claim to its real
source (`route_claims`), `merge_field`, `fold_claims` and `drop_repeats`, and the
plan's years a year may be named by (`named_year`). `verify.py` is the last
check a claimed tuple passes, value against the spec's closed lists and
units, quote against the literal source text, returning a `Verified`
tuple or a `Refusal`. `trust.py` grades an accepted tuple's evidence, A, B,
C or D, from what the harvest already recorded, and folds a whole
document's tuples into the closing summary line; every maintenance pass
calls it to recompute a rewritten file's summary.

`units.py` numbers a plan's sentences and table cells and cuts it into pieces
(see Pieces and addresses; `docpipe/sentences.py` says where a sentence ends), and `addressed.py` is the reading of a document: the
figures' transcriptions (`Transcripts`), the order of the pieces (`Orders`) and
the reader (`Reader`) with its requests (`KINDS`) (see Pieces and addresses to
Searching for what a value's place does not say). `thread.py` cuts a prompt into
its parts, `survey.py` holds what a stored order says each field was read in, and
`reading.py` what the reading shares with the steps around it: the coordinates a
field is asked, the rows of a span of years, linked ranges, what the compute step
fetches itself (`Gathered`) and what reading a field in a passage came to (`Read`).
`surveyed.py` is the loop that joins them for a document and the passes over a
stored harvest (see The run harvests from the survey). `scheduler.py` is the one request queue of a run,
oldest document first (described under The adaptive request limit). `compute.py`
holds what every open question of the compute step has (see The compute step).
`found.py` reads where earlier harvests found something (see Starting at what
was found). `archive.py` copies a harvest, stamp or trace file aside before any pass
replaces it, and `stats.py` counts where a run's harvest is hard; both are
described under Archive and stats. `trace.py` writes the per-event trace files this stage, `--top-up`,
`--top-up-parameters` and `--top-up-open` produce, never aggregating anything itself; `schema.py` generates the
published JSON Schema for a harvest line, a stamp and a trace event from
the spec and from `trust.py`'s own constants, so the two cannot drift
apart. Called by its own CLI entry point, `runner.py`'s
schema self-check, and `preflight.py`. `serialize.py`
walks a harvest
directory, keeps only the rows a run accepted (`collect`), and hands
each document's rows to the writer of `graph.py`, which writes the drawing of the
profile's graph file; `run`
refuses to write when no document produced anything, so an empty or
unreadable directory cannot overwrite a valid graph from an earlier
run. Called only by `runner.py`'s `--serialize` branch.

`runner.py` is the harvest CLI and by far the largest module of the stage: the
makers of the harvest's askers (`make_asks`, `transcript_fingerprint`,
`make_reader`, `make_harvest`, `make_computer`), the
retrieval and the shared request client, the resume-stamp comparison, and the
argparse branches dispatching `--recheck`, `--remap`, `--top-up`, `--review` and
`--serialize` to their own modules. `--top-up-parameters` and `--top-up-open` are
no branches of their own: they run the harvest's loop with
`surveyed.ParameterPass` and `surveyed.UnreadPass` as the step for one document,
and `fold_answers` and `not_happened`, lifted out of the harvest's own code, are
what they share with it.

`topup.py`, `topup_parameter.py` and `topup_rest.py` hold the rules of the
passes over a harvest already on disk: the first re-reads one coordinate of the
rows that have it (and, as `--top-up-open`, the coordinates a harvest left open),
the second holds what the stamp says of a parameter the spec gained and how its
rows are appended, the third what a trace says was read. The two passes that
read with the model are in `surveyed.py` (`append_parameters`, `append_unread`).
`topup.read_harvest` reads a file down to its bytes for all of them.

`throttle.py` reads the server's own queue and steers the adaptive
request limit every client `runner.py` makes waits in; see The
adaptive request limit under Method. `scratch.py` is where a column of
one's own lives and why its harvest stays there: the names of the folder's
files and `folder_problem`, the one rule that keeps a run with `--spec` out of
a profile's harvest (see A column of one's own); `docpipe/column.py` is the
command that writes the column's draft.

`contract.py` is the core's half of the five prompts that a profile writes as
parts files: where the templates lie, the languages they come in, the language a
profile's parts files are in and the facts the code fills into them (see The
prompts); `docpipe/prompts.py` puts a template and the parts together. The
templates themselves are the files under `docpipe/extraction/contract/`.

`identity.py` names a harvested row from what it says and finds its passage
again after a rebuild; `wording.py` is where the stage's own sentences come
from, per profile; `preflight.py` is the check a profile passes before a
corpus run (see The check before a run), started by `docpipe preflight`;
`replies.py` holds the reply schemas of the stage's
requests, for an API that generates inside one (see [the provider
layer](providers.md)). `gold.py`, `evaluate.py` and `benchmark.py` are
[measuring a harvest](evaluation.md).

`scripts/curation_list.py`, `scripts/harvest_compare.py` and
`scripts/trace_report.py` are read-only reporting tools over a harvest
directory: a sorted list of untrustworthy values, a profile's own
acceptance numbers, and a trace's event distributions, called only by a person
from the shell.

See [the harvest contract for kwp](../contract/kwp.md) and [the harvest
contract for scenarios](../contract/scenarios.md) for what a profile's
parameters and vocabularies publish, [what a coordinate's state
means](../contract/states.md) for the seven states in full, [how much of
a value the run can stand behind](../contract/trust.md) for the trust
levels and reasons, and [the knowledge graph](graph.md) for how only
an accepted tuple becomes a triple.

## Module reference

The docstring of each module of this stage, verbatim from the code and generated by `scripts/build_docs.py`. The chapter above is the account; this is the reference. Edit the docstring, not this page.

<details>
<summary><code>docpipe/extraction/__init__.py</code></summary>

__init__.py: Marks the extraction package as the OBIE stage.

OBIE (ontology-based information extraction) turns passages a document's index
already found into typed value tuples for a knowledge graph, using a profile's
ontology as the contract. This file carries no code besides the docstring;
`pipeline.py` holds the helpers of the fold, `runner.py` wires the harvest to
a live corpus and model, and `spec.py` loads the contract.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/pipeline.py</code></summary>

pipeline.py: What turns the claims of a harvest into verified value tuples.

`group_items` folds passages into batches read in one request each. Every
claimed tuple, whichever request produced it, passes `verify_tuple`; refusals
are kept alongside the accepted tuples, because a harvest that cannot say what
it threw away reads as complete when it is not. `fold_claims` and `fold_batch`
verify a reply's claims into a `DocumentReport`; `write_report` writes that
report's tuples, refusals, per-parameter states and one summary line to one
JSONL file, atomically.

A coordinate is checked for two things and no third: its quote stands in a
passage that was shown, and the quote carries the answer (`merge_field`).

The module's own correctness is a pure-code property and is tested without a
GPU; the wiring to the live inference stack lives in `runner.py`.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/runner.py</code></summary>

runner.py: Wires the pure harvest loop of `pipeline.py` to the live stack.

A run reads each plan in pieces of numbered lines (`surveyed_flow`, which
stops the run where the spec names no order of its coordinates or the
profile lacks a prompt of the harvest): every piece asked for every field in
the order a reranker gives it, each coordinate of each value found asked on
its own, and a coordinate its place does not state searched for
(`addressed.py`, run per document by `surveyed.py`), then the fold, the
compute step and the file with its stamp as below. The passes over a stored
harvest run on the same steps.

This module supplies the loop's expensive dependencies from the real world:
FAISS retrieval with owner exclusion, the model calls, and locating a quote on
its page in the source PDF, plus resume stamps and the CLI. Heavy imports
(faiss, torch-backed embedders, fitz) happen inside functions, so importing
this module stays cheap and a test that only touches the package pays for no
GPU stack it does not use.

`make_retrieve` fuses every probe handed to it into one FAISS search per
document and ranks each owner by the best score any probe gave it; measured
over 65 documents and 15,082 values, the fused ranking put the source a value
was really read from at median rank 26, against 77 for the old per-probe
concatenation. A probe is a HyDE-style sentence a model writes:
`document_anchor` writes the one short sentence per parameter the document is
searched with, which is a cache miss by construction.

The requests parse the reply strictly: one JSON object and nothing else. A
reply that is not that is asked again with the cause named (`_reply_fault`).

`make_locate` finds where a quote sits on its page in the source PDF, through
the same alignment the app highlights with. Resume stamps (`_stamp_current`,
`stale`) record a fingerprint per question a spec asks (`spec.fingerprints`),
so an ontology edit restales only the documents asked through the coordinate it
touched, not the whole corpus. `main` is the CLI: a normal harvest, and the
`--recheck`, `--remap`, `--serialize`, `--review`, `--top-up` and
`--top-up-parameters` maintenance passes over a harvest already written.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/spec.py</code></summary>

spec.py: The contract between a profile's ontology knowledge and the core.

The core never reads OWL or TTL. A profile distils its ontology into this
declarative form: which parameters to extract, along which axes, with which
closed vocabularies, and one real example per parameter. Everything the
extraction stage does downstream (prompt building, verification, refusal of
out-of-vocabulary answers) leans on this file being right, so loading is
strict. `load` fails loudly here, naming the field, rather than three hours
into a batch.

The module also computes a fingerprint per question a spec asks: one sha256 per
parameter, per category answer space and per axis (`fingerprints`), plus one
for the coordinate that names which parameter a value belongs to
(`parameter_slot_fingerprint`). `runner.stale` compares a document's stamp
against these keys rather than against the whole file's hash, so an edit that
touches no question a document was asked through, such as a graph block or a
comment, costs nothing on the next run.

Three kinds of text a model is shown stand in the spec beside its parameters
(owner decision 2026-11-10; they stood in each profile's Python before): what a
document settles once for all its values (`plan_fields`), the other works a
document presents and what is asked of each (`works`), and the fixed entries of
a list the profile closes per document (`beside` of such a parameter). They
are loaded as strictly as a parameter and are in no fingerprint: a reworded
one leaves a harvest current, as a reworded prompt does.

What a field's value is and how it is checked is a block with settings
(owner request 2026-11-14, wish 4b: "Bei der Spec ... sollten die Baublöcke
und Einstellungsmöglichkeiten genau wie im Flow fein sein"): a value type
says how the answer is given, whether it has units and is converted onto
the field's unit, and how it is found in its quote (`ValueType`; the four
the program has always had are presets a spec may add to under
`value_types`). A dimension may be derived from a condition about the
reading as from the unit (`derive`), a field of the whole document says
what it is (`kind`, `state`) instead of being known by its key, and a field
may carry checks of its own (`checks`): a condition under which its answer
is refused and the sentence it is asked again with, as the flow's own check
does. None of these adds a check of the program's own: the quote must show
the passage and the answer must stand in the quote, as before.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/fields.py</code></summary>

fields.py: Computes the deterministic skeleton of a tuple from the spec.

A tuple's shape is not something a model decides. The spec already
states which coordinates a parameter has, which of them are a choice
from a closed list, and which are a number or a wording, and that
shape is identical for every value in the corpus. So the shape is
computed here, from the spec, and the model is never asked for it. It
is asked, one field at a time, to fill the shape in.

Asking per field is the point. One request for every coordinate lets a
model quietly drop one it is unsure of, and dropping is
free: the field stays nullable, nothing refuses it, nothing counts
it. Measured on the 204 document corpus run, the year was missing on
63.5 percent of all values, and on 13 percent of those it stood in
the very quote the model had itself cited. A request that asks for
one field and shows the choices has no such exit: it names the entry
and the passage it was read in, or it states that the passage does
not say.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/verify.py</code></summary>

verify.py: Checks a claimed tuple against the spec and the source text before
it is written to the harvest.

An extraction reply states a value and cites the passage that supports it.
Before anything is written, the claim is checked against what the model does
not control: the spec's closed vocabularies, and the source text the quote has
to sit in verbatim.

A claim that passes carries an evidence tier stating how well it is backed.
`TIER_TEXT` applies when the quote sits in the document's refined section text
and the passage was located in the source PDF; the value can then be shown
highlighted on its page, the strongest evidence available. `TIER_VISUAL`
applies when the quote sits in a table transcription, a caption, or a figure
description, or the model read it off the image itself; the evidence is then
the page and that image. A `TIER_VISUAL` claim cannot be confirmed
automatically, because the transcription is itself a model output, so checking
the claim against it would compare one model output to another; confirmation is
left to a person who looks at the picture. A claim backed by neither tier is
refused: it is recorded with a reason and never reaches the output.

Values are not only numbers. An ontology asks for categories and for plain
statements as often as for numbers, and each is evidenced the same way, by the
passage it stands in. Only the comparison between a value and its quote
differs: digits for a number, text for anything else.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/trust.py</code></summary>

trust.py: Grades every harvested value by how far the run can stand
behind it.

Every accepted tuple is verified: its number is in its quote, its
quote is in a shown source, and every coordinate names the passage it
was read in, and that passage carries its answer. That is a floor, not
a grade. Two values that both clear it can still differ: one was read
out of the document's own text with every coordinate read, the other
out of a picture, with a coordinate the run gave up on.

The module computes a deterministic level per value, from what the
harvest already records: no model call, no second opinion, no
threshold anybody tuned.

  A  the document's own text states it, every coordinate read
  B  the same, but read out of a table transcription or a figure
     description (a model's reading of a picture), or out of a
     document whose pages had no text layer and were transcribed page
     by page
  C  open: a coordinate nobody read, or a number read off a figure's
     image that no text prints, and nothing speaks against what was read
  D  in doubt: a coordinate that could not be backed, a computed
     number, a value looked up in a catalogue, a contested identity, a
     second reading that came to something else

The reasons form a closed list, because a reason nobody can enumerate
is a reason nobody can count. C and D are told apart because they ask
for different things: a C wants its gap filled, a D wants a person to
look at what was read. A value that is both is a D. What makes a value
a C or a D is what a curator should examine.

Where in the document a coordinate's passage stands is not a reason.
The harvest takes a reading whose quote stands in a shown passage and
carries the answer, and grading it again by that passage's distance
from the row would be a check the harvest does not make.

A value can be read a second time (`review.py`), and what that reading
came to is recorded on the row as a flag. It never raises a level: the
second reading uses the same model over a narrower window, so an
agreement states that the reading is self-consistent, not that it is
right. Nor does an agreement mark the value `corroborated`: it reads the
same place again, and one place counts once (owner decision 2026-11-05).
Only a second passage that prints the number confirms it.

Measured on Kassel's 559 tuples, 527 came out of a table or figure
image, so image origin alone separates nothing and is not by itself a
warning.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/schema.py</code></summary>

schema.py: Builds a JSON Schema for the harvest, the stamp and the trace.

The harvest is the durable artifact, and the graph is a function of
it. Until this module existed, every later question about a key (what
it means, which OEO predicate it becomes, whether it may be null,
what the closed list is) was answered by reading `runner.py`. That is
not an answer anyone outside this repository can use, and it is not
one this repository can check.

So the schema is generated from the spec, not written beside it. The
parameters, their axes, the closed lists and the questions come from
`profiles/<name>/extraction_spec.json`, and what a field becomes in the
graph from the drawing in `profiles/<name>/graph.json`, so a change that
is not reflected in the schema is a stale document and no silent one.
Three schemas come out:

  harvest  one line of <name>.jsonl: an accepted tuple or a refused
           claim
  stamp    <name>.stamp.json, what produced that harvest
  trace    one line of <name>.trace.jsonl.gz, one event of the run

Every property carries a `description`, and every coordinate
additionally carries `x-question` (the German question the model was
asked), `x-options` (the closed list with the corpus spellings) and
`x-kg` (what it becomes in the graph). `x-kg` lists the arrows of the
drawing that read the field or the coordinate, the same drawing the
serializer writes the graph from, so what a reader is told and what is
written cannot drift apart: each says the box it points at, that box's
class, the property it writes and the brick that makes its object.

    python -m docpipe.extraction.schema kwp            # print
    python -m docpipe.extraction.schema kwp --write    # write into the profile

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/trace.py</code></summary>

trace.py: Records what the harvest did as one JSON event per line, so it can be
counted after the run.

A text log tells a human reading it live what happened. It cannot answer
questions about a distribution over many requests, such as at which rank a
value was found, in which window a coordinate closed, or whether a retry
helped. Every setting this stage has, including `top_k`, the window budget, and
the batch thread count, was chosen at least once without such a distribution,
and every one of those choices was wrong.

Each document therefore gets a second file next to its harvest, with one JSON
object per event and nothing aggregated. Aggregation is left to the report
script, which can be rewritten when the question changes; the trace itself
cannot be rewritten after the fact.

Every event that reports a model request also carries the request as it was
sent (`input`) and what came back (`output`: the reply, or the error the
request ended in), so that a run can be read back request by request (owner
decision 2026-11-05). The request is taken where every request of the stage
passes (`scheduler.Repeats`, `exchanged`) and goes into the next event of the
same thread that reports it: one that carries `prompt_tokens`, or an error of
kind `exception`. With it go the request's times, to the millisecond
(`asked_at`, `sent_at`, `answered_at`: when the caller asked, when it left
the run's queue for the server, when its answer or error came), and `once`
where the answer is that of the same request sent before in the document
and nothing was sent (owner decision 2026-11-07).

Nothing repeated is written twice. A text longer than a reference to it -- a
system prompt, a reply format, a passage, a parameter's description, a list of
options, a picture -- is written once per document as a `piece` event and
referenced by its hash; a payload that is a JSON object is split at its
top-level keys first, and put back with the writing that made it, so `sent`
returns each message character for character. The file is compressed
(`<name>.trace.jsonl.gz`). `lines` reads it, and a trace an earlier run wrote
uncompressed (`<name>.trace.jsonl`), and ends quietly where a killed run left
it.

One thread writes every file (`_write_all`): a thread that traces hands its
line over and goes on, and never waits for a file or for another thread's
writing (owner decision 2026-12-08, "Ja, wie die Ernte": the threads of a
node check waited three quarters of their time on the one lock every line
was written under, whose holder gave the interpreter up for the
compression and the disk while it held the lock). The writer takes what
was handed over in its order and writes the lines of a document in one go.
`flush`, `close` and `set_head` wait until every line handed over before
them is written, and the end of the process writes what is left.

The rule `trace_on` (setting `EXTRACT_TRACE=0` turns it off) decides whether
a run traces at all: off, every call to record an event returns immediately.
`trace_requests` says whether an event carries its request and reply;
`trace_compress`, `trace_time_places` and `trace_piece_min_chars` the file's
form (owner decision 2026-11-11). Each is read where it is used.

Everything a run does can be read back from its trace, not only what it asked
(owner decision 2026-11-14: "sodass eigentlich alles rekonstruierbar ist").
A document's trace starts with its head (`run`: the commit of the code, the
image, the profile, the models, every rule in effect with what authenticates
blanked, the drawing of the flow). Every request is numbered in its document
(`rid`), and one that asks a request again (a follow-up, the same request
with a picture or with the pieces its answer fetched) names the one it
follows (`of`). Every search is numbered too (`sid`, `searching`): the
vector search, the reranker and the pieces taken write their events under
its number, and the requests that show its pieces name it.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/recheck.py</code></summary>

recheck.py: Reapplies the answer-in-quote rule to a harvest written before
the rule existed.

A coordinate is only as good as the passage cited for it. For one corpus run,
that passage was checked against the wrong thing: `merge_field` held it to
sitting verbatim in the source, never to containing the answer. In that run,
27.6% of the years cite a passage that contains no year at all; one of them is
a table caption listing existing heat networks and heating plants, offered as
evidence for the year 1990.

Both halves of a coordinate are already in the harvest file, the wording in
`<axis>_raw` and the passage in `<axis>_quote`, so the rule can be applied to
what is written without asking a model anything. Keeping the evidence next to
the claim is what makes this possible: a rule that tightens later can still be
enforced on an earlier harvest.

The pass cannot fill a coordinate it drops. A dropped coordinate is one the
next run has to read again, and it is marked so that the difference between the
plan not stating a value and the last run not having checked it stays visible
instead of collapsing into an empty cell.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/remap.py</code></summary>

remap.py: Re-resolves a moved or grown vocabulary against a harvest already on
disk.

The resume stamp used to hold one hash over the whole spec file, so a single
new spelling of a term made all 1,082 documents stale at once, about 93 GPU
hours to re-read a corpus over one word. The ontology a spec is written against
keeps moving, so that cost would recur.

None of those hours actually re-read anything. The harvest keeps both halves of
every coordinate, the class in `<axis>` and the document's own wording in
`<axis>_raw`, so that mapping one onto the other is a pure function of the
files on disk. A new alias, a renamed label, or an option moved to another
class is answered by running that function again, with no model, no GPU, and no
index.
A list a profile closes per document, such as the regions a paper names, is
that document's own: the pass rebuilds it from the corpus database, opened
read-only, so a wording is mapped onto the list its harvest was offered.

Four cases stop the pass from settling a coordinate, and each is counted rather
than silently dropped. No wording: the model never sent `<axis>_raw`, so there
is nothing to map from and only the stored URI survives; the coordinate stays
open for a targeted top-up. Not listed: the wording is in neither the old list
nor the new one, so the model's own reading stands rather than being
overwritten with an empty cell. A refusal: a claim refused on this axis may map
once the list has grown, but only a re-harvest can turn it into a tuple. No
parameter: a row names a parameter the spec no longer has, so the pass leaves
it untouched and does not vouch for the document.

The stamp is carried forward only for what the pass could account for. An
answer space fully re-mapped in a document, `axis/<uri>/<name>` or
`value/<uri>` for a category parameter's own list, is written forward; every
other key keeps what the stamp already said. A document whose carrier list
moved and whose carrier wordings all resolved therefore comes out current,
while one with a wording nobody listed stays stale in that one key and nothing
else.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/review.py</code></summary>

review.py: Reads again, under a narrower window, the values at the lowest trust
level.

The record this pass writes is read as more than it is, so what it is comes
first: the same model, over the same document, shown a window that is a strict
subset of the one the sweep already walked, the row's own passage and the
section that passage stands in. It is a self-consistency check under a narrowed
window, not an independent second reading.

What it can catch is a reading that does not hold up when the model looks
again at the two passages a row's labels, header and caption stand in. It
cannot catch the same picture misread the same way twice. An independent
second opinion would need a different model or a different window, the page
image rather than the transcription, and this pass is neither.

An agreement between the two readings never raises the trust level; it is
recorded as a mark and nothing else. A disagreement is treated as a reason,
because two readings of the same passage that do not match is a fact about the
value.

What the pass writes is one flag per reviewed row, appended to `flags`, and one
line per reviewed row in `review.csv` beside the harvest. It adds neither a new
record kind nor a new key on a tuple: the tuple branch of the published schema
stays closed, and the second reading's own content is a curation artifact
rather than evidence.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/topup.py</code></summary>

topup.py: Re-reads the one coordinate a stamp names as moved, instead of the
whole document.

A question is reworded, or an option list gains a class the model can now
choose. The stamp knows exactly which key moved, and a
resume then does the only thing it can: it reports the document stale, and the
next run harvests it again from the first passage. For one axis of one
parameter, that is a full corpus run spent answering a question nothing else
asked.

This module instead takes the coordinate off the rows that carry it, asks it
as the harvest asks it (`surveyed.SurveyedHarvest.sweep`, so there is one
question and one set of numbers), and writes the answer back. It then carries that one stamp
key forward and leaves every other key exactly as it was, so a later run still
sees what it has to redo. Who read is recorded apart from that: the pass enters
the stamp's `producers` list whether or not it earned a key, and each
coordinate it re-read points at its entry (`<axis>_producer`), so a file with
two readings of one coordinate's rows says which is which.

What the module refuses to touch matters more than what it does. A key that
decided which rows exist, which passages were planned, or which model read them
does not name a coordinate: the rows are then not this run's product at all,
and the document is skipped whole rather than half repaired. The frame is
refused for the same reason one level up, because it decides how many passes a
document gets.

A parameter the spec has gained is not a coordinate. Its keys are taken out
of the list before anything is asked (`topup_parameter.explained_keys`), so
they neither block the document nor are written by this pass, and the pass
that appends the parameter answers for them.

The old reading is restored whenever the re-sweep fails to improve on it. No
coordinate is required in either profile, so an emptied one would otherwise
pass verification in silence, with the reading gone and nothing recording the
loss. Unlike `--recheck` and `--remap`, the pass is neither model-free nor
index-free: it needs the database, the index, the embedder, and a served model,
and what it saves is the plan, the row requests, and the frame.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/topup_parameter.py</code></summary>

topup_parameter.py: Appends the rows of a parameter the spec has gained to a
harvest that is already on disk, instead of harvesting the document again.

A parameter added to the spec leaves every stored document without that
parameter's key in its stamp, and the resume can only answer that by reading
the whole document again. What the new parameter needs is smaller: the
document searched for it, one rows request that offers it and nothing else,
and the coordinates of the rows that request produced. The old parameters'
rows, and the coordinate sweeps that took most of the first run, are not
asked again.

The stamp is what says the pass may be taken: the key `parameter/<uri>` is
absent for the new parameter and nothing else moved but what the addition
moves (`addition`). A reworded, renamed or removed parameter, a grown value
list or a moved question is not an addition and the document stays stale as a
whole, as it does for every such change; so does a document whose stored rows
were decided under another derivation of their parameter because of the new
one (`derivation_moved`).

What the pass writes is kept apart from what was there. Every stored line goes
back as the same bytes in the same order, and the new tuples, refusals and one
`parameter_state` line per new parameter follow, with a summary that describes
the file as it now stands. The summary says nothing new about the refusals of
the first pass: they are not revisited, and the pass says so in its log.
Nothing stored ever becomes a `Row`, so no request can touch it.

A pass that did not read the parameter completely writes nothing, neither the
file nor the stamp, and its document counts as failed: an appended half
reading and its state line would be indistinguishable from a finished one, and
the stamp would then vouch for it. The one window the pass has is between the
file and the stamp; a file that already holds the state line of every new
parameter gets its stamp and no request (`applied`).

The checks are the harvest's own, because the rows go through the harvest's
own fold (`runner.fold_answers`): the quote stands in a shown passage, the
answer stands in the quote, and the quote has its minimum length. This module
decides no value and refuses none.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/scratch.py</code></summary>

scratch.py: Where a column of one's own lives, and why its harvest stays there.

A column of one's own is a spec of one parameter that no profile holds,
harvested over a few documents to see what the plans say. Its harvest is
written like every other: a JSONL per document with a stamp beside it, the
anchors, a query cache. A stamp is compared with the spec the run reads, so a
folder that holds the harvests of two specs reads as stale for one of them,
and a forced run of the one overwrites the files of the other. So the folder
is the column's own: a run that takes its spec from a file writes only below
the folder that file lies in, and never into the harvest of a profile.

The folder holds, under these names, what the commands in turn leave there:

    draft.json   `docpipe column` writes it, `docpipe compile examples`
                 proposes its example, `docpipe compile apply` carries the
                 accepted one over
    spec.json    what `compile apply --out` writes once nothing is open
    harvest/     `docpipe extract --spec spec.json`, its stamps and anchors
    values.csv   `docpipe export harvest`, if one asks for the table there

Nothing in the folder is meant for the graph. Nothing here hands it to the
serializer, and no run that reads its spec from a file serializes.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/throttle.py</code></summary>

throttle.py: How many model requests the harvest keeps open, steered by the
server's own queue.

A fixed number of client threads left the server idle: at 140 requests in
flight vLLM reported nothing waiting and 58 percent of its KV cache in use,
so the harvest, not the four GPUs, set the pace. The right number is not a
constant either. It moves with what is being asked (a field request over two
passages is a fraction of a rows request over a table) and with how much of
each prompt the server already holds in its prefix cache.

So the limit is steered while the run goes (additive increase, multiplicative
decrease). Every few seconds the controller reads the server's /metrics:

  up    the KV cache below `limit_kv_grow`, and the client actually using
        the limit it has
  down  the KV cache at `limit_kv_high`, or a preemption

Requests waiting at the server are no reason either way (owner decision
2026-12-12, "Bremse am Speicher"). A request waits whenever the server's step
cannot take its prompt yet, which with long prompts is nearly always: a limit
that fell after two looks with any request waiting, and did not grow while
one waited, held a scenario harvest at 16 requests from 15:00 to
16:30 while the KV cache of its server stood at 22 to 64 percent. A server
that cannot keep up fills its cache and preempts; those are the signs.

The time per output token is not a reason to step down: it grows with every
sequence in the batch while the tokens per second of the whole batch still
rise, and those are what the harvest waits for. The rule `limit_token_time_s`
makes it one for a server shared with interactive users.

Every number here is a rule (`limit_*`), read where it is used and not once
when the module is loaded.

After a step down it holds for a few samples, so the server can drain before
it is pushed again. A server without /metrics gets no limit at all, and one
that stops answering them leaves the limit where it is. The limit decides only
when a request is sent, never what it asks or what is accepted from its answer.

A hosted API shows no queue. What it does say is "not now": a 429, which
closes the endpoint's gate (docpipe/providers/governor.py). The limit of a
hosted run is steered by that alone: it starts at the minimum, grows while
every request is served and the limit is in use, and steps down each time the
API asks to wait.

</details>

<details>
<summary><code>docpipe/extraction/identity.py</code></summary>

identity.py: Which value a harvested row is, and where its passage is now.

A row points at its passage with the database's own ids (`provenance`:
owner_kind, owner_id). Those are counters. Build the chunks of a document
again and every section, table and figure of it gets new ones, and a harvest
that was read from the old ones points at nothing. What does not move is
what the row says: the document and the words it quotes.

    tuple_id    a name for a row made from the document, the quote and the
                value as it was written. It survives a re-chunk, and a
                re-harvest that reads the same thing gives the same name, so
                a label, an export and a provenance record can hold on to it.
    reanchor    the passage of a row found again after the database was
                rebuilt: the one passage of its kind in the document that
                carries the quote. Run as a pass of its own
                (`python -m docpipe.extraction.identity DB HARVEST_DIR`); no
                other pass moves a row's address.

Neither adds a key to a row and neither judges one: a row whose passage is
not found again is left exactly as it is and counted.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/wording.py</code></summary>

wording.py: What the extraction stage says to the model outside its prompts.

The prompts belong to the profile, and so does every sentence the stage
writes itself: why an answer was not taken, what was wrong with a reply
that could not be read, what stands beside an image, how the closed list
names a meaning. These go back to the model in the next request, so they
are in the language of the prompts, and the core does not know which that
is. They stood in the core as German sentences, which nobody saw until a
profile wrote its prompts in another language. The two keys of an entry of
a closed list are the exception: they are keys of the request, English in
every profile.

A profile writes them in `profiles/<name>/prompts/extraction/phrases.json`
(`docpipe/phrases.py`; a table in its `extraction.py` until 2026-11-10). A
profile that extends another one writes only the ones it words differently.
A phrase is a template for `str.format`: the names in braces are filled by
the stage, `!r` shows a value the way the model wrote it, and a brace that
is meant as a brace is doubled.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/contract.py</code></summary>

contract.py: The core's half of the extraction prompts: where its templates
are, which languages they come in and the facts the code fills into them.

A prompt of the extraction stage says what the answer has to look like (the
keys, the quote that stands in a source, the answer that stands in the quote,
"not stated", what to do with a closed list) and it says what the corpus is
(the role, the examples, how its tables are written). The first is the same
for every corpus and was copied into every profile's prompts, with the
sentences drifting apart. It is written in `contract/<language>/<name>.md`,
and a profile's prompt that names it (`template: rows`) holds its own half:
its parts, and its own words for a sentence of the template that fits it
less well. docpipe/prompts.py puts them together.

The language of a prompt is a fact about the profile that owns the parts
file, declared there as `extraction.CONTRACT_LANGUAGE` and not inherited: a
profile that extends another and keeps its parts files gets the language
those are in. A profile with no declaration, or one the core has no templates
for, is refused at load and told which languages there are.

A fact is a value the code decides and a prompt only repeats, so the prompt
and the request agree by construction: the least length of a quote
(`verify.min_quote_chars`, rule `quote_min_chars`), the word for "not stated" (`fields.UNSTATED`),
and the words the closed list is shown in and the key of the frame's list from
the profile's sentences (`prompts/extraction/phrases.json`). No template
carries any of them as a typed number or word.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/preflight.py</code></summary>

preflight.py: A profile, everything a corpus run rests on.

Not a smoke test. Every line here failed at least once in a way that cost a
GPU run or a night: a prompt whose max_tokens was sized for a contract two
versions old, a vocabulary entry that means "I do not know" sitting where a
class belongs, an axis with no question so the field request carried no
rule.

Prints a table and exits non-zero on a hard failure, so it can stand before
a GPU run:

    docpipe preflight                   the profile in effect
    docpipe preflight kwp scenarios     these

It holds for any profile, wherever it lives. What it reads of a profile is
what the run reads: the spec the profile names (`extraction.SPEC_PATH`),
its prompts, the drawing of its graph (`map` of `graph.json`), its
`vocabulary` module where it has one.
The keys of a request and a reply are the stage's and are checked here by
name. A wording the run depends on is the profile's, in the language of its
prompts, so the profile says which passages its prompts have to hold
(`extraction.PROMPT_CHECKS`). The shapes of its graph are the profile's as
well: it says where they are (`extraction.shapes_files`) and which of their
properties it leaves out on purpose (the rule `not_extracted`).

What it checks it derives from the flow and the rules in effect, and holds
no list of its own: the prompts it loads are those of the steps of the
profile's flow (a run writes no anchors, so none is checked), and more can
be named by the rule `preflight_prompts`. What a check does when it finds a
problem is the rule `preflight_severity` (fail, warn or off); the entries
that mean "I do not know" are `shrug_words`.

Two lines only say what they find and never fail: the properties of the
shapes that nobody asks and the definitions of the spec that are not the
pin's.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/replies.py</code></summary>

replies.py: The reply each extraction request asks for, as a JSON schema.

The prompts state these shapes in words. Here they are once more as schemas,
for an API that generates inside one: a hosted model is asked for JSON in no
other way, and a server of one's own can be (LLM_SCHEMA=all).

Nothing here is a check. A schema says which keys a reply can have and what
kind of thing stands under each, as the prompt does. Every key the prompt
leaves optional is optional, a closed list is not turned into an enum, and
what a reply says is verified afterwards exactly as before. Every object
lists its keys in the order its prompt names them (owner decision
2026-11-04): a server that holds a reply to its schema has the model write
them in that order, so a key listed before one already written could no
longer come.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/extraction/flow.py</code></summary>

flow.py: How a document is read, as a drawing of boxes and frames, and the
numbers that bound it, read from a file of the profile.

    <profile folder>/flow.json

Since 2026-11-11 (owner decisions 2026-11-10 evening, "Freie Ablaufgrafik")
the file is the drawing itself, a tree: boxes in their order, frames with
their boxes, an "if" with its ways side by side. The run does exactly what
it says (`engine.Engine`); there is no second order in the code. Each box is
a kind of the library (`blocks.LIBRARY`): what it takes and gives, its
settings, where it has to stand. What a box does with an answer stays code.

    {"numbers": {"piece_lines": 8, ...},
     "flow": [{"id": "document", "box": "document"},
              ...,
              {"id": "values", "each": "value", "order": "names_first",
               "together": true, "steps": [...]},
              {"id": "write", "box": "write"}]}

A box: {"id", "box": kind, "set": {setting: value}, "own": {setting: whole
number}, "rules": {name: value}, "when": condition, "off": true}. "own"
gives a number setting a value of its own ("only here") instead of the
named number. A frame: {"id", "each": what, "which", "when", "together",
"order", "rules", "steps"}, {"id", "round": {"most": n} or {"supply":
true}, "stop": condition, "rules", "steps"}, {"id", "if": [{"when":
condition, "steps"}], "else": steps, "rules"}. Conditions are
`conditions.py`'s.

"rules" gives a rule (`docpipe.rules`) or a number of the flow a value of
its own while the box runs, or while anything in the frame runs (owner
2026-11-11: "alles soll anpassbar sein"): the step's own value, then the
frames' from the inside out, then the setting of the start, then the file.
Only a rule the step reads may be set at it (`Rule.steps`,
`Number.steps`).

The default profile writes the whole file: every number (`NUMBERS`) and the
drawing. A profile that extends it writes the numbers it sets differently,
laid over the default's number by number (`load`), and what it changes in
the drawing it inherits ("changes"), or a drawing of its own, which is then
the whole drawing. Steps that several frames go through stand once, as a
part ("parts"), and each frame names it (owner request 2026-11-19, point C2
of the review of that day; `flowparts.py`):

    {"numbers": {...},
     "flow": [..., {"id": "values", "each": "value", "order": "names_first",
                    "together": true, "part": "value"}, ...],
     "parts": {"value": [{"id": "coordinates", "each": "coordinate", ...},
                         {"id": "values_check", "box": "check_value"}]}}

    {"numbers": {"replies": 5},
     "changes": [{"insert": {"id": "work", "box": "ask", ...},
                  "into": "coordinate_way", "way": 2, "part": "value"}]}

The run reads the drawing with every part drawn in its frames (`Flow.tree`).
A setting of the run wins over the file for the numbers that have one
(`Number.env`), never over a box's own value.

Before a drawing is kept, `problems` says everything the run could not do
with it (owner decisions 2026-11-10, section 11 of the plan): a box where it
cannot stand (a question of a coordinate outside "each coordinate", a find
outside "each piece"), a round that may not end, a frame of coordinates
without a state, a condition that cannot be evaluated where it stands, the
order the run needs (the document first, its pieces before anything shows
them, writing before computing). A file with a problem is refused with it.

Nothing here decides whether a harvest is current. A stamp names, in the
entry of each pass that asked a model, the numbers the pass read with and
the sha256 of the flow's files (`runner.producer`, `Numbers.sha256`), for a
reader, as it names every prompt (owner decision 2026-09-10).

Author: Felix Vossel

</details>

[Back to the index](../README.md)
