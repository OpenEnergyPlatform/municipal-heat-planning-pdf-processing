# 6. Chunking, embedding, indexing

## Purpose

`docpipe.chunking` is Stage 6, the pipeline's last stage. Its `config.py`,
along with `preprocessing/config.py`, `refinement/config.py` and
`visuals/config.py`, imports the shared result filenames from
`docpipe/artifacts.py` rather than redeclaring them; fileprocessing does not
import that module,
writing its `Documents` row directly instead. Everything upstream produces
one JSON per PDF, readable only by that PDF's own further processing step.
This module merges the refined section text from
[refinement](refinement.md) (Stage 4) with the enriched table and figure data
from [visuals](visuals.md) (Stage 5) into one `document.json` per document,
loads it into the shared SQLite corpus database as `Sections`, `Pages`,
`SectionPages`, `Segments`, `Tables` and `Images` rows, and embeds the
pieces of each section, table and figure as typed vectors into one FAISS index. It
runs as `python -m docpipe.chunking` (`docpipe/chunking/__main__.py`).

It runs as three steps, merge, then db, then embed, run in sequence but
independently resumable and invocable through `--step`, plus three
standalone, additive maintenance steps, `enrich-bbox`, `enrich-page-source` and
`enrich-caption`, that backfill one column family on an already built corpus
without touching sections, embeddings or the index (`pipeline.py:178-198`), and a
fourth standalone step, `reembed`, that embeds the whole corpus again into a new
index file and writes the old index not at all and the database only to bring
it to format 2 (`pipeline.py:200`), and a fifth, `sync`, that writes a plan processed again
into the database under the numbers its entries already have and takes the
vectors whose input changed out of the indexes (`pipeline.py:165`).
Skipping this stage leaves a plan processed but absent from the database and
index everything downstream reads.

## Position in the pipeline

The db and embed steps require a `Documents` row
[fileprocessing](fileprocessing.md) has written; this module never creates one
itself (`database.py:5`). Nothing later in the pipeline reads
chunking's output as input to a further processing step: the database and
index are read at query time instead, by [extraction](extraction.md) and the
[inference](inference.md) package.

