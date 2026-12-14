# What each stage leaves behind

Generated from `docpipe/artifacts.py` by `scripts/build_docs.py`: the names below and the stage against each are that module's own constants and its own comments.

## The per-document results directory

Preprocessing, refinement, visuals and chunking each run as their own
command-line invocation (`docpipe/preprocessing/pipeline.py:603`,
`docpipe/refinement/pipeline.py:312`, `docpipe/visuals/pipeline.py:611`,
`docpipe/chunking/pipeline.py:479`, each its own `__main__` entry point).
Nothing survives between invocations except what a stage writes to disk,
so the files below let a later run resume or reuse an earlier one's work.

Every PDF preprocessing takes in gets one directory under a profile's
`processed_dir` (`<data root>/<profile>/pdf/processed`,
`Profile.processed_dir`, `docpipe/profile.py:314-316`), named after the
PDF's filename stem and kept relative to the input folder
(`docpipe/preprocessing/pipeline.py:263-265`). Inside it sit two
subdirectories, named once by `docpipe/artifacts.py` rather than spelled
out again per stage: `results/` (`DIR_RESULTS`) for the JSON files a
stage reads and writes, and `images/` (`DIR_IMAGES`) for the cropped
table and figure PNGs layout detection produces. Each stage's `config.py`
imports the constant it needs from `artifacts.py` and re-exports it, so
the filenames below live in exactly one place
(`docpipe/preprocessing/config.py:13-15`, `docpipe/refinement/
config.py:15-19`, `docpipe/visuals/config.py:12-13`, `docpipe/chunking/
config.py:9-11`).

Later stages list these directories at any depth through `document_dirs` in
`docpipe/artifacts.py` (`:49`): a directory that holds a file the stage reads
is a document and is not searched further, any other directory is searched,
and a document is known by its directory's name. Two directories of one name
under different subfolders are refused with both places named
(`DuplicateDocumentName`, a `ValueError`), and preprocessing refuses two such
PDFs before the layout model has run over either
(`docpipe/preprocessing/pipeline.py:233`). Extraction and the chat still look
for a document's crops at `<processed root>/<name>/images/`, so a document
below a subfolder reaches stages 4 to 6 but shows and attaches no crops there.

## Which stage writes which file

Layout detection, the second step of preprocessing, writes first: it
crops every detected table and figure into `images/<block id>.png` and
records that path on the block itself
(`docpipe/preprocessing/layout_blocks.py:310-329, 348-365`).
Preprocessing's own JSON output follows in two files. `pages.json` is
written only once Stage 1 (text extraction) and Stage 2 (layout
detection) have both completed with no failed page; it caches their
combined result, Stage 1's text blocks together with Stage 2's table and
image blocks, and doubles as a resume cache so a `--rebuild-stage3` run
or a later re-run can skip both stages
(`docpipe/preprocessing/pipeline.py:83-84, 111-136`). Separately, only
with `transcribe_missing_text=True` (`--transcribe-missing-text`, off by
default, the only part of preprocessing needing a model server),
preprocessing writes `page_transcription_report.json`, recording how many
pages needed transcription from a rendered image (a count that can be
zero), how many got text, how many held no prose, and how many failed, with
the cause of each failed page under `failed_pages`
(`docpipe/preprocessing/pipeline.py:77, 144-148, 413-418, 573-577`;
see [preprocessing](stages/preprocessing.md)). A run that transcribed a page
deletes the `sections.json` built before it, so that stage 3 is built again
from the pages that now have text. Stage 3 reads only the
in-memory pages object, whatever text it holds by then, and writes
`sections.json` (`docpipe/preprocessing/sections.py:311`); it
never opens `page_transcription_report.json` itself. That file is read
later by chunking's `enrich_page_source`, backfilling a
`page_text_transcribed` database column
(`docpipe/chunking/database.py:167-194`).

