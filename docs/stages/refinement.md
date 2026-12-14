# 4. Repairing the text

## Purpose

Stage 3 (`docpipe.preprocessing`) builds `sections.json` mechanically
from PyMuPDF text extraction and PP-DocLayoutV3 layout boxes; its
cleanup pass already strips repeated header and footer lines and drops
obvious directory pages (see [Preprocessing](preprocessing.md)). What survives that
pass is the kind of defect a fixed rule cannot resolve reliably: a caption
on the wrong table, a heading split across a page break into two
sections, an unstructured bibliography, an ALL-CAPS title. Stage 4
hands each document's sections to an LLM, in windows, to resolve those
cases (`docpipe/refinement/refine.py`). The same call also cleans
text-level artefacts: broken hyphenation, leaked headers and footers,
garbled Unicode. The scenarios profile's prompt adds one case by
example, a preprint's line numbers landing inside a sentence: a number
counting up line after line is removed, one the sentence itself states
stays. Since 2026-11-17 the prompts of both profiles also name the footnote of a
page, a line that opens with its mark (such as ¹, * or a small number) and
explains a word or number of the text: it is content and not debris, so it stays
as it stands on a line of its own, never removed and never joined to the text
around it. This holds for the corrections variant of the prompt too. A document
refined under an older prompt is redone with `--force-stale`, since the prompt
hash moved; without it the old refined sections are served from cache and keep
no footnote lines.

The front matter of the first page and of the title page (title, authors, affiliations, the journal line with volume and year, the DOI, dates and the copyright line) is never refinement's to remove: the prompts say so, and `_apply_actions` refuses a `remove` for any section that starts on either. A section of a page that the publisher, a repository or the download put in front of the publication (a journal's "You may also like" and "To cite this article" page, a publisher's or archive's cover, an accepted-manuscript cover) leaves the sections whole through the action `cover`: text, heading, tables and figures, on the first page and before the first heading too, where `remove` is refused by the front matter, synthetic heading and pictures guards. It does so only where the reply names, under `cover_line`, a line of the section that shows this and that line stands in the section's heading or text character for character (`shows_cover`); a section marked `cover` without such a line is kept like any other. A cover is set aside, not deleted: `sections_refined.json` keeps it under `cover` (`docpipe.artifacts.COVER_KEY`), the merge carries it into `document.json`, and the database keeps it as a row of `Covers`, which nothing embeds, searches or reads for values (owner decision 2026-12-14: the scenario run of 2026-11-28 dropped 288 sections as covers, among them the opening text, author lines and the own titles of 21 of 152 publications). Only the scenarios profile's Stage 4 prompts name it, so KWP's Stage 4 is unchanged (owner decision 2026-11-14: 24 of 164 scenario PDFs begin with such a page, which Stage 4 could not remove on page 1, and two papers were read under the title of a third). The first page is the lowest page any section carries; the title page is the page of the detected document title, which stage 3 hands on as `title_page` in `sections.json` (`_front_pages`). Both count because a cover can stand before the title page, and because the layout detection marks a heading far into a report as its title in 8 of the 164 documents of the scenarios corpus; a `sections.json` without the key protects the first page alone.

Stage 4 also enforces the size limit the embedding step needs: a
retrieval chunk is one section and one vector, so a section long enough
that its embedding no longer represents one topic, or long enough to
exceed the embedding model's token limit, must become several before
reaching chunking. That cut (`docpipe/refinement/split.py`) is asked of
the model but performed mechanically, at segment boundaries, so nothing in
the split text is rephrased, dropped, or invented. Skipping Stage 4 leaves
both jobs undone; its two downstream consumers cope with that
differently (see Position in the pipeline).

## Position in the pipeline

| | |
|---|---|
| In | `results/sections.json`, written by [Preprocessing](preprocessing.md) (Stage 3) |
| Out | `results/sections_refined.json`, `results/refinement_report.json`, `results/.prompt_versions.json`, and `results/sections_refined.partial.json`: in place of the first while a window the server did not serve is outstanding (that pass leaves the report as it is), and beside it while a window of the output is a hole |
| Resumes on | the presence of `sections_refined.json` with no `sections_refined.partial.json` beside it; a partial file is resumed window by window, asking only the windows it holds no reply for (not served, or a hole); `--force` redoes every candidate document, `--force-stale` only those whose prompt hash no longer matches |
| Needs | a model server reachable at `LLM_BASE_URL` (an OpenAI-compatible one, or a hosted API chosen with `LLM_PROVIDER`; see [the provider layer](providers.md)) that takes the stage's reply schemas as the `response_format` of a request, checked before the first document by `assert_serving` |

Stage 4 follows Stage 3's structuring pass and precedes two consumers
that treat `sections_refined.json` differently. [Visuals](visuals.md)
(Stage 5) prefers it but falls back to `sections.json` when absent
(`_resolve_input` in `docpipe/visuals/pipeline.py`), so the two stages
can run against separate model servers without waiting on each other.
[Chunking](chunking.md)'s merge step has no such fallback and requires
`sections_refined.json` outright (`docpipe/chunking/merge.py`), so an
unrefined document is not a merge candidate, and `merge_batch` names such
documents in one warning. The stage imports no GPU
library; its only external dependency is the `openai` client reaching
`LLM_BASE_URL`.

## Method

### Preflight and caching