| | |
|---|---|
| **In** | `sections_refined.json` + `visuals.json` (merge); `document.json` (db, embed); `sections.json` (standalone `enrich-bbox`); `page_transcription_report.json` (standalone `enrich-page-source`); an existing FAISS index file, if present (embed); the index file and every `--also` file, which must exist (sync). |
| **Out** | `document.json` per PDF; `Sections`, `Pages`, `SectionPages`, `Segments`, `Tables`, `Images` rows in the database; `Embeddings` rows and their vectors in the FAISS index file; under sync, rows kept, updated, inserted or deleted under their old numbers, and vectors taken out of the index files (a reembed's record beside a file is marked `complete: false`). |
| **Resumes on** | Merge: `document.json` newer than both its inputs. Db: a document already has `Sections` rows. Embed: an `(embedding_type, section_index, item_id, piece, part)` key already in `Embeddings`; an input whose batch failed has none, so a document with missing vectors is not done. Sync has no resume state: a rerun plans again on the rows as they stand and writes what is still to be written. `--force` clears exactly the step it is passed for. |
| **Needs** | A `Documents` row already written by fileprocessing, to resolve a processed directory (db, embed). One GPU replica per visible device (embed), one replica on the CPU in fp32 where there is none, or with `EMBEDDING_INDEX_BACKEND=api` an embeddings endpoint and no GPU. No other network call. |

## Method

### CLI entry and step selection

`main()` parses argv, resolves `--profile` into default `data_dir`, `db_path`
and `index_path` when omitted, calls `run()`, and exits 1 with a logged
traceback on any uncaught exception and with a logged `Embedding incomplete:`
sentence when the embed step left inputs without a vector (`pipeline.py:511-513`).
It exits 1 with one logged sentence, too, when a step had documents and every
one of them failed (`outcome.check`, owner decision 2026-12-01): the merge
when no document could be merged, the database step when the database has a
row for none of the documents (`update_database` returns whether it took
each), the embed step and the re-embedding when none has a row to hang its
vectors on, after the index (and the record of the re-embedding) is saved,
and the sync when none has a row, before it touches an index; a dry run only
counts. Where only some failed, the step goes on as before.
`run()` dispatches on
`--step`: `sync` merges, then runs the sync, and returns (`pipeline.py:165`); the three `enrich-*` steps and `reembed` return after their own work; otherwise
merge, db and embed run in order, or only the named step (`pipeline.py:209`).

### Merge

For each document directory carrying `sections_refined.json`, found at any
depth under the root through `artifacts.document_dirs` (a directory that holds
the file is a document and is not searched further; two of one name under
different subfolders are refused with both places named), `merge_single` deep
copies its sections and replaces each table or figure dict, matched by id, with
its Stage 5 counterpart wherever that carries a `markdown` or `description`
key, joins each table that stage 5 found to continue the table before it to the
table its run started with (`docpipe.visuals.continuation.join`, owner decision
2026-11-06: its rows are appended, its id, page, crop, bbox and `qa` go into the
table's `parts`, it leaves its section, and its own transcription stays in
`visuals.json`; the log counts the joined parts; a plan already in the
database gets its joined tables through `--step sync`, which keeps every
entry's number, or through a db step with `--force`, which deletes and
reinserts every plan under the root, so a root holding only that plan's
directory keeps it to that plan), writing the result to `document.json` through a `.part` file and
`os.replace` so a killed write leaves no truncated file for the cache to
accept (`merge.py:71`). It also writes the tables and figures that have no
content into `document.json` as `"holes"` (`docpipe.visuals.holes`; owner request
2026-11-19), so that the database, the index and the harvest know the document
is not whole. `merge_batch` runs this over every candidate and
reports one success or failure per directory (`merge.py:160`). A
directory that carries `sections.json` and no `sections_refined.json` is
not a candidate, and the batch names up to twenty of them in one warning,
since an unfinished refinement leaves a document exactly there and the
database would otherwise just lack it (`merge.py:168-177`). The db step, the
embed step and the three `enrich-*` backfills list their directories the same
way, by the file each of them needs. A document below a subfolder therefore
reaches stages 4 to 6, but extraction and the chat still look for its crops at
`<processed root>/<document name>/images/`, so such a document shows and
attaches no crops there.

### A sentence of context before each table and figure

With the rule `context_sentence` on (off in the core's defaults, on in the kwp and
scenarios profiles; owner decision 2026-11-17, from the literature on contextual
retrieval: a sentence of context for each piece was the one extension with a
steady gain on number questions) the chat model is asked once for each table and
figure, after the merge, for one sentence that says what it is about, in which
unit, for which area, scenario and years, as far as its caption, its head and
the heading of its section say it (`docpipe/chunking/context.py`, prompt
`visuals/context_sentence`; the sentence for a piece the model gave no context
sentence is the prompt `visuals/context_sentence_empty`). The request shows the kind, the section heading, the
caption and the whole text, the table's markdown or the figure's description. A
request over the window of the chat model is asked in parts, each with the caption,
the heading and the table's head, every row in exactly one part. The embedding
inputs of the table or figure, both the text vector and the text that goes with the
picture, begin with that sentence on a line of its own
(`chunking.build_embedding_inputs`); where a table was asked in parts, a piece
begins with the sentence of the part that holds its rows. A stage that embeds
without the rule on reads none. `DOC_PARALLEL` documents are asked side by
side, the largest first, and their requests share the places of the chat
model as Stage 4's do (`docpipe.inflight`); before 2026-12-01 one document was
asked at a time, and the next waited for the slowest request of the one
before.

The sentences are kept beside the document's results in
`results/context_sentences.json`, each under a hash of exactly what the request
showed and of the prompt, so one is asked again only when the caption, the text,
the heading or the prompt changed. The file holds `{"sentences": {key: sentence},
"parts": {key of the whole: [[first line, last line, key of the part], ...]}}`. The database holds the sentence a table's or figure's vectors were
embedded with in the column `context_sentence` of `Tables` and `Images` (NULL for
none; `_ensure_context_sentence_column` adds it to a database that predates it).
`--step sync` compares that column with the sentence kept, so a changed sentence
is a changed entry and only its vectors are embedded again; the first run with the
rule on is thus a request for each table and figure and a new embedding of all of
their vectors. An answer that is not one JSON object with the key `sentence` is
asked again with its cause named, is never embedded, and leaves the table or
figure with its text as it was, to be asked again by the next run; nothing is
repaired. A table or figure whose carried lines (title, head, foot
lines) leave no room beside one row, or that has only carried lines and they do not
fit, is named in the log at error level, left without a sentence and counted as
`too_long`; the run goes on. The run counts requests (asked, answered, dropped)
and tables and figures (kept, too long).

### The entries of the index: pieces

An entry of the index is a piece the harvest reads, not a whole section, table or
figure (`docpipe/chunking/pieces.py`; owner decision 2026-11-17: nothing is cut,
what does not fit is split and keeps its assignment). The text is cut into numbered
lines as the harvest cuts it, and a piece holds up to `piece_lines` of them (a
number of the flow, 8):

- a section's piece is its heading and up to `piece_lines` sentences;
- a table's piece is its title, its head, all its foot lines, the parent rows of
  its rows (indented rows and group rows) and up to `piece_lines` own rows;
- a figure's piece is its caption and up to `piece_lines` sentences of its
  description.

The context sentence stands before a table or figure piece. A piece over the
embedder's window is split into parts (`docpipe/window.py`: at lines, then
sentences, then words), each part carrying the piece's title, head or heading, so
every word stands in exactly one part. A piece whose carried lines leave no room
for one word of its own, or that has no own lines and carried lines that do not
fit, is named (`TooLong`) and not embedded, never cut. An embedder that takes text
only never gets a piece with a picture: those inputs are dropped with a warning
before the window fit, in `prepare` and in `create_embeddings`
(`embedding.without_pictures`). The window comes from the
embedder's server (`max_model_len` of `/v1/models`), or for the local model from
`max_length`. The local model counts the frame (the tokens of an input with no
text) from the chat template of one conversation. A text counts as fitting when
its UTF-8 bytes fit, and only a text whose bytes do not fit is counted by
`/tokenize`; a text the server could not count (logged) is bounded by its
bytes. A window or tokenizer the server did not give is not kept as unknown:
it is asked again after `window.ASK_AGAIN_S` (60 s). The rule `table_foot_lines`
(a switch) makes every piece of a table carry every foot line. Each vector knows its piece, part, page and first and last
line (the table `Embeddings`, below).

### Database insertion

When `--force` covers both the db and embed steps, `run()` first snapshots
every candidate's current FAISS ids through `get_document_faiss_ids`, before
the forced delete below removes the `Embeddings` rows that would otherwise name
them (`pipeline.py:224-229`; `database.py:870`). `update_database` then resolves
each directory to a `Documents.id`, skips it if `Sections` rows already exist
and `--force` is unset, or under `--force` deletes and reinserts, then
`_insert_sections` creates each `Pages` row via the get-or-create helper
`_page_id` (`execute()`/`SELECT` per distinct page number, cached in a dict
built once per document and shared across all its sections, `database.py:474`)
and bulk inserts `SectionPages`, `Segments`, `Tables` and `Images`,
one `executemany` each: four per section, not five (`database.py:329`,
`393`). `enrich_page_source` and `enrich_caption` then run automatically, and
`note_holes` writes each document's `holes` from its `document.json` into
`Documents.holes` (a JSON list, `[]` for none; the row stays as it is where the
file has none; the sync calls it too). `note_covers` writes the pages stage 4
set aside as put in front of the publication (`cover` in `document.json`) as
rows of `Covers`, each with its heading, text and page, in their order; a
document whose covers stand as they were keeps their rows and numbers, one
whose covers changed gets them anew (owner decision 2026-12-14). They are no
sections: nothing embeds, searches or reads them for values. The sync calls it
too, and both make sure first that the database has the table
(`ensure_format`).