[Text refinement](stages/refinement.md) reads `sections.json` as its
only accepted input and writes `sections_refined.json` plus
`refinement_report.json`, recording what it could not refine: the windows
that kept their original text, each with the cause of its hole, and the
sections it had to cut mechanically. A window the model could not read keeps its
original text in `sections_refined.json`, and `sections_refined.partial.json`
stays beside it until the next run has read that window. A pass in
which the model server did not serve a window writes
`sections_refined.partial.json` instead of `sections_refined.json`; the
partial file names the missing windows, and the report is left as it was
(`docpipe/refinement/refine.py:1316-1450`). A pass whose cut of an oversized
section was not served writes neither. [Reading the pictures](stages/visuals.md) reads
the crops left in `images/` together with whichever section text is
available, preferring `sections_refined.json` over `sections.json`, and
writes `visuals.json` (`docpipe/visuals/pipeline.py:62-71`).
[Chunking](stages/chunking.md)'s merge step folds `sections_refined.json`
and `visuals.json` into `document.json`, which a separate load step reads
into the database (`docpipe/chunking/merge.py:71-147`). The merge also writes
into `document.json` a key `holes`: the tables and figures that have no content
after stage 5, each with its id, kind, page and cause (`vlm_why`, else
`not_asked`), so that the database and the harvest know what the document lacks
(owner request 2026-11-19).

## The shape of the two files stages 3 and 5 hand on

What stage 3 hands on in `sections.json` and what stage 5 hands on in
`visuals.json` is written down as two JSON Schemas,
`docpipe/schemas/sections.schema.json` and `docpipe/schemas/visuals.schema.json`,
collected from the writers and from every reader: refinement, visuals, the bbox
backfill, chunking's merge and database insert, `estimate` and `status`. Each
file carries its own version under the key `version` (`SECTIONS_VERSION` and
`VISUALS_VERSION` in `docpipe/artifacts.py`, both 1), written first by the stage
that writes the file; stage 5 replaces the version its input brought along. A
file without the key is version 1. The schemas are documentation: no
stage opens them and none refuses a file because it does not fit, so a file that
breaks one is still read.

A writer other than stage 3 meets the contract by writing the shape and the
crops its `path` values name. The id of a table or figure matches `[a-z0-9_]+`,
because chunking and the app find its `[id]` placeholder with that pattern. A
section's `content` is its text segments, and one `[id]` placeholder where a table
or figure stands, joined by single spaces. A `bbox` is a list of `[x0, y0, x1,
y1]` rectangles in PDF points, origin top left. An empty `path` does not read as
no crop: stage 5 joins it to the document's directory, fails on reading that as an
image, logs the table as crashed, counts it as an item without content (`vlm_why` is
`error`) and leaves it without a markdown. Stage 5 keeps
the result of its table check for every table the model transcribed, and an item
the model gave no object for has neither `markdown` nor `description` and says
why in `vlm_why`, one of twelve causes (see [reading the
pictures](stages/visuals.md)).

## How a later stage finds them

A later stage never consults an index of what exists elsewhere: it builds
`doc_dir / <constant>` from `artifacts.py` and checks whether that path
is present, so a document's own directory is the only record of how far
it has progressed. That check is safe because every write is atomic,
each stage's `dump_json_atomic` writing a temp file and swapping it in
with `os.replace` (`docpipe/preprocessing/config.py:287-302`,
`docpipe/refinement/config.py:190-210`, `docpipe/visuals/
config.py:16-31`, `docpipe/chunking/merge.py:136-146`), so a killed job
leaves the old file or none, never a partial one.