`run()` calls `assert_serving` once, before the first document, with the
worst case one window could cost (`max_request_tokens()`); an undersized
or wrong server stops the run at once rather than letting individual
requests fail mid-batch. The same call puts every reply schema the stage
will send to the server once, as the stage will send it (`reply_shapes()`:
`refined_sections`, built from a sample section of the shape Stage 3 writes
(or the edit list's schema in edit mode), and `section_cuts`;
`assert_reply_schemas` asks one request of 32 tokens per schema). The stage
asks for JSON in no other way, so a server that refuses a schema with a 4xx
other than 429 would refuse every request of the run, and the run ends with
exit 1 before the first document. A server that does not answer the probe
(busy, down, a 5xx, a 429) gives no verdict, and the run goes on. `main`
also reads the profile's reading sentences (`prompts/reading/phrases.json`) before the first document
(`reading.phrases()`, after `--print-context-budget`, which asks nothing of
the model): a profile that lacks one of the sentences ends the run there
with a `LookupError`, not in the middle of the first document.

`max_request_tokens()` is the worst case of one window: the prompt, a full
window of maximum-size sections, the whole section before it as context and one
largest reply (`largest_reply_tokens()`). That reply is the rule `reply_tokens_ceiling` tokens (16,384
by default; the setting `REFINE_REPLY_CEILING` wins over the file) in window mode and `LLM_MAX_TOKENS` tokens (8,192 by default) in
edit mode, whose replies are sized by that setting and not by the window. It
prints the number for the profile in force.
`assert_serving` checks the served window against it and keeps the window for
the run (`llm_preflight.served_window`; none where the server reports none, or
where no preflight ran). What the window holds beyond the budget is what a unit
that was cut off and cannot be split is asked once more with (see The LLM call).

When `results/sections_refined.json` exists,
`run_single` compares its recorded prompt hashes against the prompts now
in use with `prompts.check`: a moved hash sets `force` under
`--force-stale`, otherwise it only logs a warning. `run_single` always
calls `run_refine`, and it is `run_refine`, not `run_single`, that reads
that file back without calling the LLM whenever it exists, `force` is
false and no partial file sits beside it (see A window the model could not
read and A window the server did not serve), so an unforced stale prompt is
still served from cache. `prompts.record` writes the new hashes once a pass
finishes.

### Splitting oversized sections

Before any window is built, `refine_sections` calls `split_oversized`.
`needs_split` flags every section over the rule `section_max_words` words;
`_rebuild_matches` then checks that its `segments` still reproduce its
`content` exactly, the precondition for a safe cut along a segment
boundary. `_ask_all_cuts` fires every document's split requests at once,
concurrently, before the refinement windows are dispatched. The model sees only
the section's title and `outline()`, one numbered line per segment with its
whole text, and answers with cut positions and part titles; `split_section` applies them,
and `_enforce_max` re-cuts any part still over the limit, subdividing an
oversized segment with `_subdivide_segments` when there is no boundary to
cut on. A section whose provenance no longer matches its content is left
whole, with a warning, rather than cut at a guessed position. A resumed
pass skips this step: its sections are the ones the unfinished pass cut.

The request is read like a window's: the schema `section_cuts` is its grammar,
the reply is exactly one object with a `cuts` list, and a reply that is not
that is asked again with its cause named. A reply that was cut off is asked
again for half of the outline, since the outline has one line per segment:
`_ask_range` asks for the first and the second half of the segments, the
second half keeping the numbers its segments have in the section, and joins
the cuts with the cut between the halves; an outline of one segment has no
halves and is asked once more with more room, by the rule for a unit that
cannot be split (see The LLM call), counted from `split_max_tokens()`. A reply
that stays unreadable, a request the server refused, a reply cut off again, a
served window that leaves no more room, or a half that is itself a hole makes
the cut a hole: the
section is cut mechanically at even word counts, and the report names it
under `mechanical_cuts` with the cause. An answer of no cuts at all is an
answer, and no hole. A split request the server does not answer is asked
again like a window's, and a pass whose cut stays unanswered ends without
output (see A window the server did not serve).

### Windowed dispatch

`refine_sections` groups the bounded sections into consecutive windows of
the rule `refine_window_sections` and submits each to `_ask_window`, which calls `_call_llm`, on a `ThreadPoolExecutor`
with a thread for each window, up to the places of the run (`refine.places`,
`docpipe.inflight`): the requests of every document of a `--batch` run hold
one of `DOC_PARALLEL` times `LLM_NUM_PARALLEL` places while they are out, so
the server never gets more at once than it did, and a document left alone at
the end of a run uses every place, not only its own share (before
2026-12-01 each document had `LLM_NUM_PARALLEL` of its own, and the scenario
rebuild ran its last 20 minutes with 2 to 5 requests open). `run_batch` takes
the documents largest first, by the bytes of their `sections.json`. Every window but the first also receives
`prev_ctx`, the previous window's last section shown whole and read-only, so the
model can recognise a heading split across the boundary and mark the new
window's first section `merge_into_previous` instead of a new section. A window
that does not fit the served window with its context and its reply is asked in
halves (`_window_fits`), and a split request whose outline does not fit is
outlined in two parts at a block boundary, the cuts joined (`_ask_halves`). Both
checks (`refine._fits_window`, `split._outline_fits`) go through
`llm_preflight.stage_fits`: the window the server reported at the preflight, the
frame from the server's own chat template, the texts bounded by their UTF-8
bytes and counted by the server's `/tokenize` only where the bytes do not fit,
and the reply room taken off (see [core](core.md)).

### The LLM call

`_call_llm` strips `segments` and `pages` from the payload before it is
sent (the model must not see or rewrite them) and, in edit mode, adds
each section's index and reduces its tables and figures to `id` and
`caption` only. The reply schema is the `response_format` of every
request, on every provider (`providers.grammar`): `replies.window`, built
per window from the keys its sections carry, or `replies.CORRECTIONS` in
edit mode. `reading.read` takes the reply as exactly one JSON object with a
`sections` list, and as nothing else: no code fence or `<think>` block is
stripped, no object is cut out of surrounding text, no bracket is closed,
and nothing is salvaged from a reply that was cut off (see [the parts every
stage uses](core.md)). The stage checks no more of the list than that it is
one; an entry that is no object is dropped before the window is assembled,
and a list with no object in it (an empty one too) is a hole named
`wrong_shape`.

A reply that is not that object is asked again, up to the rule
`refine_max_attempts` attempts in all, with `_backoff` between them (`min(2 * attempt, 10)`
seconds). The next request is the original one, then an assistant turn with
the whole bad reply, then a user turn
that names the cause in the profile's words (`prompts/reading/phrases.json`; the
place and the message only, as the reply is in the request once) and repeats
the shape that was asked for. Where that request does not fit the served window,
the original request is asked anew with the cause named in one sentence
(`reading.again`, `_reask`). The cause is one of:

| cause | the reply was |
|---|---|
| `reasoning_only` | without text, the answer having gone into the reasoning |
| `empty` | empty |
| `no_object` | text with no `{` in it |
| `syntax` | text with a `{` from which no complete object can be read; the position of the break is named |
| `outside_text` | one well-formed object with text before or after it |
| `not_an_object` | well-formed JSON that is a list, a string or a number |
| `missing_key` | an object without `sections`, or with a `sections` that is no list |
| `cut_off` | not readable, and ended at its token limit (no sentence: see below) |

A reply that was cut off (`finish_reason` is `length`) has no sentence and is
never asked again as it stands. `_call_llm` returns a hole, and `_ask_window`
answers it. A window of several sections is asked again as its first half
and its second half, by sections, and a half that is cut off is halved the
same way; the second half is given the last section of the first as its
context, which is what the next window would see. A unit that cannot be split
(a window of one section, and in a cut request an outline of one segment) has no
halves and is asked once more, once, with more room (`again`). The token limit of
that attempt is the smaller of twice what the request asked for and the largest
reply the budget counts plus what the served window holds beyond the budget:
`min(2 x asked, reply + window - budget)`, in tokens (`further_room` in
`refinement/config.py`, which asks `llm_preflight.further_room`;
`refine._further_tokens` logs both numbers). The window is the one the server
reported at the preflight. Where it is not known, because the caller ran no
preflight or the server reports none, the limit is twice what the request
asked. Where the window leaves no more room than the request already had, the
unit is a hole `cut_off` at once, no second request is sent, and the log names
the served window in tokens. A second cut-off is a hole `cut_off`. The reply
that was cut off is not used. Parts that were all read are laid end to end and
the window is assembled as one that was never cut; when a part is a hole the
window is assembled part by part (`Halved`).

A 4xx status other than 429 is not retried, since an identical retry would be
refused identically; the window is a hole `refused`. A "maximum context
length" error says so at error level, since the window then stays unrefined.
429, 5xx, connection and timeout errors are retried with backoff. An error of
the stage's own while it reads the reply is a hole `error`, with the
traceback in the log, and is not retried.

The sampling temperature and the reply budget are read before the retry
loop and outside its `try` (`refine.py:367-380`). Read inside it, a setting
that cannot be read would fail every attempt and end as `NOT_SERVED`, as if
the server had not answered; read outside it, the call raises, and the
dispatch loop makes the window a hole `error` (`refine.py:1093-1100`). `main`
therefore reads `llm_temperature()` and `llm_max_tokens()` once, right after
the profile is resolved (`docpipe/refinement/pipeline.py:268-272`), so an
unparseable value ends the run at the start and does not fail inside every
request.

### A window the model could not read

A window whose attempts all ended on a reply that could not be read, whose
request the server refused, that was cut off with no more room to give, or
whose reading failed in the stage's own code is a hole (`reading.Hole`), and
its cause is one of the causes above plus `refused` and `error`. The window
keeps its original sections verbatim, `_action` stripped (of a window asked
in halves, only the part that is a hole), and is listed in `failed_windows`
of the refinement report with that cause. The stage still writes
`sections_refined.json`, with that text in place of the refined text: the
output alone cannot tell such a window from one that needed no change, the
report can.

`results/sections_refined.partial.json` stays beside the output for as long
as a window is a hole. It holds the sections as the pass cut them and the
replies of the windows that were read, and no reply for the holes. A plain
run finds the partial file beside a final file, so it does not take the
final file as a cache hit: it asks exactly the windows the report lists and
no other, does not cut the sections again, and replaces the output when it
is done. The partial file goes when no window is left as a hole. A window
whose list held no section (`wrong_shape`) is asked again too, and so is a
window asked in halves of which only one part is a hole: the report lists the
sections of that part, the next run asks the whole window. The key check
below applies as it does to an unserved pass. `docpipe status` counts a
document with a partial file beside its output as not refined, `docpipe
estimate` counts only the windows the partial file holds no reply for, and
`--force` resumes it like any unfinished pass.

A hole changes no exit code: a document whose windows are holes is written and
is a success to the run. The run says so once, in the units each number counts, at
its end: `Stage 4: 3 window(s) (7 section(s)) in 2 document(s) kept their
original text; hole(s) by cause: cut_off 2, syntax 1`. A request the server did
not serve still ends the run non-zero, as it did.

### A window the server did not serve

`_call_llm` ends one of three ways. It returns the parsed sections; or it
returns a hole, above; or it returns `NOT_SERVED`
(`docpipe/refinement/refine.py:102`) when its last attempt got no answer at
all: no connection, a timeout, a 429 or a 5xx. The last attempt decides: a
503 followed by replies nobody can read is a window the model got and could
not do; the other way round it is a window nobody answered. A `NOT_SERVED`
window cannot be told from one that needed no change, so `refine_sections`
raises `Unfinished` before it assembles anything (`refine.py:1102-1109`).

`run_refine` then writes no `sections_refined.json`. The sections as cut,
the usable replies by window index and, as `total_windows` and
`unserved_windows`, the number of windows and the 1-based numbers of those
the server did not serve go to `results/sections_refined.partial.json`
(`refine.py:1412-1419`). `refinement_report.json` is not touched: it
describes the refined output beside it, and this pass wrote none. An error
is logged and the call returns `None`, so `run_batch` counts the document
as failed and `main` exits 1; `prompts.record` is not called
(`refine.py:1404-1424`). The next run, forced or not, reads the partial file
(`_read_partial`; one that cannot be read counts as absent), does not cut
the sections again and asks only for the windows without a usable reply
(`refine.py:1352-1353`, `1386-1391`). It does so only if the unfinished
pass agrees with this one: `_partial_key` hashes the input sections (after
`run_refine` has stripped `source_text` from their tables, before the key is
taken), the prompt hashes (`prompt_ids()`), the rule `refine_window_sections` and the model name
`LLM_MODEL` (`refine.py:1372-1375`, `1453-1461`). On a mismatch the partial
file is deleted with a warning and the pass starts over, an existing
`sections_refined.json` being served from cache unless `--force` is given
(`refine.py:1377-1385`). A `sections_refined.json` from an earlier pass
stays in place until a pass finishes, and a finished pass with no hole left
deletes the partial file (`refine.py:1441-1445`).