### Sync: changed entries only

`--step sync` is for a plan whose tables were transcribed again (table
continuations joined) or whose sections were refined again. Such a plan used to
go back in with `--force`, which deleted and re-inserted every entry under new
numbers and embedded all its vectors again, so a harvest, its found places and
a second index built under the database's ids no longer fitted it. Under the
owner decision of 2026-11-07 ("Nur Geändertes neu") every entry keeps its number
and only an entry whose embedding input changed is embedded again
(`docpipe/chunking/sync.py`).

`run()` merges first (`--force` applies to that merge), then `run_sync` plans
each document under the root against the rows it has in the database. A
directory with no `Documents` row is counted as unregistered and left alone. The
rules:

- A section keeps its row where the new document has a section with the same
  title and text, in order (`difflib` alignment, `align`). In a changed stretch
  the new sections take the old rows of that stretch in order; the rest are new
  or gone.
- A table or a figure keeps its row by block id, in order where one id stands
  more than once, and moves with it to the section it now stands in (`pair`). A
  table part the merge joined to its start has no entry any more and its row is
  gone.
- A vector stays only where its input is unchanged, piece by piece: the text
  and picture that `build_embedding_inputs` makes of each piece of the entry,
  from the database before and from the document now, each with the caption
  the database holds, resolved once (`captions.resolve_title`, or the resolver
  the sync is given). Every other `Embeddings` row is deleted and its id taken
  out of the index and of every `--also` file.
- A kept vector takes the assignment of its piece now. Its piece kept its text
  and picture, but may stand elsewhere: each part's own lines move as the
  piece's first line moved, and its page is the page of its first line now
  (`Plan.moved`, written as an `UPDATE` of page, first line and last line).
  Nothing is embedded again for a move.

Before it plans, a sync brings the database to format 2 (`ensure_format`),
except in a dry run, which writes nothing.

The indexes are written first, atomically through a `.part` file, and the
database after, document by document, one commit each. A run that dies between
the two leaves rows whose vector is gone, which the embed step drops and embeds
again; a second run finds the changes still to be written and writes them.
`--dry-run` skips the merge, writes nothing, and logs one sentence counting
same, changed, new and gone sections, tables and figures, vectors kept, and
vectors to embed again or gone.

A sync only takes vectors out. The vectors of whole owners (`piece` NULL, from
before pieces) go out of the database and the index too, and the embed step
embeds the pieces anew. The order after it is sync, then the embed step,
which embeds each input that has no `Embeddings` row into `index_path`, then
`--step reembed` on each `--also` file, which fills the ids that file lacks (a
record marked `complete: false` is continued). Every unchanged entry keeps its
number and its vector through all three.

### Caption and page-source backfill

`enrich_page_source` reads each directory's `page_transcription_report.json`
and writes `Documents.page_text_transcribed`, the count of pages a model read
because the PDF had no text layer, skipping an already-marked document unless
forced (`database.py:167`). `enrich_caption` runs the shared rule
`docpipe.captions.resolve_title` over each unmarked table or image's caption,
section content and block id, recording the outcome in `caption_source`
(`database.py:222`; rule at `captions.py:42`).

### Embed: index load and reconciliation

`load_or_create_index` opens the FAISS file or creates a new
`IndexIDMap(IndexFlatIP)` (`embedding.py:78`); `index_ids` reads every id it
holds (`embedding.py:99`); `drop_embeddings_missing_from_index` deletes any
`Embeddings` row whose `faiss_id` is absent from that set; `next_id` becomes
the maximum of the index's count, the database's high-water mark, and one past
the largest held id (`pipeline.py:269-270`; `database.py:932`). The step then takes
the vectors of whole owners (`piece` NULL) out of the index, saves the index file,
and only then deletes their `Embeddings` rows: the index first and the database
after, as sync does, so a run killed between the two leaves no vector without a
row to name it. The step also brings a database of format 1 to format 2
(`ensure_format`) before it reads it. `load_embedder`
then builds the embedder, and `note_embedding` in `pipeline.py` records its
model, dimension, backend and window in the database's `Meta` table (see
[store](store.md)). An index that already holds vectors of another model is not
continued with this one: vectors of two models do not compare. The run stops
before it writes a vector, ends 1 with one error line naming both models and no
traceback, and a second line that says the ways out: set `EMBEDDING_MODEL` to
the recorded model, run without `--step` and with `--force`, which embeds the
whole corpus with the new one, or set `EMBEDDING_ALLOW_MIXED_INDEX=1`, which
allows the mixture on purpose, records the other model beside the first
(`embedding/also`) and logs a warning. An index that holds no vectors may
change its model. An index with vectors and no recorded model, built before the
model was recorded, cannot be checked: the configured model is recorded as its
builder, and the log line says nothing proved the vectors to be its. The
default run with `--force` is not stopped, because its database step has
dropped the vectors first; `--step embed --force` over a mixed index is
stopped, since the check runs before the eviction. The embedder has been loaded
by then, so a stopped run still takes the model onto the GPU once, and rows
whose vector is missing from the index were reconciled before the check. No
vector or `Meta` row is written.
`load_embedder` reads `EMBEDDING_INDEX_BACKEND` (`index_backend()` in
`embedding.py`). With `local`, the default, it imports
`qwen3_vl_embedding.MultiGPUEmbedder` and loads the model data-parallel on
every visible GPU in bf16, or on the CPU in fp32 where there is none
(`qwen3_vl_embedding.dtype_for`: a CPU without bf16 instructions embedded
about 11 tokens per second in bf16). With `api` it returns an `ApiIndexEmbedder`, which
wraps `docpipe.embedding.api.ApiEmbedder` (see [embedding](embedding.md)) and
needs no GPU; `load_embedder` returns before it imports torch or the model
module. The query side's `EMBEDDING_BACKEND` is a separate setting and changes
nothing here.

