# 2-3. Reading the page

## Purpose

Preprocessing turns one PDF into two cached JSON artifacts. `results/pages.json`
(Stages 1 and 2) stays internal to this stage, a per-page inventory of
content blocks read only by Stage 3, `--rebuild-stage3`, and
`--report-columns`; no module outside `docpipe/preprocessing/` imports
`PAGES_JSON` (`docpipe/artifacts.py:24`). `results/sections.json` (Stage 3),
the flat list of assembled sections, is what every later stage eventually
reads. Stage 1 reads the PDF's own text layer with PyMuPDF. Stage 2 runs
PP-DocLayoutV3, an object-detection model, over rendered pages to find
tables, figures, titles and captions. Stage 3 walks the annotated pages in
reading order and assembles them into sections carrying prose content, table
and figure references, and placeholders marking where each one sits.
Refinement reads `sections.json` directly. Image processing prefers
`sections_refined.json` but falls back to `sections.json` itself whenever
refinement has not produced it yet. Chunking's merge step requires
`sections_refined.json` and looks at `sections.json` only to warn about a
document that has one and no refined output, so the content reaches the
database through the merged `document.json`; only the standalone
`enrich-bbox` step reads `sections.json` itself, for its geometry
(`docpipe/refinement/pipeline.py:95`; `docpipe/visuals/pipeline.py:62-71`,
193-196; `docpipe/chunking/merge.py:24-25`, `165-177`;
`docpipe/chunking/database.py:692-693`).

Everything here is deterministic, PyMuPDF text extraction, the
PP-DocLayoutV3 forward pass, and rule-based section assembly, with one
exception: transcribing a page that carries no PDF text layer through a
vision model. That path runs only when a caller asks for it with
`--transcribe-missing-text`; a run that skips the flag makes no model call
(`docpipe/preprocessing/pipeline.py:87-90`, pinned by).
Both artifacts are cached under the document's own output directory and
reused automatically; `--force-reextract` and `--rebuild-stage3` bypass or
narrow that resumption.

## Position in the pipeline

| | |
|---|---|
| **In** | A PDF file, or a directory of PDF files (`run()`, `docpipe/preprocessing/pipeline.py:483-536`). An active profile supplies the caption, hyphenation and directory word lists, and the rule `column_layout` sets how page columns are read (see Configuration). An optional page range (`--pages START END`) narrows a single-PDF run; the optional text fallback needs a reachable vision model server, which is asked before the first page that lacks its text and not before. |
| **Out** | `results/pages.json` (Stage 1+2 cache), `results/sections.json` (Stage 3 output), `results/page_transcription_report.json` (only, but then always, with `--transcribe-missing-text`; it names the pages that failed and why), one PNG crop per table or image under `images/`, and, in folder mode, `_index.json`. |
| **Resumes on** | `results/pages.json` and `results/sections.json`. A run whose Stage 1/2 leaves any page failed does not write the pages cache, and, within that same run, deletes a pre-existing `sections.json` before the Stage 3 cache-hit check runs, and so does a run that transcribed a page with `--transcribe-missing-text` (`pipeline.py:165-181`). An unreadable cache file is treated as absent. `--rebuild-stage3` resumes only from `pages.json`, skipping the PDF and the layout model. |
| **Needs** | A GPU for PP-DocLayoutV3 when available, else CPU. `load_model()` fetches the weights via `from_pretrained()`, needing network unless they are already cached (`layout_model.py:51-52`). Stage 1 and Stage 3 need neither model nor network. With `--transcribe-missing-text`, a vision server that serves `VLM_MODEL`, has room for a page request and takes the page reply schema, asked before the first page that lacks its text (see Optional: filling in missing page text). |

File processing precedes this stage
([Getting the documents in](fileprocessing.md)); refinement follows,
reading `sections.json` and writing `sections_refined.json`
([Repairing the text](refinement.md)).

## Method

### Resolving the profile and choosing a mode

`resolve_profile(args)` (`docpipe/profile.py:452-475`) loads the `Profile`
named by `--profile` or `$DOCPIPE_PROFILE`; `__main__.py` copies the flag
into the environment before the stage is imported, and a profile named
after the stage was imported under another one raises `SystemExit` instead
of running on a mix of both. `run()` (`docpipe/preprocessing/pipeline.py:483-536`)
dispatches to `run_single()` for a `.pdf` file, `run_folder()` for a
directory, or, with `rebuild_stage3` set, `rebuild_stage3_from_cache()`,
which ignores the input path and, like `--report-columns`, finds the document
directories under the output root at any depth (`artifacts.document_dirs`, by
`pages.json`). `run_folder` refuses two PDFs that would be documents of one
name before the layout model has run over either, with both places named
(`DuplicateDocumentName`).

### Stage 1: extracting text blocks

`run_single()` calls `_load_pages_cache(output_dir)` unless
`force_reextract` is set; a missing or unreadable `pages.json` returns
`None` and falls through to re-extraction
(`docpipe/preprocessing/pipeline.py:52-63,108-109`). Extraction itself,
`extract_all_pages()`, opens the PDF with `fitz` and, per page, calls
`_extract_page_text()`, which reads `page.get_text("rawdict")`, joins each
block's spans into text through `_spans_to_text()` (rejoining a
line-ending hyphen unless the following word is a profile exception or
starts uppercase), and measures the block's dominant font with
`_dominant_font()`. `_is_valid_text_block()` drops a block under
the rule `text_block_min_chars` characters or with no alphanumeric content, and a
page whose extraction raises is skipped and counted in `n_failed`
(`docpipe/preprocessing/page_text.py:144-243`).