The cut of an oversized section is the other request whose outage ends a
pass. `_make_splitter` asks again while the server does not answer, up to
`refine_max_attempts` attempts with the backoff a window gets, and raises
`split.NotServed` when it stays that way (`refine.py:911-988`,
`docpipe/refinement/split.py:59`). A refused request (a 4xx) or a reply that
stays unreadable is a hole and falls back to the mechanical cut at once
(see Splitting oversized sections), and `NotServed` is raised out of `_ask_cuts`
(`split.py:227-243`), not turned into a mechanical cut. `refine_sections` turns it into
`Unfinished(None, {}, [], 0)` (`refine.py:1043-1048`), and `run_refine` then
writes nothing at all, neither a refined output nor a partial file, logs an
error and returns `None` (`refine.py:1405-1409`). The next run starts with
the cut. Nothing is kept because a section cut mechanically for the want of
an answer would keep those cuts: the windows of a partial are cut from the
sections as they were split, and a resumed pass does not cut again. A pass
that was not served after the cut was made keeps the sections as cut and the
cuts the model did not place (`mechanical_cuts`), which a resumed pass does
not cut again and so could not find out.

### Materialising an edit-mode reply

When the rule `refine_return_corrections` is on, the model returns
find-and-replace edits instead of a rewritten section, and
`_materialise_corrections` rebuilds each output section from the
original, not the reply: every section starts as itself, and only what
the reply supplies (a title, a caption, an edit list) is applied on top.
`apply_corrections` (`corrections.py`) checks each edit before applying
it (see Failure modes for what gets one refused); a rejected edit is
dropped and logged, the original passage kept.