### Prepare and flush loop

`candidates` are the document directories carrying `document.json`, at any
depth. `prepared_ahead` streams
them through `prepare()` in a `ThreadPoolExecutor` bounded to
`EMBED_PREPARE_WORKERS` threads, keeping at most `EMBED_PREPARE_AHEAD`
documents' work in flight (`pipeline.py:115`). `prepare()` resolves the document
id and fits `build_embedding_inputs`' output to the embedder's window (`fit_inputs`) and
filters it against `get_existing_embeddings`; an unresolved document contributes nothing and is
named in one warning at the run's end (`pipeline.py:325-330`, `396`). At
`EMBED_FLUSH_ITEMS` pending items, `create_embeddings` runs and the index saves
past `EMBED_SAVE_VECTORS` growth; a final flush and save close the run
(`pipeline.py:359-389`, `406`). `save_index` writes the whole file under
`<name>.part` and renames it over the index, so a job killed mid-save leaves
the last saved index for the resume to load, not a truncated file. One `Unembedded` tally runs through every
flush, and `embedded` counts the vectors actually created, not the inputs
handed over. Each prepare thread reuses one connection across calls:
`_worker_connection` caches it per thread for `document_id()` and
`get_existing_embeddings()`, replacing it only when a different `db_path` is
requested (`database.py:114`). Every connection, opened by `connect()`, sets
`PRAGMA busy_timeout = 30000`, raised from SQLite's five-second default so a
reader waits out a batch write on a half-gigabyte database over shared
storage instead of failing (`database.py:98`).

### Create embeddings