A page whose text layer is garbled has no text layer to read (owner decision
2026-12-02, "Beides bauen"). `config.garbled()` finds it: more of its words
than the rule `garbled_word_share` (0.5) hold a character no working glyph map
gives, a control character, the replacement character U+FFFD or a `(cid:N)`.
Letters, digits, punctuation and symbols are what a working map gives, so a
table of figures is text; a map shifted by the font's glyph numbers gives a
control character for every space and digit, and nearly every word holds one.
The words are counted over every text block of the page, before
`_is_valid_text_block()` drops any: the rawdict gives U+FFFD for every glyph of
a font without a map, so the blocks of such a font hold no letter or digit and
are dropped one by one, and a footer or heading in a working font would pass
for the page's text. Stage 1 drops the text blocks of such a page and marks it
(`PageData.text_garbled`, kept in `pages.json`): it is a page without text,
which `--transcribe-missing-text` has the model read, and Stage 2 reads no
title, caption or table source text from its layer (`layout_blocks.layer_reader`).
`extract_all_pages()` logs how many pages of a document were garbled. The
registration grades a file by the same test (see
[Getting the documents in](fileprocessing.md)).

### Stage 2: detecting layout

`detect_layout_all_pages()` (`layout.py`) renders the open `fitz` pages at
`layout_detect_dpi` (150) in `LAYOUT_BATCH_SIZE` batches. Worker processes
(`rendering.py`) render every page at both resolutions, each opening the PDF
itself. There are as many as the CPUs the process may run on, less two for the
main and prefetch threads, or the number in `DOCPIPE_LAYOUT_RENDER_PROCS`. In one
process MuPDF renders behind one lock, and rendering was 0.119 of the 0.150 s
a KWP page took through Stage 1-3 (3,254 pages measured), so the GPU waited on
one core. `render_ahead()` sets how many batches `rendering.batches` renders
ahead, enough that while one batch is read the batches after it hold a page
for every worker (5 batches for 50 workers). Pages come out of a worker
pixel-identical to an in-process render. With `DOCPIPE_LAYOUT_RENDER_PROCS` at
0, a prefetch thread renders a batch ahead of the one running
(`rendering.render_page_to_pil`, behind `FITZ_LOCK`). In both cases the
prefetch thread builds the model's inputs for the batch
(`layout_model.model_inputs`, resize and normalize), while the previous batch
runs through the model. The inputs are built on the model's device: on a card
the resize and the normalization run there, and only the pages' pixels cross
to it (owner decision 2026-12-01, taken without a comparison; on the CPU a
batch of 12 pages took 0.4 s, on a par with the model's own batch). The boxes
may move by a rounding of the resize.

`layout_model.infer_batch()` is a PP-DocLayoutV3 forward pass, a global
confidence floor, per-class thresholds, per-class non-maximum suppression,
and a cross-class pass suppressing a lower-confidence overlapping table/image
detection of a different class. Scores, labels and boxes come from
`kept_detections()`, which reads them from the model output itself. The
processor's `post_process_object_detection` returned the same detections, in
the same order, on all 144 pages compared, but also traced a polygon around
every box from the masks (0.037 s a page), which Stage 2 never reads.

`layout_blocks.process_page()` turns each surviving detection into a
suppression, a title or caption `Block`, or a crop job (`crops.CropJob`),
whiting out any figure region overlapping a table crop; a crop is
re-rendered at the higher `crop_render_dpi` only when that differs from the
detection resolution. A batch's crops are PNG-encoded and written by one
writer thread (`crops.write_crop`, 0.023 s a page) while the next batch runs;
the main thread waits for one batch's writes before it hands over the next,
so at most two batches of crops are held. Once every batch has run,
`headings.promote_headings_by_font()` upgrades heading-styled text to
`paragraph_title`, and `layout_captions.resolve_captions()` attaches the
nearest caption to each table or image
(`docpipe/preprocessing/layout.py:291-292`).

A text block of the PDF's text layer that lies 90 percent or more inside a box
of a suppressed class (header, footer, page number and their image forms) is
taken off the page. The footnote class is not one of them: its text blocks stay
on the page, labelled `footnote`, and stage 3 sets each on a line of its own
after the text of its page (see Stage 3 below). Footnotes were removed and only
counted until the owner's decision of 2026-11-17: a footnote names what a
number of its page means ("¹ witterungsbereinigt", "* ohne Industrie"), and a
request of the harvest could read it nowhere once it was gone. The footnote
blocks are still counted: once per document, after the refusal check, stage 2
logs `Stage 2: the footnote class kept N text block(s) with M character(s)`,
zero included, so that "none found" is told from "not counted". `_lies_in` is
the one test both the labelling and the removal of the other classes ask, and a
block that also lies in a suppressed box is removed, not kept. The line is
logged only for a document stage 2 ran on: none for one loaded from
`pages.json`, one with no pages, or one the stage refuses. A table's own note,
class `vision_footnote`, is a caption class and not part of it.

The pages cache was written without the footnote text, so a corpus processed
before this change gets the footnotes only when stages 1 and 2 run again
(`--force-reextract`); `--rebuild-stage3` alone reads the old `pages.json` and
finds none.

### Caching Stage 1+2

If no page failed, `_save_pages_cache()` writes the cleaned `PageData` list
to `results/pages.json` atomically, via a temporary file and
`os.replace()`; an incomplete extraction is never cached
(`docpipe/preprocessing/pipeline.py:128-136`).

### Optional: filling in missing page text

When `transcribe_missing_text` is set, `_fill_missing_page_text()` builds
a page renderer and a profile-bound transcriber and calls
`fill_missing_page_text()` (`docpipe/preprocessing/page_text_without_layer.py:162`),
which selects pages where `needs_transcription()` finds under
`page_text_min_chars` (60) characters of Stage 1 text (a garbled page has none
left) and, for each, replaces its
text blocks with the list `synthesize_blocks()` returns
(`page_text_without_layer.py:111-160` builds the blocks; line 267 is the
replacement). `results/page_transcription_report.json` is written
unconditionally, and the pages cache is rewritten if any page changed. This
runs after Stage 2, since the media blocks are already known, and before
Stage 3 (`docpipe/preprocessing/pipeline.py:144-148,383-432`).

A page is one request: the page image and the prompt
`preprocessing/page_transcribe`, with the reply schema `page_reply`
(`visuals.replies.PAGE`) as the `response_format`. `vision.call_vision` reads
the reply as exactly one JSON object whose `markdown` is text, as it does for a
table (see [Reading the pictures](visuals.md)): nothing is stripped, cut out,
closed or salvaged, a reply that is not that object is asked again with its
cause named, a reply cut off at its limit is asked once more with more room, and
the key `text` is no alias for `markdown` any more. The empty
string is an answer: a page that is one large map holds no prose, and counts in
`pages_empty`. A page for which `call_vision` returns a hole (an object that
stayed unreadable, one cut off twice, a request the server refused or did not
answer, a failure of the stage's own, a page that could not be rendered)
counts in `pages_failed`, keeps its empty text layer, and is listed in the
report with the cause. Run again with the flag, the pages that still have no
text are asked again.

A page cannot be split, so a cut-off reply is asked once more, once, with the
room the served window allows: the smaller of twice the prompt's `max_tokens`
(4,096 by default) and `max_tokens` plus what the window holds beyond the budget
of the page request, `min(2 x max_tokens, max_tokens + window - budget)`, in
tokens (`llm_preflight.further_room`, reached through `call_vision`'s `budget`
argument, which `make_transcriber` sets to `page_request_tokens`). The window is
the one the server reported at the check below, kept for the run
(`llm_preflight.served_window`, role `vlm`). Where it is not known (the server
reports none) the limit is twice `max_tokens`. Where the window leaves no more
room than the request had, the page is a hole `cut_off` at once, no second
request is sent, and the log names the served window in tokens.

The vision server is not asked before the first document. `main` first checks
that the profile has its reading sentences (`reading.phrases()`, only with
`--transcribe-missing-text` and not with `--rebuild-stage3`), then hands the run
a check (`_assert_page_server`, wrapped by `_once` and passed down as
`page_server` through `run`, `run_folder`, `run_single` and
`_fill_missing_page_text` into `fill_missing_page_text(before_first=...)`).
`fill_missing_page_text` calls it once, when there is a page to send and before
any is sent, and the check runs once per run. It asks `assert_serving` that the
server serves `VLM_MODEL`, that its window holds a page request
(`page_request_tokens(profile)`: the page prompt's words times
the rule `vision_tokens_per_word`, `IMAGE_TOKENS`, and one reply, the prompt's `max_tokens`
(4,096 by default), no second reply being counted: 9,260 tokens with the `kwp`
profile and 9,449 with `scenarios`; there is no print flag for it) and that it
takes the page reply schema. A run in which every page has its text asks no server and ends
0 whether or not one is up. A server that is not there, does not serve the
model, has too small a window or refuses the schema ends the run with exit 1 when
the first page needs it, with the folder loop letting the error through instead
of counting one failed document: every later document would meet it too.
Before this check the stage asked no server, so a server that could not take
the schema failed page by page and the run ended 0 with every page failed.

A page that failed does not change the exit code. The run says so once, in
pages and documents, where it ends: `Page transcription: 5 page(s) in 2
document(s) could not be read; page(s) by cause: cut_off 3, syntax 2; the next
run with --transcribe-missing-text asks for them again`.

A run in which every PDF failed ends with exit 1 (`outcome.check`, owner
decision 2026-12-01): a folder whose every PDF's result is None, or one PDF
whose result is None. Where only some failed, the run ends 0 as before, and a
folder without a PDF has not failed. On 2026-12-01 a rehearsal's layout made
none of its PDFs, OpenCV missing from its environment, and ended 0.

### Loading, invalidating, or rebuilding the Stage 3 cache

If Stage 1/2 failed, an existing `sections.json` is deleted first, since it
was built from an incomplete extraction. It is deleted too by a run that
transcribed a page: a page that failed in an earlier run and is read now is in
`pages.json`, and a `sections.json` built before that has none of its text and
would be reused for good. Otherwise it is reused unless `force_reextract`, and on
a cache miss `build_sections()` runs and `save_output()` writes the result
(`docpipe/preprocessing/pipeline.py:165-194`). The later stages are not
touched: stage 4 serves a `sections_refined.json` it already wrote from its
cache, so a document whose `sections.json` was rebuilt this way is refined again
only by running stage 4 with `--force`.

### Stage 3: assembling sections

`build_sections()` first calls `sort_pages()`, which, per page, calls
`find_gutters()` and `order_blocks()` from `columns.py`, then
`strip_running_headers()` (which keeps the first page's and the title page's
copy of a running head, the document's citation line; the title page is the
page of the first `doc_title` block with text, else the first page,
`title_page_of()`, and `sections.json` carries it as the top-level key
`title_page` for stage 4; a cover before the title page and a title detected
further in both leave the first page protected),
then walks every block: a
block of a kind of the rule `heading_classes` opens a new `Section`, a table or image
block becomes a `TableRef` or `FigureRef` plus a `[block_id]` placeholder
whose caption is settled by `docpipe.captions.resolve_title()`, and text
accumulates into `Section.content` and `Section.segments`. A footnote block
(label `footnote`) is held until the text of its page is set and then stands on
a line of its own after it, as a text segment marked `"footnote": true`, so that
a request of the harvest can read and quote it like any line. Where the page's
text breaks off in a sentence that runs on to the next page, the footnote waits
for the end of that sentence, and a table or figure placeholder, a new heading
or the end of the document also sets down the footnotes held, so no sentence is
cut by one. `drop_directory_sections()` removes table-of-contents-like sections
(`docpipe/preprocessing/sections.py:311-507`).

### Folder-mode iteration

`run_folder()` iterates the PDFs under a directory, sorted by relative path.
It loads the layout model once, up front, only if at least one PDF still
needs (re-)extraction; when every PDF already has a cached `pages.json`,
folder mode skips the load entirely and logs that it did so
(`docpipe/preprocessing/pipeline.py:245-254`). Once loaded, the model is
reused across every document (not thread-safe, so processing stays
sequential); `run_folder()` calls `run_single()` per document inside a
`try`/`except` turning any exception into `status="error"`, and rewrites
`_index.json` after every document so partial progress survives an
interruption (`docpipe/preprocessing/pipeline.py:209-300`).

## Data model

`docpipe/preprocessing/models.py:17-68` defines `Block`, the unit both Stage
1 and Stage 2 write:

| Field | Meaning |
|---|---|
| `id`, `type` | block id, and `text`/`table`/`image` |
| `bbox` | `[x0, y0, x1, y1]` in PDF points, origin top-left |
| `content`, `path` | text content, or a saved crop path |
| `caption` | the resolved caption |
| `confidence` | detection score, rounded to 3 decimals |
| `layout_label` | the raw PP-DocLayout class; `None` on a Stage-1-only text block |
| `source_text` | native PDF text under a table's bbox, a QA reference |
| `bbox_approx` | `True` only on a fallback block: the rectangle was stacked, not measured |

`font_size` and `font_bold` also live on the in-memory `Block` but are
never serialised. A `PageData` (`models.py:75-100`) holds `page_number`,
`width_pt`, `height_pt`, and a list of `Block`.

Stage 3 turns pages into `Section` objects
(`docpipe/preprocessing/models.py:152-177`): `title`, `content` (joined
prose with `[block_id]` placeholders), `page_number`, `tables`
(`list[TableRef]`), `figures` (`list[FigureRef]`), `segments` (reading-order
content units), and `pages` (sorted distinct page numbers, derived from
`segments`). A `TableRef`/`FigureRef` carries `id`, `path`, `caption`,
`page_number`, and `bbox` (one rect, matching a segment's own `bbox`);
`TableRef` additionally carries `source_text`. One segment is
`{"page": int, "kind": "text"|"table"|"figure", "text": str, "ref":
block_id}`; `sections.py` also attaches an optional `"bbox"` key, a
list of rectangles, to every segment kind where the geometry is known
(`docpipe/preprocessing/sections.py:354,443,466`), which the comment on
`Section.segments` in `models.py:159-163` names too.

| File | Written by | Holds |
|---|---|---|
| `results/pages.json` | Stage 1+2 | a list of `PageData.to_dict()` |
| `results/sections.json` | Stage 3 | `{"version": 1, "sections": [Section.to_dict(), ...]}`; the shape is `docpipe/schemas/sections.schema.json` and a file without `version` is version 1; no stage checks a file against it (see [the files each stage leaves behind](../artifacts.md)) |
| `results/page_transcription_report.json` | text fallback | `{pages_total, pages_missing_text, pages_transcribed, pages_empty, pages_failed, failed_pages, blocks_added}`; `failed_pages` is a list of `{page, why}`, one per failed page, `why` being the cause of its hole, and as long as `pages_failed`; a pass that wrote it with no failure has an empty list |
| `images/<block_id>.png` | Stage 2 | one PNG crop per table or image block |
| `_index.json` | folder mode | `{relative_pdf_path: {status, output_dir, sections}}` |

(`docpipe/artifacts.py:21-33`; `docpipe/preprocessing/page_text_without_layer.py:162-286`.)

## Configuration

| Name | Kind | Default | Effect |
|---|---|---|---|
| `input`, `output` (positional) | CLI | none; `output` falls back to the profile's processed directory | PDF file or folder (omitted only with `--rebuild-stage3`), and the output directory |
| `--force-reextract` / `--rebuild-stage3` | CLI flags | off | ignore both caches and rerun Stages 1 to 3, or rerun only Stage 3 from cached `pages.json` |
| `--report-columns` | CLI flag | off | read-only report of multi-column pages, changes nothing |
| `--transcribe-missing-text` | CLI flag | off | turns on the vision-model fallback; needs a running vision server, which is asked before the first page that lacks its text, and the profile's reading sentences (`prompts/reading/phrases.json`, checked first); ignored by `--rebuild-stage3` |
| `--pages START END` | CLI flag, 2 ints | whole document | 0-indexed, end-exclusive page range; single-PDF only |
| `--glob` | CLI flag | `*.pdf` | pattern `run_folder()` matches PDFs against in folder mode (`pipeline.py:595-596`) |
| `--profile` | CLI flag | `$DOCPIPE_PROFILE` | names the active profile |
| `--log-level` | CLI flag | `INFO` | logging verbosity: `DEBUG`/`INFO`/`WARNING`/`ERROR` (`pipeline.py:598-599`) |
| `DOCPIPE_LAYOUT_AUTOCAST` | env var | `off` | `bf16`, `fp16`, or `off`: reduced-precision Stage 2 pass on CUDA |
| `DOCPIPE_LAYOUT_PREFETCH` | env var | `1` | Stage 2 batches rendered, with the model's inputs built, ahead of the running forward pass, as `LAYOUT_PREFETCH_BATCHES` (`config.py:41`) |
| `DOCPIPE_LAYOUT_RENDER_PROCS` | env var | CPUs the process may run on, less 2 | Worker processes that render Stage 2's pages at both resolutions in place of the prefetch thread (`rendering.py`), as `LAYOUT_RENDER_PROCS` (`config.py:65`); 0 keeps the thread. The model's inputs are built in the prefetch thread either way |
| `PAGE_TRANSCRIBE_WORKERS` / `PAGE_RENDER_WORKERS` | env vars | `64` / `4` | concurrent transcription calls and page renders in the fallback, bounded separately |

The page layout is the rule `column_layout` (`auto`, `single` or `double`, default
`auto`; the Stages tab of `docpipe edit`), no longer an attribute of the
profile. `run()` reads it with `rules.get("column_layout")` (`pipeline.py`), a
profile's `rules.json` sets it, and there is no dedicated `--column-layout` CLI
flag. A rule value outside the three is refused by the rules loader. A change
applies only after stage 3 is rebuilt over the documents (`--rebuild-stage3`). `auto` looks for a gutter and accepts one column as
the answer, `double` falls back to a centre split if none is found, and
`single` never looks.

The words and numbers of a corpus's language are rules of the stages, set in
the default profile's `rules.json` and laid over by a profile's own (tab
"stages" of `docpipe edit`); the page request of the page transcription is the
prompt `preprocessing/page_request`:

| Name | Default | Effect |
|---|---|---|
| rule `hyphen_exceptions` | the default profile's English list; kwp lists German words | words that keep a line-ending hyphen from gluing to the next line |
| rule `caption_max_words` | 60; kwp = 45, scenarios = 160 | word-count ceiling for a caption |
| rule `caption_opener_patterns` | the default profile's three patterns; kwp and scenarios list one | a non-empty list of regular expressions, each with its own anchor, that open a caption; `docpipe/captions.py` joins them and compiles once per profile. kwp and scenarios list one pattern (a word, a number, a colon); the built-in profile adds letter-numbered forms (`Table A.1:`) and the colon-less ones (`Figure 3.`, `Fig. 2`, `Table 1`), the latter only where a text, a line or a sentence begins, so `see Table 1.` and `Table 1 shows` stay prose. An empty list or a pattern that does not compile or matches the empty text is a `ValueError` |
| rule `heading_excluded_prefixes` | the default profile's English words; kwp and scenarios list their own | prefixes that keep a block from being read as a heading |
| rule `directory_figure_words` | the default profile's English words; kwp and scenarios list their own | words opening a figure/table list entry, for directory-section detection |
| rule `directory_title_words` | "inhalt", "verzeichnis", "contents", "directory" in kwp, scenarios and the built-in profile | the words by which a section title says it is a directory (a table of contents, a list of figures): fragments of a pattern, joined with `\|` and matched case-insensitively anywhere in the title, so a section so titled is dropped at the lower directory score. An empty list gives a pattern that never matches. The default profile's file holds the four words |
| rule `bibliography_title_words` | the default profile's English words; kwp lists German ones | title words routing a section to the literature path instead of directory-stripping |

The colon-less forms of the built-in profile cannot tell every prose line from
a caption: `Table 1 Germany leads ...` at the start of a sentence counts as a
caption, an indented line after a line break does not.

A selection of the rules that tune detection and assembly (the stage rules, in the default profile's `rules.json`):

| Name | Default | Effect |
|---|---|---|
| `layout_detect_dpi` / `crop_render_dpi` | 150 / 300 | render resolution for the detection pass and for saved table/figure crops; a page is re-rendered only when the two differ (`layout.py:109-118,159-160`) |
| `LAYOUT_BATCH_SIZE` | 12 | pages per Stage 2 forward pass |
| `layout_min_score` / `layout_class_min_scores` | 0.4 / per kind of region, by its name, 0.40 to 0.85 | confidence floors before and after per-class filtering |
| `layout_overlap_limit` | 0.5 | IoU above which two overlapping same-class (or cross-class table/image) boxes collapse to the higher-confidence one |
| `drop_private_use_glyphs` / `mask_figures_in_tables` | `true` / `true` | drops Unicode Private Use Area glyphs, and whites out figure pixels inside a table crop |
| `garbled_word_share` | 0.5 | a page on which more of the words hold a control character, U+FFFD or a `(cid:N)` is garbled: Stage 1 drops its text and the model reads it; 1 sends none |
| `font_headings`, `strip_running_headers`, `strip_directory_sections` and their thresholds | all `true` | gate font-based heading promotion, running-header/footer stripping, and directory-section removal |
| the `column_*` rules | gutter 8.0 pt, align tolerance 4.0 pt, aligned fraction 0.75 | tune gutter finding and column-validity checks |

(`docpipe/preprocessing/config.py`.)

## Failure modes

| Condition | Behaviour |
|---|---|
| A Stage 1 page raises during extraction, or `n_failed > 0` after Stage 1/2 | the page is skipped and counted; `pages.json` is not written, so the next run retries extraction from scratch (`page_text.py:224-234`; `pipeline.py:128-136`) |
| A Stage 2 batch's forward pass raises | recorded in `failed_batches`, its pages get no layout; once every batch has run, `detect_layout_all_pages` raises `LayoutDetectionFailed` naming the batch numbers and affected page count (`layout.py:266-274,306-319`) |
| `LayoutDetectionFailed` reaches `run_folder`'s per-document handler | the document is marked `status="error"` in `_index.json` and the run continues; called directly, the exception propagates unhandled (`pipeline.py:267-292,632-656`) |
| A page fails to render for Stage 2, its post-detection processing raises, or a crop fails to encode or write | logged and skipped; the page keeps its Stage-1-only data, and a written `Block` can still reference a failed crop (`layout.py:125-126,196-197`, `crops.py:75-89`) |
| `pages.json` or `sections.json` is unreadable, or a Stage 3 cache was built while `n_failed` was set, or the input path is neither a `.pdf` file nor a directory | treated as absent and rebuilt, deleted before the cache-hit check runs, or `run()` raises `ValueError` and `main()` exits with status 1 (`pipeline.py:60-62,170-189,536,654-656`) |
| No profile is active but a profile-gated function is called, or a profile is named after the stage was imported under another one | a `LookupError` propagates uncaught, or `resolve_profile` raises `SystemExit` (`page_text.py:41-43`; `profile.py:261-271,392-406,452-475`) |
| A page's transcription ends in a hole (a reply that stayed unreadable, one cut off twice, a request refused or not answered, a page that could not be rendered, an error of the stage's own), returns an empty markdown string, or more candidates need transcription than `max_pages` | a hole is counted in `pages_failed` and listed in `failed_pages` with its cause, an empty string in `pages_empty`, and the exit code does not change; a run with candidates over `max_pages` is truncated with `pages_missing_text` still reporting the true total (`page_text_without_layer.py:204-212`); unreachable through the CLI or `run()`, since `_fill_missing_page_text()` never passes `max_pages` (`pipeline.py:406-412`) |
| The vision server a page needs is not there, does not serve the model, has too small a window or refuses the page reply schema | the check `_assert_page_server` raises `PreflightError` before the first page that lacks its text; `run_folder` lets it through and `main` exits with status 1 (`pipeline.py:280-283,461-480,673-675`); a run in which no page lacks its text never asks |
| The profile lacks a sentence of `prompts/reading/phrases.json`, with `--transcribe-missing-text` | `LookupError` from `reading.phrases()` before the first document, with a traceback and a non-zero exit (`pipeline.py:646-649`) |
| `find_gutters()` cannot support a confident column split | returns `[]`; the page reads as a single column, or, under `column_layout="double"`, falls back to a hard centre split (`columns.py:158-267`) |

## Measured behaviour

- 30 pages in one Stage 2 batch asked for about 8 GiB and destabilized a
  third worker on a shared H100; `LAYOUT_BATCH_SIZE = 12` keeps that under
  about 3.5 GiB, since the forward pass is 6 percent of the stage
  (`docpipe/preprocessing/config.py:22-27`). The pass measures 4.7 of about
  80 ms per page; autocast is 1.15 times faster, a 0.7 percent stage-wide
  gain for a precision change on box coordinates, so `LAYOUT_AUTOCAST`
  defaults to off (`config.py:29-36`). Its 8
  mantissa bits make one representable step span several pixels on a
  roughly 1700-pixel page, enough to shift a crop's edge into neighbouring
  text, so Stage 2 casts `logits`/`pred_boxes` back to fp32 after autocast
  while leaving `out_masks`, its largest tensor, in the reduced dtype
  (`layout_model.py:176-196`).
- Real text columns measure an aligned-left-edge fraction of at least 0.90,
  labels scattered around a chart at most 0.43, the gap
  `column_edge_tolerance_pt`/`column_min_aligned_share` are set to separate. A bulleted list on one
  two-column page produced 0.71 against the 0.75 single-edge threshold;
  allowing alignment on one or two edges instead of one keeps it from
  reading across the gutter (`docpipe/preprocessing/columns.py:132-150`).
- 423 sections across 99 documents in a corpus snapshot carry Unicode
  Private Use Area glyphs from a symbol font; `drop_private_use_glyphs` drops
  them (`docpipe/preprocessing/config.py`).
- Over the 1,333 PDFs with text of four benchmark corpora, the test of a
  garbled page found two files: one garbled on all three pages by a shifted
  map (75 to 84 percent of the words broken) and one whose first 7 of 20
  pages are garbled (95 percent), which the letter count had let in. The ten
  tables of figures the letter count refused have no broken word at all
  (`docpipe/preprocessing/config.py`, comment on `garbled`). Counted over
  the blocks Stage 1 keeps, the three pages of the first held 20 to 29
  percent broken words and passed as readable, a footer kept and the rest
  dropped unread; over every block of their layer they hold 88 to 95
  percent, and the seven garbled pages of the second, none of whose blocks
  Stage 1 keeps, 100 percent (`docpipe/preprocessing/page_text.py`, comment
  in `_extract_page_text`).
- Captions run to a median of 8 words on the kwp corpus, 24 at the 99th
  percentile, so `caption_max_words` is 45 there
  (`profiles/kwp/rules.json`); scenarios panel descriptions and
  legends routinely run 60 to 150 words, so `caption_max_words` is 160
  there (`profiles/scenarios/rules.json`).
- Eleven plans in the heat-plan corpus carry no PDF text layer, together
  holding 1,270 tables and figures Stage 2 transcribed with no surrounding
  text (`docpipe/preprocessing/page_text_without_layer.py:1-8`). Treating the
  fallback's legitimate empty-page answer as a failure once reported 106
  broken calls for a run where none actually broke; `pages_empty` and
  `pages_failed` are counted apart to avoid that
  (`docpipe/preprocessing/page_text_without_layer.py:190-193`). Caption
  resolution's own measured behaviour is documented on
  [The parts every stage uses](core.md).

## Modules

`docpipe/preprocessing/pipeline.py` orchestrates Stages 1 to 3 for one PDF
or a folder of PDFs, and owns both resumable caches, the optional
text-fallback wiring (the check that asks the vision server before the first page
that needs it, and the line that says at the end which pages could not be read),
folder-mode indexing, and the command line.
Called directly through `python -m docpipe.preprocessing.pipeline`;
otherwise only `run_folder()` (calling `run_single()`) calls into it.

`docpipe/preprocessing/page_text.py` performs PyMuPDF `rawdict` text
extraction into `PageData`/`Block` objects, including hyphenation repair
and dominant-font measurement. Called by `pipeline.run_single()`.

`docpipe/preprocessing/rendering.py` renders pages as images: `render_page_to_pil()`
(called by `layout.py` and `page_text_without_layer.py`), `FITZ_LOCK` (which
every fitz call that renders or reads a page shares across threads), and the
worker-process pool behind `DOCPIPE_LAYOUT_RENDER_PROCS`, which also renders
the pages of the page index (`render_png`, `docpipe/inference/pages.py`).

Stage 2 is six modules. `docpipe/preprocessing/layout.py` runs the flow:
batches, prefetch, the crop writers, the heading and caption passes, and
`LayoutDetectionFailed`; called by `pipeline.run_single()`. A batch's crops
are encoded and written side by side, as many at once as a batch has pages
(`LAYOUT_BATCH_SIZE`), while the next batch runs through the model: PNG
encoding lets go of the GIL, and eight half pages at 300 dpi took 0.41 s on one
thread and 0.06 s on eight (2026-12-01); with one writer the crops of a batch
rich in tables took longer than the model's batch, which then waited for them.
`layout_model.py` loads PP-DocLayoutV3, builds its inputs, reads the
detections out of its output and filters them (thresholds, non-maximum
suppression, cross-class suppression). `layout_blocks.py` classifies the
detections of one page into suppression, title, caption, table and image
blocks (`process_page()`, `FootnoteTally`). `crops.py` cuts a crop out of its
page and writes it as PNG. `headings.py` promotes font-styled headings, and
`layout_captions.py` resolves captions.

`docpipe/preprocessing/sections.py` deterministically assembles
`PageData` into `Section`/`TableRef`/`FigureRef` objects: reading order,
header/footer stripping, title-driven section boundaries, placeholder and
caption resolution, and directory-section removal. Called by
`pipeline.run_single()` and `pipeline.rebuild_stage3_from_cache()`.

`docpipe/preprocessing/columns.py` finds text-column gutters on a page and
orders blocks column by column instead of by raw top-to-bottom position.
Called by `sections.build_sections()`, and directly by
`pipeline.report_columns()`.

`docpipe/preprocessing/page_text_without_layer.py` provides optional
vision-model transcription for pages with no usable PDF text layer, turning
a markdown reply into synthesized, `bbox_approx` text blocks on the same
`PageData`, and naming the pages it could not read, with the cause. It sizes the
page request (`page_request_tokens`) for the check that asks the server. Called
only from `pipeline._fill_missing_page_text()` when `--transcribe-missing-text`
is set.

Two more modules define the shapes this stage produces without a chapter
of their own: `models.py` (the dataclasses) and `config.py` (the
machine's constants; `page_text_without_layer.py` holds its own set outside it:
`PAGE_WORKERS` and `PAGE_RENDER_WORKERS`; the thresholds of the stage are rules,
among them `page_text_min_chars`, `transcribed_text_area` and
`page_transcribe_dpi`). Three cross-cutting modules this stage calls into are
documented on [The parts every stage uses](core.md): `docpipe/artifacts.py`,
`docpipe/captions.py` for `resolve_title()`, and `docpipe/profile.py`.

## Module reference

The docstring of each module of this stage, verbatim from the code and generated by `scripts/build_docs.py`. The chapter above is the account; this is the reference. Edit the docstring, not this page.

<details>
<summary><code>docpipe/preprocessing/pipeline.py</code></summary>

pipeline.py: Orchestrates the PDF preprocessing pipeline, Stages 1 to 3.

Stage 1 reads text blocks with PyMuPDF, as rawdict. Stage 2 runs PP-DocLayoutV3
to detect table and image crops, layout labels, and caption resolution. Stage 3
assembles sections and writes sections.json. LLM-based section refinement lives
in docpipe.refinement, not in this module.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/preprocessing/page_text.py</code></summary>

page_text.py: Stage 1. Extracts the text of every page with PyMuPDF, as
rawdict.

Text blocks are extracted per page and returned as PageData. Paragraphs are
deliberately not merged: Stage 2 suppression needs block boundaries precise
enough to match model-predicted boxes. Bboxes are [x0, y0, x1, y1] in points,
origin top-left, stored without coordinate flipping.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/preprocessing/page_text_without_layer.py</code></summary>

page_text_without_layer.py: Synthesizes text blocks for pages that carry
no usable PDF text layer.

Stage 1 reads the PDF's own text layer. Some plans have none: the
pages are vector graphics or images end to end, get_text returns
nothing, and every section Stage 3 assembles from them is a body of
bare [pNN_tbl0] markers. Eleven plans in the heat-plan corpus are
like that, together holding 1270 tables and figures that Stage 2
transcribed and that then had no text to explain them.

This module fills the gap at the level where it opens: a page's text
blocks. The page is rendered, one model call transcribes it, and the
reply becomes Block(type="text") entries on the same PageData every
other page carries. Stage 2, Stage 3, refinement, chunking and
embedding then run unchanged and read nothing about where the text
came from.

Each call does one job. Transcription is not cleanup: the model is
asked to read what is on the page and nothing else, and refinement
does its own work afterward, in its own calls. Asking for both at
once is how a model starts inventing the tidy version of a page it
cannot quite read.

The model call is an injected callable, so the loop, the thresholds
and the block synthesis are testable without a GPU.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/preprocessing/rendering.py</code></summary>

rendering.py: Renders the pages of a PDF as images, in this process or in
worker processes.

MuPDF is not thread-safe within a process: every fitz call that renders or
reads a page goes through FITZ_LOCK, and a page rendered here waits for it.
On 3,254 pages of the KWP corpus, one core took 0.125 s per page for Stage
1's text and Stage 2's two renders, 0.087 s of it the 300 dpi render for the
crops, while a whole page through Stage 1-3 took 0.150 s. A worker process
opens the PDF itself and renders whole pages exactly as `render_page_to_pil`
does, at the same resolutions, so the pages of a batch render side by side on
as many cores as the job has.

A worker imports only fitz and PIL, so it loads in a moment.

</details>

<details>
<summary><code>docpipe/preprocessing/layout.py</code></summary>

layout.py: Stage 2. Detects the layout of every page with PP-DocLayoutV3 and
turns it into tables, images, section titles and text suppressions for
Stage 3.

The open fitz pages from Stage 1 are rendered in batches, by the prefetch
thread or by worker processes (`rendering.py`), and the model's inputs of a
batch are built in that thread too, while the batch before it runs through
the model. Each page then goes through `layout_blocks.process_page`, and its
crops are encoded and written by a thread of their own (`crops.py`). Once
every batch has run, `headings.py` and `layout_captions.py` pass over the
whole document.

A batch whose pages never reached the detection model is reported as
LayoutDetectionFailed rather than left with text and no layout, so the
caller drops the document for the next run to retry.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/preprocessing/layout_model.py</code></summary>

layout_model.py: The PP-DocLayoutV3 model of Stage 2 and the boxes it
detects.

A detection passes a global confidence filter, then a per-class threshold,
then per-class non-maximum suppression and cross-class suppression among
table and image boxes, so one region never yields two crops.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/preprocessing/layout_blocks.py</code></summary>

layout_blocks.py: Turns the detections of one page into blocks.

Each surviving box becomes a text suppression, a saved table or image crop,
or a title or caption Block; classes outside those sets are ignored, since
the Stage 1 PyMuPDF text blocks already cover that content. The text in a
footnote box stays on the page, labelled `footnote` (owner decision
2026-11-17), and the document's log says how many text blocks and characters
that was.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/preprocessing/crops.py</code></summary>

crops.py: Cuts a table or image out of its page and writes it as PNG.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/preprocessing/headings.py</code></summary>

headings.py: Font-based heading promotion, a pass over the whole document
after Stage 2's batches. A plain text block becomes a section title when the
layout model missed it, using the document's dominant body font size as the
reference.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/preprocessing/layout_captions.py</code></summary>

layout_captions.py: Caption resolution, a pass over the whole document after
Stage 2's batches. It attaches the nearest caption-like block to each table
or image, first among the blocks the layout model labelled as captions,
then, within a fixed distance, among plain text; the claimed block is removed
from the page so it is not also read as section prose. What a caption looks
like is `docpipe/captions.py`.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/preprocessing/sections.py</code></summary>

sections.py: Stage 3. Assembles document sections deterministically
from pages that carry the layout labels Stage 2 attached.

Walks every block in reading order. A block labelled as a section
title opens a new Section; a table or figure block becomes a
TableRef or FigureRef plus a [block_id] placeholder in the section
content; plain text is appended as prose. Reading order across a
multi-column page is settled first, by columns.sort_pages.

Two passes run before assembly. strip_running_headers drops text
blocks whose page-number-normalized text recurs in the same header
or footer band on enough pages to be a running header or footer,
without touching a section title. drop_directory_sections removes
table-of-contents, list-of-figures and index sections by scoring how
much of a section's text is directory-listing entries, while keeping
a section that still references a real table or figure and routing a
bibliography title to the Stage 4 literature path instead of
dropping it.

A footnote at the foot of a page (a text block Stage 2 labelled
`footnote`) stands on a line of its own after the text of its page, a
text segment marked `"footnote": true`. Where the page's text breaks off
in a sentence that runs on to the next page, the footnote waits for the
end of that sentence, so no sentence is cut by it (owner decision
2026-11-17: "wir sollten die Fußnoten behalten"). Where a page's text
ends a sentence, the sentence rules of the flow say (`sentences.closes`,
owner request 2026-11-28).

A table's or figure's caption is settled during assembly, where the
section text and its placeholder are both available: resolve_title
(docpipe.captions) chooses between the caption block Stage 2 attached
by distance and a nearby sentence in the section text, for plans
whose tables carry a rounding footnote that would otherwise be read
as the caption.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/preprocessing/columns.py</code></summary>

columns.py: Determines reading order on a page with more than one
text column.

Sorting blocks top-to-bottom, then left-to-right is correct for a
single column and wrong for two: it reads across the gutter and
interleaves the columns line by line, which scrambles the text
beyond repair downstream.

Gutters, the vertical strips that text stays out of, are found
first; the page is then read column by column. A block that crosses
a gutter (a full-width heading, a wide table) is a spanning block: it
ends the columns above it and starts new ones below it, matching how
such a page is read.

The number of columns is not assumed. Two is the common case in a
report, but slide-style pages run to three or four columns, and a
wrong split is as bad as no split at all.

Author: Felix Vossel

</details>

[Back to the index](../README.md)