`corrections.locate` finds the quoted text as it reads: whitespace, a
word broken at the end of a line (a hyphen or soft hyphen followed by
whitespace, also broken one letter off, so "struct- ure" finds "struc-
ture"), a hyphen between two letters, and the typographic form of quote
marks and dashes do not count. Letters, digits and other characters must
be equal and in the same order; whitespace between two digits counts,
since it parts two numbers. The text must still stand exactly once, else
the edit is refused as ambiguous. An edit goes to the section of the
window whose text it quotes: the section its reply named first, else the
one other section of the window where the text stands once. An edit that
quotes only a title or a caption is no text correction, because the reply
gives titles and captions in their own fields; it is logged once per
section at INFO and not counted as refused. An edit that quotes only the
section before the window, which the request shows read-only as context,
stays refused, and the log says so. In the request each section's `index`
stands first, before its text, as the prompt's example shows; when it
stood after the text, 994 of 36,337 corrections of one scenarios run
named another section than the one they quoted. Replaying those 36,337
corrections: 30,183 were applied before; the rule above applies 1,000 more
as they read and 838 more in another section of the window, and 1,006 that
quote a title or a caption are no longer reported as refused.

### Reattaching page provenance

`_thread_provenance` restores `segments`, and from them `pages`, onto the
LLM's cleaned output before `_apply_actions` runs, since
`merge_into_previous` needs a kept section's segments already attached. A
same-length, positionally-consistent window (`_positional_consistent`)
reattaches one-to-one; otherwise `_redistribute_segments` re-homes each
input segment onto whichever output contains it: a table or figure by its
globally unique block id, a text segment by whichever output's tokens
contain most of it, ties broken toward the output already holding its
own page. An unmatched text segment, or an unmatched table or
figure segment on a shrink, is dropped rather than attached to an
arbitrary survivor that would then cite a page it does not hold; on a
split, an unmatched table or figure segment instead gets a best-effort
home at the nearest surviving output.

### Applying the model's actions

`_apply_actions` reads each section's `_action`, once its provenance is
reattached. `remove` drops the section unless it still carries tables or
figures, in which case the removal is refused and the section kept with a
warning. It is refused too for the text before the first heading (the
rule `front_section_title`): the head of the first page, a journal line
and often the title with it. The text of a removed section goes, its heading stays behind as
a bare heading for the cleanup below to hand on, since a contents page or
an authors' block can be headed by the document's title; the rule
`front_section_title` is not a heading of the document and is not kept.
`merge_into_previous` folds a section's content, tables,
figures, and segments into the previous kept section (never into a heading
left behind by a removal), whether that
section came from the same window or, via `previous_kept`, the window
before it. `cover` sets the section aside whole into the list `_apply_actions` is given (`covers`), tables, figures and heading included, where it is the first page or the text before the first heading, provided the line its reply names under `cover_line` stands in the section character for character (`shows_cover`); otherwise the section is kept. The guards that refuse `remove` do not apply to it. `refine_sections` hands the covers of all windows to its caller (`aside`), their pages and titles finished like those of the refined sections, and `run_refine` writes them under `cover` beside `sections` where there are any. The scenarios refinement prompt tells a cover by what a publisher, a repository or a download put there: "To cite this article", "You may also like", "Related content" over other articles, "This content was downloaded from", an archive's notice such as "Originally published as", an accepted manuscript's PII and "Please cite this article as"; the publication's own cover or title page is none, nor are its title, authors, abstract or highlights, and a section without such a line of its own is none (owner decisions 2026-11-14, 2026-11-24 and 2026-12-14). `keep` and `replace` pass the section through as is.

### Cleanup and reporting

Once every window is assembled, `_reattach_media_bbox` restamps each
table's and figure's `bbox` from the Stage 3 input, since the model
re-emits those objects and may drop or alter the field. A section that
is a heading and nothing else, such as a paper's title set apart from
its authors, hands that heading to the next section, as the first line
of its text and followed by that section's own heading
(`_fold_bare_headings`), so the title stays readable and quotable and a
title broken over several headings reads in its order. Sections left with no content, tables, or figures are then
dropped (`_is_empty_section`); a heading with no text after it, or one
before a literature list, goes with them.
The model can undo the cut that came before it: it merges the parts of a
split section back together, and it rewrites a literature list as BibTeX,
which names every field and makes the list about half as long again. So
`_hold_to_limit` holds every refined section to `section_max_words` once more,
with no model (`split.cut_to_limit`): a literature list after whole entries,
other text where a line ends, else where a sentence ends (`sentences.ends`, as
the harvest's numbered lines: the rules `sentence_marks`, `sentence_closers`,
`sentence_openers`, `sentence_starts` and `abbreviations` decide, so a cut stands
only before a sentence start and never after an abbreviation), else after a run of
words, so that no word is changed or lost, aiming at half the limit as
`_enforce_max` does. Each part keeps the title and the tables and figures its
text marks. Its segments follow its text in order and at its share of the way
through (`split._spread_segments`), a text segment across a cut being cut
there as well, since the refined text no longer rebuilds them word for word.
`_finalize_pages` recomputes each section's `pages` from its segments and
media; `_backfill_empty_pages` gives a still-empty one its nearest
neighbour's page rather than leaving it uncitable. With
the rule `clean_titles`, `_normalize_title` strips leading numbering
prefixes and capitalizes an ALL-CAPS title word-by-word (first letter
kept, rest lowercased; short acronyms excepted). `_report_dropped_text`
then compares input and output text by word-shingle overlap, logging the
count and size of every section that vanished, naming only the largest
six; a falling count is not itself a fault, since removing an index or an
abbreviations list is expected here.

## The request log

The stage writes a request log for each document, `refinement.trace.jsonl.gz` in
the document's folder, in the line form of the harvest's trace: one event per
line, each request as sent with what came back, a repeated text as a piece
(`trace.open_stage`, `trace.working_on`, `trace.stage_request`; the rule
`trace_on` switches it). Its events name the document by its folder, and
their kinds are the stage's own (`refine_ask`, `split_ask`): the trace record
schema (`schema.trace_schema`) describes the harvest's events, not these. Its
head names the stage, the code, the profile, the model and the text of every
prompt as the run read it (`trace.stage_head`), and each request names what its
messages are made of (`made`: the prompt files and the values that filled them,
`prompts.composed`, `prompts.values_in`). The editor's Prompts tab previews and
tries these requests (see [the editor](editor.md)).

## Data model

`sections_refined.json` is `{"sections": [...]}`. Each element:

| field | type | notes |
|---|---|---|
| `title` | string | `"[LITERATURE]"` marks a converted bibliography |
| `content` | string, or list of strings | a list only for a `[LITERATURE]` section, one BibTeX entry per item |
| `page_number` | int or null | the section's first page |
| `pages` | list of int | every page the section's segments or media touch |
| `tables` | list of objects | `id`, `path`, `caption`, `page_number`, `bbox` |
| `figures` | list of objects | same shape as `tables` |
| `segments` | list of objects | `page`, `kind` (`text`, `table`, or `figure`), and `text` or `ref` |

A table's or figure's `id` is the block id a placeholder such as
`[p5_tbl0]` refers to; the placeholder survives refinement verbatim, the
only anchor `_thread_provenance` has between an input segment and the
output section that ends up owning it.

`sections_refined.partial.json` exists while a pass is unfinished (a window
the server did not serve; there is no output beside it then) and while a
window of the output is a hole (it sits beside the output):
`{"key": ..., "sections": [...], "total_windows": N, "unserved_windows":
[...], "mechanical_cuts": [...], "windows": {...}}`. `key` is the hash
`_partial_key` computes over the input sections, the prompt hashes,
the rule `refine_window_sections` and `LLM_MODEL`; `sections` are the sections as cut;
`total_windows` is the number of windows of the pass and `unserved_windows`
the 1-based numbers of those the server did not serve (empty beside an
output); `mechanical_cuts` are the sections whose cut the model did not
place, as in the report; `windows` holds the replies of the windows that
were read by 0-based window index, and none for a hole
(`REFINEMENT_PARTIAL_JSON`, named in `docpipe/artifacts.py`). A file written
before `mechanical_cuts` was recorded has no such key, and a resume reads
that as none recorded. The file is written through `clean_data`
(`refine.py:1412-1419`).

`refinement_report.json` is written by every pass that finishes, whether or
not anything failed: an empty `failed_windows` list means the pass checked
and found nothing wrong, while a missing file means nobody has looked yet.
A pass that does not finish leaves the report as it was, and the partial
file carries what the report would not. Its shape:

| field | type | notes |
|---|---|---|
| `total_windows` | int | windows attempted for this document |
| `failed_windows` | list of objects | one entry per window, or per part of a window asked in halves, that kept its original text |
| `mechanical_cuts` | list of objects | one entry per section cut mechanically because the model's cut was not read |

Each `failed_windows` entry carries `window` (1-based), `reason` (the cause
of the hole: `cut_off`, `reasoning_only`, `empty`, `no_object`, `syntax`,
`outside_text`, `not_an_object`, `missing_key`, `wrong_shape`, `refused` or
`error`; a report an earlier version wrote has `no usable reply` or `no usable
sections` instead), `sections` (0-based indices into the pre-refinement
list) and `titles` (each truncated to 80 characters). Each `mechanical_cuts`
entry carries `title` and `why`, a cause of the same kind.

`.prompt_versions.json` is written by `docpipe.prompts.record` and maps a
prompt id to its sha256, for the prompts of `prompt_ids()`: `refinement/refine` or
`refinement/refine_corrections` per the rule `refine_return_corrections`, plus
`refinement/split`, `refinement/split_user` and `refinement/window_context` (see [Artifacts](../artifacts.md) for every stage's
file layout).

## Configuration

| name | kind | default | effect | where read |
|---|---|---|---|---|
| `LLM_BASE_URL` | env, string | `http://localhost:8000/v1` | the OpenAI-compatible endpoint the stage calls | `config.py` |
| `LLM_MODEL` | env, string | `Qwen/Qwen3.5-122B-A10B-FP8` | model name checked against the server's served models | `config.py` |
| `LLM_API_KEY` | env, string | `EMPTY` | sent as the API key; ignored by vLLM | `config.py` |
| `LLM_TIMEOUT` | env, seconds | `180` | per-request timeout of the OpenAI client | `config.py` |
| `LLM_NUM_PARALLEL` | env, int | `8` | each document's share of the places its run's requests hold: `DOC_PARALLEL` times this many requests are open at once at most, which one document may use alone | `config.py`, `refine.places` |
| `DOC_PARALLEL` | env, int | `8` | documents refined concurrently in `--batch` mode, the largest first | `docpipe/inflight.py`, `pipeline.py` |
| `refine_max_attempts` | rule, whole | `4` | attempts at one request (a window, a cut of a section; stage 6's sentence request too), a re-ask after an unreadable reply included | `refine.py`, `chunking/context.py` |
| `refine_window_sections` | rule, whole; the setting `REFINE_WINDOW_SIZE` wins | `3` | sections sent to the LLM per call | `refine.py` |
| `split_long_sections` | rule, switch | on | whether oversized sections are split at all | `config.py` |
| `section_max_words` | rule, whole | `1000` | threshold above which a section is split | `split.py` |
| `section_target_words` | rule, whole | `600` | size a split aims each part at | `split.py` |
| `split_min_part_words` | rule, whole | `100` | fewest words of a part; a cut that leaves less is dropped | `split.py` |
| `split_temperature()` | prompt front matter, float; the rule `split_default_temperature` where it names none | `0.1` (both profiles) | sampling temperature for the section-split LLM call | `split.py` |
| `split_max_tokens()` | prompt front matter, int; the rule `split_default_max_tokens` where it names none | `1024` (both profiles) | reply token ceiling for the section-split LLM call | `split.py` |
| `clean_titles` | rule, switch | on | whether the prefix strip and ALL-CAPS capitalization run; `title_number_patterns`, `title_shout_min_letters` and `title_acronym_max_letters` say what they take | `refine.py` |
| `refine_return_corrections` | rule, switch; the setting `REFINE_RETURN_CORRECTIONS` wins | off | switches the reply from a full rewrite to a find-and-replace edit list | `config.py` |
| `corrections_max_shrink` | rule, number | `0.3` | ceiling on how much edit mode may shrink a section | `corrections.py` |
| `reply_tokens_ceiling` | rule, whole; the setting `REFINE_REPLY_CEILING` wins | `16384` | ceiling on one request's reply token budget; the context budget counts it once, as the largest reply, see Preflight and caching | `config.py` |
| `tokens_per_word`, `reply_headroom` | rules, numbers | `3.0`, `1.35` | the over-estimate of tokens per word and the factor a reply is expected to exceed its window by, for `reply_tokens()` and the budget | `config.py` |
| `keep_sections_with_media`, `keep_opening_section`, `keep_front_matter`, `drop_cover_pages`, `fold_bare_headings` | rules, switches | on | the guards of a removal, the cover action and the folding of bare headings | `refine.py` |
| `LLM_TEMPERATURE` | env, float, or the prompt's front matter; the rule `refine_default_temperature` where there is none | `0.1` (both profiles) | sampling temperature, read by `llm_temperature()`; `main` reads it once at the start, so an unparseable value ends the run there | `config.py` |
| `LLM_MAX_TOKENS` | env, int, or the prompt's front matter; the rule `refine_default_max_tokens` where there is none | `8192` (both profiles) | floor for the reply token budget on small windows, read by `llm_max_tokens()`, which `main` also reads once at the start | `config.py` |
| `--force` | CLI flag | off | ignores an existing `sections_refined.json` and re-refines | `pipeline.py` |
| `--force-stale` | CLI flag | off | re-refines only documents whose recorded prompt hash changed | `pipeline.py` |
| `--print-context-budget` | CLI flag | off | prints `max_request_tokens()` and exits, for sizing the server's `--max-model-len`; asks nothing of the model and needs no profile sentence | `pipeline.py` |
| `--profile` | CLI flag | `$DOCPIPE_PROFILE` | names the profile whose prompts the run reads and whose `processed_dir` is the default input path; the stage refuses to run without one, since it has no prompt of its own | `pipeline.py` |
| `--log-level` | CLI flag | `INFO` | logging level: `DEBUG`/`INFO`/`WARNING`/`ERROR` | `pipeline.py` |

`LLM_SCHEMA` does not govern this stage: its reply schemas are sent with every
request, on every provider, and there is no value that turns that off. Neither
current profile sets `refine_window_sections` in its rules (see
[Profiles](../profiles.md)), so both run at the default of 3. Flipping
`refine_return_corrections` changes which prompt id `prompt_ids()` names, so
a document cached under the other mode reads as stale on the next run.

## Failure modes

`_call_llm` asks again a reply that is not the one JSON object (empty,
reasoning only, no object, broken syntax, text beside the object, not an
object, `sections` missing or no list) up to `refine_max_attempts` (4) attempts in
all, naming the cause in the re-ask (see Method for the echo and for what a
cut-off reply does instead); a 4xx status other than 429 is not retried, and
a "maximum context length" error is logged at error level. 429, 5xx,
connection and timeout errors retry with backoff (`_backoff`, capped at 10
seconds); a window whose last attempt still ended on one of them is
`NOT_SERVED`, not a hole.

A window that is a hole (a reply that stayed unreadable, a request the server
refused, a reply that was cut off with no room left to give, a list with no
section in it, an error of the stage's own) keeps its original sections
verbatim, `_action` stripped, and is recorded under `failed_windows` in
`refinement_report.json` with its cause. The refined output is written, the
partial file stays beside it, and the next plain run asks exactly the
windows the report lists. A hole changes no exit code. A window that is not
served keeps nothing: the document is not written as refined, the usable
replies wait in `sections_refined.partial.json` together with the numbers of
the missing windows under `unserved_windows`, the report is left as it was,
and the stage exits non-zero (see Method). The same holds for the cut of an
oversized section that the server does not answer, except that nothing is
kept and the next run starts with the cut.
A `remove` action on a
section still carrying tables or figures is refused; the section is kept,
with a warning naming how many of each it holds. A `merge_into_previous`
with no previous section available (a document's first window) is kept
rather than dropped.

In edit mode, an edit is refused, original text kept, when its quoted
text is absent even as it reads (see Materialising an edit-mode reply), occurs more than once, touches a placeholder, or the
edits together shrink the section by more than `corrections_max_shrink`. A
section whose `segments` no longer reproduce its `content` is left
oversized rather than split at a guessed position; a split reply still
over `section_max_words` is re-cut mechanically by `_enforce_max`.

`run()`'s preflight (see Method) refuses to start before the first
document rather than mid-run: an undersized or wrong server, and a server that
refuses a reply schema of the stage, end the run with exit 1 there, and a
profile without a sentence of `prompts/reading/phrases.json` ends it with a `LookupError`. A document with no
`results/sections.json`
is not a `--batch`-mode candidate (`run_batch` lists the document directories
that hold `sections.json` through `artifacts.document_dirs`). A killed `--force` run,
or one the server did not serve, never leaves a document without refined
output, since `dump_json_atomic` replaces the old file in one step and
only a finished pass replaces it. `dump_json_atomic` removes its temporary
file and re-raises when a write fails (`docpipe/refinement/config.py:190-210`),
so a file that could not be written is a failed document and not a silent
one; a refinement report that fails to write is the exception, logged and
swallowed rather than failing an already-successful run.

## Measured behaviour

Across 60 documents of the scenarios corpus, 28% of sections came back byte-identical from a
full rewrite, the median section was 99% unchanged, and only 166 of 4887
sections were real conversions (`docpipe/refinement/corrections.py:6-8`,
`docpipe/refinement/config.py:64-65`): the stage spent output tokens, a
request's costliest part, retyping input it was not changing, which is
why `refine_return_corrections` exists.

Isolating each edit's quoted text against the original, rather than
against the text left by earlier edits in the same section, changed how
often a correction was refused: of 4828 corrections on one book, 1144
were refused for overlapping a passage a preceding correction had just
rewritten (`docpipe/refinement/corrections.py:28-29`).

Before the check refusing `remove` on a section carrying tables or
figures existed, eleven plans with no text layer, their section bodies
placeholder markers only, lost 1270 transcribed tables and figures that
way (`docpipe/refinement/refine.py:548-550`). Before every section of a
window carried through by default rather than only what a reply named, a
reply naming only some of a window's sections cost one book 123 of its
2697 sections, and another run 237 (`docpipe/refinement/refine.py:209-210`).

Before the context-size preflight existed, 42 windows silently kept raw
text against a server whose `max_model_len` was smaller than a request
could need (`docpipe/llm_preflight.py:8-9`). Under a flat, non-scaling
reply budget, 24 of 1030 windows in one book run of the scenarios corpus had their JSON reply
truncated mid-string, each an "Unterminated string" error
(`docpipe/refinement/config.py:111`).

Before segments could be subdivided, 51 sections in one run of the scenarios corpus stayed
oversized however often the split was asked, up to 1409 words against the
1000-word `section_max_words` limit, since their whole text sat in one
segment with no boundary to cut on (`docpipe/refinement/split.py:333-334`).
The model's proposed cut is a suggestion, not a bound: an 11596-word
section came back as 10 parts, one still 2392 words, which is what
`_enforce_max` exists to correct (`docpipe/refinement/split.py:363-364`).

## Modules

`config.py` holds the stage's tunable constants and the readers of its
prompt: the LLM connection settings, the reply-room rules, the reply-budget arithmetic (`max_request_tokens()` counts the prompt,
a full window and one largest reply, `largest_reply_tokens()`; `further_room` is
the room a unit that cannot be split is asked once more with), and `system_prompt()`,
`llm_temperature()` and `llm_max_tokens()`, which read the profile's
prompt on first use. `pipeline.py`, `refine.py`,
and `split.py` import from it; `corrections.py` reads its
rule `corrections_max_shrink` and keeps its placeholder pattern itself.

`corrections.py` holds `apply_corrections`, checking one section's
find-and-replace edits against the text the model was given: a single
match per edit, found as it reads by `locate`, placeholders intact, `corrections_max_shrink` held on the whole
list. Called from `refine.py`'s `_materialise_corrections` in edit mode.

`split.py` cuts a section over `section_max_words` at segment boundaries:
`split_oversized` drives the pass, `_ask_all_cuts` dispatches every
document's requests concurrently, and `_enforce_max` with
`_subdivide_segments` re-cut any part still oversized; its prompt and
sampling come from `split_prompt()`, `split_temperature()` and
`split_max_tokens()`. A cut is asked through `_ask_cuts` and `_ask_range`,
which halve a cut-off outline and answer with the object read or a `Hole`; a
`Hole` is cut mechanically and named in the report. `NotServed` is its
exception for a split request the server did not answer: it is raised out of
`_ask_cuts` and not turned into a mechanical cut. Called by `refine.py`'s
`refine_sections`, before windowing, and not at all on a resumed pass.

`refine.py` is the stage's core: `refine_sections` dispatches the
windows, `_call_llm` makes one window's request and `_ask_window` halves a
window whose reply was cut off, `_further_tokens` gives the room of the one
further attempt at a lone section or an outline of one segment and says it in the
log, `_make_splitter` makes the cut requests,
`reply_shapes` names the schemas the preflight puts to the server,
`_thread_provenance` and
`_redistribute_segments` reattach page provenance, `_apply_actions`
applies the LLM's actions, and `_normalize_title` and
`_report_dropped_text` finish the pass. `run_refine` is its file-level
entry point: it reads and writes the partial file, the output and the
report, and `Unfinished` carries a pass the server did not finish back to it,
with the sections and replies to keep or, for an unanswered cut, with nothing.
Called by `pipeline.py`'s `run_single`.

`pipeline.py` orchestrates the stage: `run_single` decides between a
cache hit and a fresh run, `run_batch` runs every document directory under
the root, at any depth, concurrently, and `run` calls `assert_serving` first,
with the stage's reply schemas. `main` resolves the
profile, reads `llm_temperature()` and `llm_max_tokens()` once, checks the
profile's reading sentences, and says once at the end what the run left as
holes (`summarise`). Entry point for
`python -m docpipe.refinement`, whose `__main__.py` binds `--profile`
before it imports the stage, and for library callers of `run()`.

## Module reference

The docstring of each module of this stage, verbatim from the code and generated by `scripts/build_docs.py`. The chapter above is the account; this is the reference. Edit the docstring, not this page.

<details>
<summary><code>docpipe/refinement/pipeline.py</code></summary>

pipeline.py: Orchestrates the textrefinement stage.

Refines one document directory, or every document subdirectory under
a processed root with `--batch`, sending each document's Stage 3
sections through the LLM refinement pass in refine.py.
`_build_parser` lists the CLI flags.

Before refining, `assert_serving` (docpipe.llm_preflight) checks that
the configured LLM server accepts a request of the worst-case size
this stage can send, so an undersized server is caught before the
first document rather than mid-run.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/refinement/refine.py</code></summary>

refine.py: Runs Stage 4, the LLM-based refinement of Stage 3
sections.

The LLM is asked, per window of sections, to clean extraction
artefacts and titles, drop directory sections, convert bibliographies
to BibTeX, and merge or split sections; each returned action is
applied by refine_sections. A section longer than the split threshold
is cut before windowing (see split.py), since a window has to echo
every section it carries, and an oversized section could never be
echoed.

Windows are dispatched in parallel, as many at once as the places the
run's documents share leave (`places`: DOC_PARALLEL documents with
LLM_NUM_PARALLEL requests each, one count for all of them), then
assembled in the original order, since merging and splitting are
positional. Every request sends its reply schema as the
grammar, and a reply is read as exactly one JSON object (see
docpipe/reading.py): nothing is stripped, cut out or closed. A reply
that is not that object is asked again with its cause named, up to
refine_max_attempts times, except on a 4xx response, which is not retried
because the server has refused the request itself. A reply that was
cut off at its token limit is never asked again as it stands: the
window is asked in halves by sections, and a lone section gets more
room once (twice what it asked, or as much as the window the server
reported leaves, whichever is smaller; a window that leaves none makes
it a hole at once). What is still unread is a hole with its cause: the
window keeps its original, unrefined text and is recorded in the
refinement report written next to the output, and the next plain run
asks exactly those windows again.

Page provenance travels with the rewritten text: an unchanged window
reattaches its segments one to one, and a window that split, merged
or dropped sections is redistributed by which output section's
tokens a segment's text is found in, or by which output claims a
table's or figure's block id. A "remove" action is refused when the
section still carries a table or figure, since those are Stage 2
artefacts with their own transcriptions and not the model's to
discard; a section made of nothing but reference markers can
otherwise look empty to a reader of the text alone.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/refinement/split.py</code></summary>

split.py: Cuts a section too long to be one retrieval chunk into
several, each a self-contained citation unit.

A section is one chunk and one vector. Past a certain length that
vector stops meaning anything in particular, and past the embedding
model's token limit the tail is not indexed at all, so an oversized
section has to become several.

The model is asked only where it would cut and what to call the
parts, never to reproduce the text. The cut itself happens
mechanically at segment boundaries, which is what makes it safe:
nothing is rephrased, dropped or invented, and each part keeps
exactly the pages, tables and figures that belong to its own text.
Asking only for an outline also keeps the call small, since a section
long enough to need splitting is by definition too long to echo.
When no cut is asked for, or the model's cuts could not be read (a
hole, with its cause), a mechanical fallback cuts at even word-count
intervals instead, dropping a cut that would leave a sliver under
about the rule split_min_part_words; the section is named in the refinement report with
the cause. A request whose reply was cut off is asked again for half
of the outline, since the outline has one line per segment.

A part still over the configured word limit after this pass is cut
again against a lower target; a single segment carrying the whole
overflow is first divided into smaller ones so that a boundary exists
to cut at. A section whose segments no longer reproduce its own
content, because refinement rewrote it, is left oversized rather than
cut at a guessed position.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/refinement/corrections.py</code></summary>

corrections.py: Applies a model's edit list to a section and refuses
the edits that do not hold up.

Refinement used to have the model return the whole section, which is
mostly retyping: measured over 60 scenarios documents, 28% of sections came
back byte-identical, the median similarity was 99%, and only 166 of
4887 sections were real conversions, so the stage spent the expensive
part of the call, the tokens it writes, on copying its own input.

Asking for the changes instead is cheap, and unsafe unless every one
of them is checked against the original first: a find or replace the
model half-remembered would otherwise rewrite a sentence nobody asked
it to touch, or match in two places and change the wrong one. Nothing
here is applied on trust. The text to find must be present, exactly
once, in the section as the model received it, the only text it can
honestly be quoting. Present as it reads, not byte for byte (`locate`):
a quote may differ from the text in whitespace, in a word broken at the
end of a line ("environ- mental", "struc- ture", a soft hyphen) and in
the characters the rule same_characters makes one (the typographic quote
marks and dashes the harvest compares its quotes by), never in a letter,
a digit or the order of either, and whitespace between two digits parts
two numbers. Replayed on the 36,337 corrections of the scenarios run of
2026-11-27, 1,000 of the 6,154 refused ones stood in their section as
it reads, most of them a word broken at a line end, quoted with its
line break or broken one letter off. Where two corrections cover the same passage,
the longer one wins and the other is reported as overlapping. An
edit may not add, drop or alter a [pN_tblM] or [pN_imgM] placeholder.
The edits together may not remove more than the rule
corrections_max_shrink of the section.

The first two rules used to be one: each find was looked up in the
text left by its predecessors. That punished the model for following
the instruction to quote whole sentences, since two fixes to one
sentence then overlap by construction, and the second was reported as
quoting text absent from the document when the text had in fact been
edited away moments earlier by the first. Of 4828 corrections checked
this way on one book, 1144 were refused for that reason.

A rejected edit is dropped and reported, never guessed at. If the
caller finds anything in the returned report, keeping the original
section is the safe choice, since the model's picture of it evidently
did not match.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/refinement/replies.py</code></summary>

replies.py: The reply each refinement request asks for, as a JSON schema.

The grammar of every request of this stage, on every provider (see
`docpipe.providers.grammar`). The prompts state the same shapes in words;
nothing here is a check beyond the one key the reader needs (`sections`,
`cuts`).

The corrections reply is small and fixed. The full reply hands every section
back, with the keys the request carried, so its schema is built from the
window that is sent: what a section or one of its tables carried under a key
decides what may come back under it.

Author: Felix Vossel

</details>

[Back to the index](../README.md)