One flush splits its inputs into a text-only group and an image-bearing (VL)
group, sorts each by text length so a batch pads to its own spread, batches at
`EMBEDDING_BATCH_SIZE`, calls the embedder's `process()`, adds vectors to the
index under newly allocated contiguous ids, and writes the matching
`Embeddings` rows, grouped per document, through one shared `EmbeddingWriter`
(`embedding.py:198`). An embedder whose every item is a request of its own
(`one_by_one`: the messages form) is not asked batch by batch: one stream over
the whole group keeps `EMBEDDING_BATCH_SIZE` requests open and sends the next
the moment one is answered, while the batch before is written
(`answered_batches`, `docpipe.inflight.each`). The batches are still written
as before, the same rows and the same vectors under the same ids. Before
2026-12-01 each batch of 32 was waited for whole, its slowest request
holding the next 32, and the server of the scenario rebuild stood at 0
running requests most of the time. An item the embedder refuses costs only itself: it goes to the missed list below. An embedder that sets `text_only` never sees the
image-bearing group: those inputs are dropped with one warning that counts them
and get no `Embeddings` row (`without_pictures`, also run in `prepare` before the
window fit, so no picture is measured against such an embedder's window). `ApiIndexEmbedder` takes `text_only` from the
`ApiEmbedder` it wraps (`embedding.py:155`), and that is true only in the
OpenAI form of `EMBEDDING_API_FORMAT`, which has no place for a picture; an
index built through it holds the text vectors of a corpus only. In the
messages form, the chat a vLLM server takes, `text_only` is false and every
input is embedded, a figure with its picture. An
`ApiIndexEmbedder` scales each vector it returns to length one, as the local
model's are, because the index is an inner-product index.

### Reembed: the same ids, a new index file

`--step reembed` embeds every item the database maps again, with the configured
embedder, because a vector compares only with vectors of the same model and the
same implementation of it, and a move to a vLLM server (the messages form of
[embedding](embedding.md)) changes all of them. `run()` hands it over before
the merge, db and embed steps are considered (`pipeline.py:200`;
`run_reembed` in `docpipe/chunking/reembed.py`). `index_path` names a NEW file.
Each item's vector goes into it under the FAISS id the database already gives
that item, read per document by `embedding_ids` (`database.py:845`),
so the `Embeddings` rows stay as they are. The old index file is not written.
The database is written only to bring a database of format 1 to format 2 (its
`Embeddings` table, `ensure_format`); nothing else in it changes. A run moves to
the new file by its path.

Beside the new file a record `<index>.json` says what made it: model, backend,
form, dimension, vectors, whether it is complete, and the counts. An existing
file without that record is an index some run reads, and `check_target` refuses
it before anything is written; a file with the record is continued, and the
ids it already holds are skipped. An embedder with `text_only` is refused
before anything is written too, since the new index would lack every table and
figure image the old one holds.

What cannot be embedded again is counted by embedding type and never filled
in: ids the database maps whose item the processed output no longer builds
(`no_input`), items the output builds that have no id (`no_id`, which the embed
step, the one that hands out ids, embeds), and inputs that fail alone after
their batch failed (`missed`). The inputs go out as the embed step sends them
(`embedding.answered_batches`, `inflight.batches`): where each is a request of
its own (the messages form), as one stream that keeps a batch's worth open, so
the server never waits for the slowest of a batch. An input the embedder could
not serve, in the stream or in its batch, is tried again on its own; only that
input is sent again, not the others of its batch. When any input is missed,
the run saves the index and the record with `complete` false and ends with
`IncompleteIndex`, and a rerun embeds exactly those. Where no document under
the root has a `Documents` row, the run saves the index and its record too,
and then ends with exit 1 (`outcome.check`, owner decision 2026-12-01).

### Standalone bbox backfill

`enrich_bbox` reads a re-run Stage 3 `sections.json`, builds a lookup from
block id and from (page, normalised text) to a bbox, and updates matching
`Segments`, `Tables` and `Images` rows, by default only where `bbox` is unset,
without touching embeddings, content or the index (`database.py:664`).

## Data model

`document.json` has the same shape as `sections_refined.json`: a list of
sections, each with a title, content, page numbers, segments, tables and
figures, with every table or figure dict swapped for its `visuals.json`
counterpart wherever one carries enriched content (`merge.py:5`). The merged
file also carries `holes`, a list of `{id, kind, page, why}` for each table or
figure without content.

`EmbeddingInput` (`chunking.py:38`) is one vector's input: `embedding_type`,
`pdf_name`, `section_index`, `item_id` (a table or figure block id, or `None`
for a section-level input), `text`, `image` (set only for a VL input whose
crop exists on disk), and its place: `piece`, `part`, `page`, `first_line`,
`last_line`.

The six tables below live in the shared core schema (see [store](store.md)):

| DB table | Holds | Written from | Key constraint |
|---|---|---|---|
| `Pages` | One row per page. | `_page_id`, get-or-create, cached per document. | `UNIQUE(document, page_number)` |
| `Sections` | One retrieval chunk: title, content, primary page number. | One `INSERT` per section, in list order. | `UNIQUE(document, section_number)` |
| `SectionPages` | The distinct pages a section spans. | One `executemany` per section. | `PRIMARY KEY(section, page)` |
| `Segments` | Ordered, page-tagged text/table/figure pieces of a section. | One `executemany` per section. | `UNIQUE(section, ordinal)` |
| `Tables` / `Images` | One row per table or figure: caption, markdown or description, bbox, the sentence of context its vectors were embedded with (`context_sentence`, NULL for none); for a table also the result of stage 5's check of its transcription (`qa`). | One `executemany` per section. | none beyond the primary key |
| `Embeddings` | One row per stored vector (format 2): `faiss_id`, `embedding_type`, `owner_kind`, `owner_id`, and its place, `piece`, `part`, `page`, `first_line`, `last_line`. A format-1 database is migrated with every vector it held (`piece` NULL). | `EmbeddingWriter.write`, per flush. | `UNIQUE(owner_kind, owner_id, embedding_type, piece, part)` |

`Segments`, `Tables` and `Images` each carry `bbox`: a JSON array of one or
more `[x0, y0, x1, y1]` rectangles in PDF points, top-left origin, `NULL` when
unknown, set at insertion when the merged JSON carries geometry and backfilled
additively by `enrich-bbox` (`docpipe/store/schema.sql:85`). `Tables` and
`Images` also carry `caption_source`: `stage` when the stored caption was kept,
`section_text` when `enrich_caption` replaced it (`schema.sql:102`). `Tables` also
carries `qa`, the JSON `{passed, coverage, coverage_assessed, duplication,
has_rows}` that stage 5 measured of the transcription it kept
(`_qa_json`), and `NULL` where nothing was measured, which reads as not checked
and not as passed: a table of an older run, one the model answered only in plain
text and one it never read. The column is added to an older database by
`_ensure_table_qa_column`, which `update_database` calls like the `bbox`
retrofit, and it is filled only when a document is inserted again. A document
already in the database is skipped by the db step, so an existing database gets
its values through `--step sync`, which keeps the `Tables` ids that a harvest
and its decisions name a table by, or through a forced re-chunk, which renews
them. `scripts/table_numbers_in_pdf.py` recomputes the check from the stored
transcription without writing the database. A table whose stage 5 run failed the check in an
older `visuals.json` carries `qa_warning` there but no `qa`, so its column stays
`NULL`.

The FAISS index is one `IndexIDMap` wrapping an `IndexFlatIP` of dimension
`EMBEDDING_DIM`, holding all six embedding types together, keyed by
database-allocated ids rather than insertion position (`embedding.py:78`).
`get_existing_embeddings` returns a document's embedded items as
`(embedding_type, section_index, item_id_or_None)` tuples (`database.py:743`);
a flush's writeback records `(embedding_type, section_index, item_id,
faiss_id)` tuples per document (`database.py:1100`).

## Configuration

| Name | Kind | Default | Effect | Where read |
|---|---|---|---|---|
| `EMBEDDING_MODEL` | env var | `Qwen/Qwen3-VL-Embedding-8B` | model `load_embedder` loads, or the endpoint is asked for under `EMBEDDING_INDEX_BACKEND=api`, for every vector this run produces | `docpipe/embedding/config.py:21`, re-exported at `chunking/config.py:17` |
| `EMBEDDING_DIM` | env var | `4096` | vector dimension of a new FAISS index | `embedding/config.py:22`; `chunking/config.py:17` |
| `EMBEDDING_MAX_TOKEN_LENGTH` (as `MAX_TOKEN_LENGTH`) | env var | `16384` | the window of the local embedder where no server reports one; the local embedder runs with truncation off and raises `TooLongInput` | `embedding/config.py:23`; `chunking/config.py:19` |
| `EMBEDDING_ALLOW_MIXED_INDEX` | env var / `embedding.allow_mixed_index` | `0` | `0` stops an append to an index of another embedding model before any vector is written (exit 1, one error line); a value other than `0` allows the mixture and records both models | `docpipe/chunking/config.py`, declared in `docpipe/settings.py` (stage `chunk`) |
| `EMBEDDING_INDEX_BACKEND` | env var | `local` | what builds the index: `local` makes `load_embedder` return a `MultiGPUEmbedder` on the visible GPUs; `api` makes it return an `ApiIndexEmbedder` over `docpipe.embedding.api.ApiEmbedder`, which needs an `EMBEDDING_BASE_URL` (or a hosted `EMBEDDING_PROVIDER`) and no GPU, and in the default OpenAI form of `EMBEDDING_API_FORMAT` takes text only and so leaves inputs that carry a picture out (the messages form embeds them); recorded in `Meta` as `embedding/backend` | `index_backend()` in `chunking/embedding.py`; declared in `docpipe/settings.py` |
| `EMBEDDING_BACKEND` | env var | `local` | picks the query-time embedder in `docpipe.embedding`; `load_embedder` here does not read it, `EMBEDDING_INDEX_BACKEND` decides what builds the index | `embedding/config.py:19` |
| `EMBEDDING_BATCH_SIZE` | code constant | `32` | items per model batch in `create_embeddings`; a same-named, env-driven constant in `embedding/config.py` (default `8`) is not read here, except by `ApiEmbedder` under the api backend, which splits each batch into requests of that size | `chunking/config.py:32` |
| `EMBED_PREPARE_WORKERS` | code constant | `8` | threads reading merged JSON and querying the DB while the GPUs work | `chunking/config.py:38`; `pipeline.py:359` |
| `EMBED_PREPARE_AHEAD` | code constant | `32` | documents' prepared input allowed to sit unconsumed | `chunking/config.py:45`; `pipeline.py:115` |
| `EMBED_FLUSH_ITEMS` | code constant | `4096` | pending-item threshold for one `create_embeddings` call; checked only after a document's inputs are appended, so a flush can exceed it | `chunking/config.py:50`; `pipeline.py:367` |
| `EMBED_SAVE_VECTORS` | code constant | `50000` | vectors added since the last save before the index file rewrites mid-run; the run's end saves once more | `chunking/config.py:57`; `pipeline.py:375`, `406` |
| `FAISS_INDEX_FILE` | code constant | `faiss_index.bin` | declared but unread elsewhere; the real filename comes from the CLI argument or `Profile.index_path`, hardcoding the same literal separately | `chunking/config.py:59`; `docpipe/profile.py:324` |
| `--step` | CLI flag | none (merge, db, embed) | restrict the run to one of `merge`, `db`, `embed`, `enrich-bbox`, `enrich-page-source`, `enrich-caption`, `reembed` (writes `index_path` as a new file, see Reembed), `sync` (see Sync) | `pipeline.py:438-462` |
| `--also` | CLI flag, repeatable | none | with `--step sync`: a further index built under the database's ids, such as a reembed's file, to take the same vectors out of; each must exist | `pipeline.py:463` |
| `--dry-run` | CLI flag | off | with `--step sync`: count what would change, without merging and without writing | `pipeline.py:467` |
| `--force` | CLI flag | off | merge: ignore the cache. db: delete and reinsert. embed: evict old vectors instead of skipping. enrich-*: re-derive already-answered rows. | `pipeline.py:471`; used throughout |
| `--profile` / `DOCPIPE_PROFILE` | CLI flag / env var | none / unset | supplies default `data_dir`, `db_path`, `index_path` when a positional argument is omitted | `profile.py:314-324`, `417`; `pipeline.py:470`, `490-495` |
| `--log-level` | CLI flag | `INFO` | logging level for the run | `pipeline.py:472-475`, `484-488` |
| `data_dir`, `db_path`, `index_path` | positional args | none (fall back to the profile's paths) | processed root, database path, index path | `pipeline.py:431-437`, `493-495` |

## Failure modes

Invalid JSON, or any other exception, in `merge_single` is caught by
`merge_batch`, logged, recorded as a failure for that directory, and the
batch continues (`merge.py:197`). A missing `visuals.json`
is not an error: the merge proceeds without enrichment and logs a warning
(`merge.py:106`). A failed atomic write of `document.json` deletes its `.part`
file and re-raises, leaving the previous cached file untouched
(`merge.py:136`). An `OSError` while stat-ing a directory during the cache
probe reads as uncached rather than propagating, so one bad entry does not
abort the batch (`merge.py:49`). A document with `sections.json` and no
`sections_refined.json` is left out of the merge, and so out of the database,
with one warning that names it and says to run the refinement
(`merge.py:168-177`).

The sync raises `FileNotFoundError` before it plans anything when the index file
or an `--also` file does not exist, and the stage ends 1 with the fatal error
logged. `--also` and `--dry-run` are accepted with any step but read only by
`sync`. A directory with no `Documents` row is left out of a sync and counted as
unregistered, not raised as an error; where no directory has one, the sync
ends with exit 1 before it writes an index (`outcome.check`). A sync killed after the indexes are
written and before every document is committed leaves `Embeddings` rows whose
vector is gone; the embed step drops them at its start and embeds the items
again, and a rerun of the sync writes the remaining documents. Taking vectors
out of an `--also` file marks its record incomplete, so a reembed of that file
is needed before it serves again.

A directory whose `Documents` row cannot be resolved during the db step is
skipped with a warning (`database.py:592-598`); reached during the embed step, it
contributes no inputs and is named in one end-of-run warning, so no GPU time
is spent on unownable vectors (`pipeline.py:325-330`, `396`). `enrich_bbox` and
`enrich_page_source` instead `continue` silently on the same case
(`database.py:689-690`, `207-208`), and `enrich_bbox` reads `sections.json` with a
plain `open()`/`json.load()`, no per-directory `try`/`except`
(`database.py:692-693`): a malformed file aborts the whole run rather than being
skipped for one document.

Listing a crop directory raises for anything but a missing directory: only
`FileNotFoundError` and `NotADirectoryError` read as "no crops", so an I/O or
permission error surfaces instead of silently dropping every VL input
(`chunking.py:49`). A table or figure with no (or empty) `path` is skipped with
a warning naming its id, rather than resolving to the containing directory
itself and embedding that (`chunking.py:179`, `209`). A piece that does not fit the window even in parts (`TooLong`) is named and
left out, never cut.

A model batch that raises inside `create_embeddings` is logged with its item
range, and its inputs are collected in an `Unembedded` tally by embedding type
and by document: nothing in the batch reaches the index or database, and the
other batches are finished. The stage then saves the index with the vectors
that were made and ends 1 with `Embedding incomplete: N input(s) of M
document(s) have no vector (type=n, ...); a rerun embeds them`
(`IncompleteIndex`, `embedding.py:273-278`; `pipeline.py:410-411`). Since no
`Embeddings` row was written for those inputs, the next run picks up exactly
them. The log line `Embedded %d new item(s) across %d/%d docs that had open
items; %d item(s) failed` says how many, and `Embedding complete` is logged
only for a whole index. `create_embeddings` called without a tally raises
`IncompleteIndex` itself once every batch has been tried. Inputs that an
embedder with `text_only` leaves out on purpose, the image-bearing ones, are
not failures, so an index built through the api in the OpenAI form still ends 0. Two cases are
not covered: a batch whose embedder returns fewer vectors than inputs is not
collected, it raises `IndexError` at the database write, after the vectors are
in the index, and the stage ends non-zero without saving; and the embed step
needs `faiss` at its start, the lazy import freeing only the import of the
package and of `create_embeddings`. A
record whose owner row cannot be resolved in `EmbeddingWriter.write` is skipped
and counted, though its vector is already indexed, and logged with per-type
counts (`database.py:1087-1097`); that is a warning and the stage still ends 0, and
since the record has no `Embeddings` row a rerun embeds it again and adds
another orphan vector. Writing for a `pdf_name` with no `Documents` row at
all writes nothing and logs an error naming the orphaned vector count
(`database.py:1035-1047`).

An `Embeddings` row whose `faiss_id` is absent from the loaded index, left by a
crash between a batch's write and the next index save, is dropped at the start
of every embed run and logged, so the item is redone (`database.py:898`). An
empty known-ids set is refused as a reconciliation base rather than read as
"nothing is embedded", since that would delete every `Embeddings` row
(`database.py:912-916`).

Unresolved `data_dir`, `db_path` or `index_path`, with no `--profile` given,
raises `SystemExit` naming the missing argument, before `run()` is called
(`pipeline.py:496-498`).

## Measured behaviour

Reading a merged `document.json` and querying the database cost 6.6 seconds per
document in the last full run, 91 of 184 minutes with every GPU idle, since
all 800 documents were prepared before the first batch embedded
(`pipeline.py:315-319`). That run's unbounded queue held roughly a million
`EmbeddingInput` records for 1078 plans, traced to an out-of-memory kill at 194
GB peak resident memory, the reason `EMBED_PREPARE_AHEAD` exists
(`chunking/config.py:40`).

A million 4096-dimensional vectors is roughly a 16 GB file; saving it once per
`EMBED_FLUSH_ITEMS` chunk cost roughly 244 full rewrites over one build, every
one GPU-idle (`chunking/config.py:52`). The threshold is checked only after a
document's inputs are appended, so it can be exceeded: forty documents of a
thousand items each flush in chunks of 5000, not 4096.

Two directories with no `Documents` row once put 1096 orphaned vectors into
the index, before the check that skips an unresolved directory existed
(`pipeline.py:325-331`; `database.py:1037`).

Over one plan (Kassel), 15 of 89 tables were captioned with a rounding-footnote
sentence instead of their real title (`docpipe/captions.py:8`); across its
twelve titled target tables, 240 of 379 value tuples carried a year read off
another table's caption, and 88 of Kassel's 100 contested value identities were
exactly that (`captions.py:85`). Over the corpus's three plans with no text
layer, 23 of 169 tables resolved a title this way (`captions.py:116`).

Eleven plans have no PDF text layer, their pages rendered and transcribed by
a model instead; preprocessing through embedding runs unchanged, not
distinguishing the two kinds of plan (`database.py:171`; `schema.sql:31`).

`Sections` holds on the order of 134,000 rows, far more `Segments` beneath
them, why children go out one `executemany` per statement, not one `execute`
per row. The corpus holds on the order of
85,000 crops, why `build_embedding_inputs` lists each directory once rather
than checking every path (`chunking.py:131`).

A plain `JOIN` instead of `CROSS JOIN` drives SQLite from the whole
`Embeddings` table on `owner_kind` alone, rescanning that partition per
document: 338 versus 1.1 milliseconds per document at corpus scale
(`database.py:47`).

Pulling a placeholder's referenced content directly into a section's embedding
text once made up 46% of the section-text corpus, before this changed to
substitute only the item's caption (`chunking.py:100`).

## Modules

`__init__.py` carries the package docstring and re-exports `run` for library
callers. `__main__.py` binds a `--profile` from the command line into
`DOCPIPE_PROFILE`, then imports `pipeline` and calls `pipeline.main()`,
enabling `python -m docpipe.chunking`.

`config.py` holds the module's constants: `EMBEDDING_MODEL`, `EMBEDDING_DIM`
and `MAX_TOKEN_LENGTH` re-exported from `docpipe/embedding/config.py`, plus
`EMBEDDING_BATCH_SIZE`, the `EMBED_*` tuning
constants, `FAISS_INDEX_FILE`, and the six embedding-type strings, imported by
every other module here; the embedding-model wrappers declare their own
constants instead.

`models.py` holds `MergeStats`, used only by `merge.py`.

`merge.py` implements the merge step, `merge_single` and `merge_batch`,
combining Stage 4 and Stage 5 output into `document.json` with an mtime cache.
Called by `pipeline.run()`.

`sync.py` implements `--step sync`: `align` and `pair` match sections and
entries to old rows, `plan_document` plans one document (what to drop, and what
moved) and `apply_plan` writes it, `drop_from_index` takes ids out of an index file, and `run_sync` runs them
over every document. It reuses the per-section insert helpers of `database.py`
(`section_content`, `table_values`, `image_values`, `page_rows`, `segment_rows`,
`insert_provenance`), which the db step uses too, and `build_embedding_inputs`
with `log_counts` off. Called by `pipeline.run()`.

`database.py` is all SQLite access: section, table and image insertion, the
three `enrich-*` backfills, embedding-id bookkeeping (`EmbeddingWriter`,
`get_existing_embeddings`, `next_faiss_id`,
`drop_embeddings_missing_from_index`), and the bbox backfill. Called by
`pipeline.py` and by `embedding.py` through `EmbeddingWriter`. Its docstring's claim that no schema copy is
checked in is stale: `docpipe/store/schema.sql` is a checked-in, code-applied
schema declaring `bbox`, `page_text_transcribed` and `caption_source`.

`chunking.py` builds one document's `EmbeddingInput` records: section, title,
table and figure inputs in text and VL form, replacing placeholders with
captions and fitting each to the embedder's window (`fit_inputs`). `pieces.py`
cuts a section, table or figure into the harvest's pieces and splits one that does
not fit into parts; `docpipe/window.py` holds the window and the split. Called by `pipeline.py`'s
`prepare()`.

`embedding.py` is the embed step: FAISS lifecycle (`load_or_create_index`,
`index_ids`, `save_index`, `remove_ids_from_index`, each importing `faiss` where
it uses it), `index_backend` and
`load_embedder` with the `ApiIndexEmbedder` it returns for the api backend, and
`create_embeddings`, which batches, embeds, allocates ids and writes the
database back for one flush, and `IncompleteIndex` and `Unembedded` for the
inputs a failed batch leaves without a vector. Called by `pipeline.py`.

`qwen3_vl_embedding.py` is the embedding model wrapper: `Qwen3VLForEmbedding`
(hidden-state output head), `Qwen3VLEmbedder` (single-device embedding), and
`MultiGPUEmbedder`, a data-parallel wrapper sharding a `process()` call across
replicas by length and reassembling results in order. Called by
`embedding.py`'s `load_embedder` for corpus building, only when
`EMBEDDING_INDEX_BACKEND` is `local`, and by
`docpipe/embedding/local.py`'s `LocalEmbedder` for query-time embedding.

`pipeline.py` orchestrates merge, db and embed (or a single `--step`, including `sync`), owns the
CLI including `--profile` resolution and logging setup, and implements the
prepare/flush loop, `prepared_ahead` and `peak_rss_gb`, overlapping preparation
with GPU embedding. Entry point for `python -m docpipe.chunking` and library
callers of `run()`.

## Module reference

The docstring of each module of this stage, verbatim from the code and generated by `scripts/build_docs.py`. The chapter above is the account; this is the reference. Edit the docstring, not this page.

<details>
<summary><code>docpipe/chunking/__init__.py</code></summary>

__init__.py: Merges the preprocessing and visuals outputs, embeds
them, and indexes them.

Runs as a command line module:
  python -m docpipe.chunking /data/processed/ /path/to/KWP.db
      /path/to/faiss.index

</details>

<details>
<summary><code>docpipe/chunking/pipeline.py</code></summary>

pipeline.py: Orchestrates the chunkingandembedding stage: merge, then
the database step, then embedding.

Runs as a command line module:
  python -m docpipe.chunking /data/processed/ /path/to/KWP.db
      /path/to/faiss.index

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/chunking/merge.py</code></summary>

merge.py: Merges the preprocessing and imageprocessing outputs as
chunking's first step.

Replaces each table and figure in sections_refined.json with its
enriched counterpart from visuals.json, matched by item id, writes the
tables and figures that have none as the document's "holes"
(`docpipe.visuals.holes`), joins each table the transcription found to
continue the table before it to the table it continues
(`docpipe.visuals.continuation.join`), and writes the result to
document.json with an atomic replace. A directory is cached and
skipped on rerun once document.json is newer than both inputs, unless
force is set.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/chunking/database.py</code></summary>

database.py: Inserts sections, tables and images from merged data,
and writes FAISS embedding ids back to the database.

Documents themselves are populated by fileprocessing. The database
is the source of truth for what has been embedded and for FAISS id
allocation. Its schema lives only in the database file itself,
readable with `sqlite3 KWP.db .schema`: a checked-in copy of the
schema was removed because nothing read it, and an unchecked second
copy would only record what was once true.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/chunking/chunking.py</code></summary>

chunking.py: Builds embedding inputs from merged section data.

The entries of the index are the pieces the harvest reads (owner decisions
2026-11-17, `pieces.py`): for each section its title, and its pieces, each
its heading and its lines; for each table and figure its pieces, each a text
input and, when its picture exists on disk, a vision-language input of the
picture and the same text. A table or figure placeholder inside a section's
text is named by the item's caption, as the harvest shows it.

Every input knows which piece of its owner it is, its own first and last
line and its page. Nothing is cut: an input that does not fit the
embedder's window is split into parts, each with the lines its piece
carries (`fit_inputs`, `docpipe.window`).

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/chunking/embedding.py</code></summary>

embedding.py: Creates text and vision-language embeddings and builds
the FAISS index, as chunking's third step.

Every embedding lives in one FAISS IDMap(IndexFlatIP), keyed by
globally unique ids allocated from the database.

Where the vectors come from is EMBEDDING_INDEX_BACKEND: `local` runs the
model in this process on the visible GPUs; `api` asks an embeddings endpoint
and needs none. A setting of its own beside the query side's
EMBEDDING_BACKEND, because the two differ in a common setup: the index is
built once with the model on GPUs and queried through an endpoint ever
after. An endpoint in the OpenAI form takes text only, so with it the inputs
that carry a picture are left out and the index holds the text vectors of a
corpus. A vLLM server in the messages form (EMBEDDING_API_FORMAT) takes the
picture too, and then every input is embedded.

A batch the embedder could not serve leaves its inputs without a vector; an
embedder that answers item by item (`process_each`, the messages form) leaves
only the item it could not serve. The other batches are finished first; the
inputs left over are counted by embedding type and by document, and the run
ends with them named, not with them forgotten.

Nothing is cut (owner decision 2026-11-17): what one input holds is the
embedder's window (`window_of`), the inputs are split to fit it before they
are embedded (`chunking.fit_inputs`), and an input that still does not fit is
an error the run names, never a vector of its beginning.

Author: Felix Vossel

</details>

[Back to the index](../README.md)