A missing upstream file is tolerated two different ways. Within a single
run, visuals reads whichever of `sections_refined.json` or
`sections.json` exists, and merge treats `visuals.json` as optional but
requires `sections_refined.json`, returning `None` if that is missing
(`docpipe/visuals/pipeline.py:62-71`,
`docpipe/chunking/merge.py:89-106`). Across a batch, refinement's,
visuals' and merge's batch entry points list the document directories
under the root, at any depth, that already carry the needed file, so a
document without it is
left out of the run rather than counted as a failure; refinement and
visuals warn only when the filter leaves no candidates at all, not once per
excluded document, while merge also warns once, naming up to twenty
directories that carry `sections.json` and no `sections_refined.json`
(`docpipe/refinement/pipeline.py:86-102`,
`docpipe/visuals/pipeline.py:389-407`,
`docpipe/chunking/merge.py:160-181`). A missing and a corrupted file are
not alike: `_load_pages_cache` treats an unreadable
`pages.json` as absent and re-extracts, but the readers of
`sections.json`, `sections_refined.json` and `visuals.json` call
`json.load` unguarded and raise on a truncated file
(`docpipe/preprocessing/pipeline.py:52-63`,
`docpipe/refinement/refine.py:1357-1358, 1366-1367`,
`docpipe/chunking/merge.py:96-102`). The one reader that guards is
`_read_partial`, which treats an unreadable `sections_refined.partial.json`
as absent (`docpipe/refinement/refine.py:1464-1476`).

Merge decides whether its cached `document.json` is reusable by
comparing modification times, not existence, since visuals rewrites
`visuals.json` every run even when every item came from its item-level
cache (`docpipe/chunking/merge.py:49-68`). Refinement and
visuals each also record, in `.prompt_versions.json`, which prompt
produced a cached result, so a later run can tell whether the prompt it
would use has changed; that mechanism belongs to
[the parts every stage uses](stages/core.md).

Every check here can be bypassed, though not by the same knobs.
Refinement and visuals each take a `force` argument, redoing the stage
unconditionally, and a `force_stale` argument, redoing it only when the
prompt has changed, surfaced as `--force`/`--force-stale`
(`docpipe/refinement/pipeline.py:48-50, 65-74`,
`docpipe/visuals/pipeline.py:128-129, 156-164`); a forced refinement
resumes an unfinished pass that agrees with its input, prompts and window
size, instead of discarding it. Merge takes only its own
`force`, surfaced as `--force` (`docpipe/chunking/merge.py:71, 84`); it
has no staleness check to bypass.

Separately, `_index.json` at the processed root records, after every PDF
in a folder run, which output directory holds its results and how many
sections it produced, so an interrupted run leaves a readable record of
what finished (`docpipe/preprocessing/pipeline.py:291, 303-318`).

## What `docpipe/artifacts.py` says

<details>
<summary><code>docpipe/artifacts.py</code></summary>

artifacts.py: Names the per-document result files under `<doc>/results/`,
in the order the pipeline writes them, and finds the document directories
that hold them.

One definition serves all five pipeline modules: a filename spelled out in
four separate config.py files drifts, and the module that reads a file is
rarely the one that wrote it. The same goes for the listing: preprocessing
writes a nested folder of PDFs to a nested folder of document directories,
and a stage that lists only the first level loses every document below it,
so every stage lists through `document_dirs`.

Author: Felix Vossel

</details>

## Directories

| name | path |
|---|---|
| `DIR_RESULTS` | `results` |
| `DIR_IMAGES` | `images` |

## Files

| name | path | written by |
|---|---|---|
| `PAGES_JSON` | `results/pages.json` | preprocessing (extract) |
| `SECTIONS_JSON` | `results/sections.json` | preprocessing (structure) |
| `PAGE_TRANSCRIPTION_REPORT_JSON` | `results/page_transcription_report.json` | preprocessing (model-read pages) |
| `SECTIONS_REFINED_JSON` | `results/sections_refined.json` | refinement |
| `REFINEMENT_REPORT_JSON` | `results/refinement_report.json` | refinement (what failed) |
| `REFINEMENT_PARTIAL_JSON` | `results/sections_refined.partial.json` | refinement (unfinished) |
| `VISUALS_JSON` | `results/visuals.json` | visuals |
| `DOCUMENT_JSON` | `results/document.json` | chunking (merge) → database |
| `CONTEXT_SENTENCES_JSON` | `results/context_sentences.json` | chunking (rule context_sentence) |
| `COVER_KEY` | `cover` | — |

[Back to the index](README.md)
