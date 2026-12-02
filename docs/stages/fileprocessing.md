# 1. Getting the documents in

## Purpose

File processing is the first stage of the pipeline (see [How the parts fit
together](../pipeline.md)) and the only one that loads no model and opens no
GPU. Its job is narrow: decide which documents exist in the corpus. A
profile supplies a list of documents through
its own `Source` implementation (`profiles/<name>/source.py`); the core
turns that list into rows of the shared `Documents` table by doing the same
four things for every corpus (`docpipe/ingest/pipeline.py`): fetch the file,
refuse it if its text layer is unusable, write the `Documents` row, and link
versions.

Everything project-specific, a document's identity, its metadata, and what
other tables it needs, is delegated to the profile
through `SourceDoc.meta`/`payload` and the `Source.documents()`/
`after_document()` hooks (`docpipe/ingest/models.py`); the core never
inspects `payload`. Two profiles ship a source of their own: `kwp` reads an
Excel workbook of German municipal heat plans and writes `OrganisationUnits`,
`Municipalities` and `MunicipalityMeta` rows alongside the shared tables;
`scenarios` reads a JSON crawl index of publications on climate and energy
scenarios and writes a `DocumentMeta` row instead. A profile that extends the built-in `default` profile and has no
source of its own gets the one that reads a folder of PDFs. Every stage
after this one, from preprocessing onward, iterates the `Documents` table
and nothing else: a document this stage never registers does not exist for
the rest of the run, regardless of the PDF's quality.

## Position in the pipeline

| | |
|---|---|
| In | The profile's document list, read by `profiles/<name>/source.py`, plus any PDFs already staged in the data directory |
| Out | `Documents` and `DocumentMeta` rows, plus whichever tables the profile owns, in the SQLite database; the fetched PDFs in the data directory; up to three worklists next to the database |
| Resumes on | The document's filename already present in `Documents` (partially, see Method and Failure modes) |
| Needs | No served model and no GPU: a network connection for each download, and the profile's `Source` class |

No stage precedes file processing. The next stage is
[preprocessing](preprocessing.md), which opens the PDF the `Documents` row
names and reads its layout; nothing later in the chain looks at the source
PDF again until extraction locates a quote in it. The commands for running
the whole chain end to end are on [Running the pipeline](../running.md).

## Method

### Parsing the command line

`docpipe ingest` is the entry point (`docpipe/ingest/cli.py:main`);
`python -m docpipe.ingest` and the earlier `python -m scripts.fileprocessing`
take the same arguments. `_build_parser()` declares `--source` (also spelled
`--excel`; both set `source`, the profile's document list), `--db`,
`--data-dir`, `--backfill-meta`, `--profile`, and `--log-level`. `--db` and
`--data-dir` default to the profile's own.

### Loading the profile

`main()` calls `load_profile(args.profile)` (`docpipe/profile.py`), which
imports `profiles.<name>.profile` and returns its `PROFILE` object, raising
`LookupError` for an unknown name. What a profile directory may contain is
described on [Profiles](../profiles.md).

### The backfill branch

If `--backfill-meta` is given, `main()` looks up
`profile.component("source", "backfill_meta")` and calls it with
`(source_path, db_path)`, then returns without touching `Documents`,
`Sections` or `Embeddings`. Only `kwp` provides one
(`profiles/kwp/source.py:backfill_meta`): it re-reads the full KWW sheet,
matches rows to municipalities already in the database by
`Gemeindeschlüssel`, and refreshes `MunicipalityMeta` alone. `scenarios`
exports no such function; `--backfill-meta` for it ends the run with
`SystemExit`.

### Resolving the source and starting the run

Otherwise `main()` looks up `profile.component("source", "SOURCE")`, again
`SystemExit` if absent, takes the document list from `--source` or from the
source class's `default_location(data_dir)` (a folder source's is the data
directory itself; any other source has to be told) and calls
`docpipe.ingest.ingest(source_class(location), db_file, data_dir, profile)`. `ingest()` (`docpipe/ingest/pipeline.py`) coerces its paths,
creates the data directory, opens the SQLite connection, and applies the
core schema plus the profile's own `schema.sql` in one transaction
(`docpipe/store/schema.py:apply`), which also sets `PRAGMA foreign_keys =
ON`; every statement is `CREATE TABLE IF NOT EXISTS`, unchanged by a
second run against the same database. The pragma is what enforces
`Documents.supersedes`'s `ON DELETE SET NULL` and the profile tables'
`ON DELETE CASCADE` references during this stage's run.

### A folder of PDFs

The built-in `default` profile's source is `docpipe/ingest/folder.py`: every
PDF in a folder is one document, with no register behind it. `docpipe ingest`
alone registers what lies directly in the data directory, since the stages
keep their own output underneath it. `docpipe ingest --source FOLDER` reads a
folder with its subfolders and copies each file into the data directory once
(`Source.prepare`), so the corpus is complete in one place and does not change
when the folder does. A file is known by its name, so two files of one name in
different subfolders are refused and named. The subfolder a file lies in
travels as `DocumentMeta.folder`, which the default profile offers as a
filter.

What the PDF says about itself travels too (`docpipe/ingest/pdf_info.py`).
`DocumentMeta.title` is the title in the PDF's information dictionary, else
the file name without its ending, and `DocumentMeta.created` is the creation
date of the same dictionary as far as it gives one (`YYYY`, `YYYY-MM` or
`YYYY-MM-DD`), `NULL` when it gives none or a date that is not on the
calendar. The built-in profile's catalog labels a document with the title and,
where there is one, the date. The dictionary is read only for a document that
is not registered yet, so a second run does not open every file again; one
that cannot be read gives one warning, and the file is ingested without a
title or date of its own. A database made before `created` existed gets the
column added on the first run of the folder source, and a profile that
extends the built-in one with a whole `DocumentMeta` table of its own has to
declare the column. Two PDFs with the same title show the same label in the
picker, because the file name no longer tells them apart.

### Enumerating documents

`source.documents(connection)` is iterated; each call yields one
`SourceDoc`. The connection lets a profile write its own rows before it
can name a document's metadata:
`KwwSource.document_for()` writes an `OrganisationUnits` row through
`store.update_organisation_unit()` on every row it reads, before the PDF
has been fetched or gated at all. `ScenarioSource` has no such early write.

### Registering one document

`register()` first asks, where `doc.url` is set, whether the file of that
name came from another URL (`fetch.check_name`, see Handling a refusal or an
unreachable link), and then checks `docs.document_exists(doc.filename,
connection)`; a filename already in `Documents` ends the call immediately,
with no fetch and no quality check. Otherwise it fetches the PDF (`fetch.download_pdf` if
the file is missing and `doc.url` is set, else `FileNotFoundError`), runs
the quality gate (`pdf_quality.check`), and on a usable, text-missing or
garbled verdict writes the row through `docs.add_document()`, counting
pages with `fetch.get_num_pages()` first.

### The text-quality gate

`pdf_quality.check()` samples up to `SAMPLE_PAGES` pages evenly across the
document, so an early page of ordinary text does not prevent detecting a
scanned body elsewhere. Three verdicts are possible: `UNREADABLE` (an exception, or zero
pages sampled), `NO_TEXT` (more than `MAX_EMPTY_FRACTION` of the sample
counts as near empty), and `BROKEN_ENCODING` (at least one sampled page
with text is garbled). A page is garbled by the test Stage 1 applies to
every page (`docpipe.preprocessing.config.garbled`): more of its words than
the rule `garbled_word_share` (0.5) hold a character no working glyph map
gives, a control character, the replacement character U+FFFD or a
`(cid:N)`. Letters, digits, punctuation and symbols are what a working map
gives, so a table of figures and dots is text; a map shifted by the font's
glyph numbers gives a control character for every space and digit, and a
glyph the map lacks gives U+FFFD, so a garbled page has them in nearly every
word, while a page that reads well has them at most where a ligature lacks
its entry. `is_missing_text_layer()` reads whether a reason string starts
with `NO_TEXT` or `BROKEN_ENCODING`; that one check is the whole switch
between refusing a document and registering it anyway.

### Handling a refusal or an unreachable link

`register()` raises `UnusablePDF` for anything but a missing or garbled
text layer;
`ingest()` catches it per document, logs the filename once, and continues
rather than stopping the run. `requests.RequestException` and `OSError`
(a failed request, a body not starting with `%PDF`, a missing local file
with no `url`, a refused download) are caught the same way, keyed by file
name and URL, so several rows sharing one broken file are reported once while
two URLs of one name are two entries.

A file is named after the last segment of its URL, so two URLs can claim one
name. The URL a download came from is written beside the file as
`<name>.url`, after a good download and before the PDF is moved into place.
A second, different URL for that name (compared with the scheme and host in
lower case and the fragment dropped) is refused with both URLs named
(`NameTaken`), whether or not the first file is registered yet, and goes onto
the worklist; the first file is kept. A file with no `.url` beside it, such
as one put there by hand for `PDF_OVERRIDES` or downloaded before the URL
was kept, is never refused, so a collision with such an old download is
not seen. A `.url` left by a job killed before the move holds nothing: a name
is held only by a file that is there. A body over the size limit is refused
with its size (`TooLarge`), by the length the server announces or by the
count while streaming, and leaves no file or `.url` behind. Both are
`OSError`s, so the run goes on.

### Running the profile hook

`source.after_document(connection, doc)` runs for every `SourceDoc` that
did not raise inside `register()`, whether that document was newly
written, already present, or registered as a scan.
`KwwSource.after_document()` writes `Municipalities` and
`MunicipalityMeta`; `ScenarioSource.after_document()` refreshes the
publication's `DocumentMeta` row. A document that raised inside
`register()` is skipped here, `OrganisationUnits` being the one
exception noted above.

### Linking versions and reporting

After the whole loop, `docs.link_document_versions()`
(`docpipe/store/documents.py`) recomputes `is_current` and `supersedes`
across every `group_key`: the newest `published` date in a group becomes
current, and every older row points at its predecessor. It is not
incremental, recomputing the full grouping on every call, since a new
document anywhere in a group can change who is current elsewhere in it.
Finally, `ingest()` writes a worklist for each of the refused, unreachable
and scanned documents, or deletes a stale one left from an earlier run
(`_drop_stale`) when that category is empty this time. Only the refused
dictionary is returned from `ingest()`; the unreachable files reach a caller
that passes `unreachable=` a dictionary, keyed by (file name, URL), and
otherwise only through logging and these files. `docpipe ingest` ends 0 when
files could not be fetched or found, as it always did, because a register
carries dead links as a matter of course and a chain of stages is not
stopped by one: it logs one warning line with the number of (file name, URL)
pairs and the worklist's path.

## Data model

`SourceDoc` (`docpipe/ingest/models.py`) is the core's normalized unit of
work: `external_id` (the profile's stable identity for the document, `kwp`:
the filename, `scenarios`: the DOI or, absent one, the crawl's slug),
`filename`, `url` (`None` means the file must already be in the data
directory), `group_key` (ties versions together), `published`, `meta`
(written into `DocumentMeta`), and `payload` (opaque to the core,
round-tripped to `after_document`).

`Source` is the interface a profile implements: `documents(connection)`
yields `SourceDoc` objects; `after_document(connection, doc)` runs once per
accepted document; an optional `__len__` drives the progress bar, and its
absence, the default, leaves the bar unbounded.

The `Documents` row (`docpipe/store/schema.sql`) carries `id`,
`external_id` (unique), `group_key`, `filename` (unique, not null),
`published`, `num_pages`, `added`, `is_current` (default 1), `supersedes`
(a self-reference), and `page_text_transcribed`, a column this stage never
writes: it stays `NULL` until preprocessing decides how many of a scanned
document's pages a model, rather than the PDF's own text layer,
supplied.

`DocumentMeta` is a one-row-per-document table the profile defines through
its own `schema.sql`, applied on top of the core schema. `kwp`'s carries
`organisation_unit` and `municipality_ags`; `scenarios`' carries `doi`,
`title`, `year`, `venue` and `is_oa`. `kwp` additionally
maintains `OrganisationUnits`, `Municipalities`, and a 30-column
`MunicipalityMeta` (`ags` plus the 29 columns `MUNICIPALITY_META_COLUMNS`
lists in `profiles/kwp/config.py`) copied from the KWW sheet; `scenarios`
maintains `DocumentMeta` alone.
Both profiles are described further on their own pages,
[kwp](../profiles/kwp.md) and [scenarios](../profiles/scenarios.md).

Unlike every stage from preprocessing on, file processing writes nothing
under a document's `results/` directory (see [What each stage leaves
behind](../artifacts.md)); its only artifacts are database rows, the PDF
file on disk, and the worklists below.

Each worklist holds one tab-separated line per document, sorted by key:

| file | line shape |
|---|---|
| `rejected_pdfs.txt` | `filename`, `reason` |
| `unreachable_pdfs.txt` | `group_key`, `filename`, `reason`, `url`; the reason of a refused second URL names both URLs, and that of a download over the limit its size |
| `scanned_pdfs.txt` | `filename`, `reason` |

## Configuration

| name | kind | default | effect | where |
|---|---|---|---|---|
| `--source` / `--excel` | CLI flag | the source's default location, else required | Path to the profile's document list, or the folder of PDFs | `docpipe/ingest/cli.py` |
| `--db` | CLI flag | the profile's database | Path to the SQLite database file | `docpipe/ingest/cli.py` |
| `--data-dir` | CLI flag | the profile's PDF directory | Directory PDFs are read from and downloaded into | `docpipe/ingest/cli.py` |
| `--backfill-meta` | CLI flag | off | Skips the run; only refreshes a profile's own metadata | `docpipe/ingest/cli.py` |
| `--profile` | CLI flag | `$DOCPIPE_PROFILE` | Selects which `profiles/<name>` supplies `SOURCE` | `docpipe/profile.py` |
| `DOCPIPE_PROFILE` | environment variable | unset | Default for `--profile` | `docpipe/profile.py` |
| `--log-level` | CLI flag | `INFO` | Logging verbosity | `docpipe/ingest/cli.py` |
| `SAMPLE_PAGES` | module constant | 40 | Pages sampled evenly for the quality check | `docpipe/ingest/pdf_quality.py` |
| `EMPTY_PAGE_CHARS`, `MAX_EMPTY_FRACTION` | module constant | 50 chars, 0.8 | A page below 50 characters counts empty; above 0.8 of the sample empty gives `NO_TEXT` | `docpipe/ingest/pdf_quality.py` |
| `garbled_word_share` | rule (stages, Stage 1) | 0.5 | A sampled page with text on which more of the words hold a control character, U+FFFD or a `(cid:N)` is garbled, and one such page gives `BROKEN_ENCODING`; Stage 1 applies the same test to every page | `docpipe/preprocessing/config.py` (`garbled`) |
| `DOCPIPE_USER_AGENT` | setting (`ingest.user_agent`) | a Chrome 126 browser string | the User-Agent every download sends; municipal sites answer a plain client with 403 | `docpipe/ingest/fetch.py`, `docpipe/settings.py` |
| `DOCPIPE_MAX_DOWNLOAD_MB` | setting (`ingest.max_download_mb`) | 500 | largest PDF a download keeps, in megabytes of 1024 x 1024 bytes; a larger one is refused with its size. A value that is not a whole number of 1 or more is a `ValueError` at the first download, inside the run's transaction, so what that run had registered before it is rolled back and a re-run recovers it | `docpipe/ingest/fetch.py`, `docpipe/settings.py` |
| download timeout | hardcoded | 30 seconds | the timeout of each request | `docpipe/ingest/fetch.py` |
| `EXCEL_SHEET` | module constant, `kwp` | `"Datensatz Status quo KWP"` | Which sheet of the KWW workbook is read | `profiles/kwp/config.py` |
| `PDF_OVERRIDES`, `SHARED_FILE_OWNERS` | read by `profiles/kwp/config.py` from the data files `pdf_overrides.json` and `shared_file_owners.json` of the profile | 354, 4 entries | Per-municipality filename override, for a dead link or for a file the register renamed; owner of a shared non-convoy file. Each entry names its file or owner, the municipality (`place`) and, for an owner, why (`why`); the editor's Sources tab shows and edits both files | `profiles/kwp/config.py` |
| `PUBLICATION_META_FILE` | module constant, `scenarios` | a JSON filename | Optional sibling of `pdf_index.json` for OpenAlex fields | `profiles/scenarios/config.py` |
| `AVAILABLE_STATUS`, `PUBLISHED_DAY` | module constant, `scenarios` | `"pdf"`, `"0101"` | Index status meaning a PDF exists; day suffix for a publication's year | `profiles/scenarios/config.py` |
| `PDF_SUFFIX` | module constant, `scenarios` | `".pdf"` | Appended to a publication's slug to build its filename | `profiles/scenarios/config.py` |

## Failure modes

- An unreadable file (`UNREADABLE`) makes `register()` raise
  `UnusablePDF`. No `Documents` row is written and `after_document` never
  runs; the filename is logged once and added to `rejected_pdfs.txt`. Fatal
  only for that one document, the run continues.
- A missing or garbled text layer (`NO_TEXT`, `BROKEN_ENCODING`) is not a
  refusal. The document is registered, `after_document` still runs, and the
  filename goes to `scanned_pdfs.txt` instead, because Stage 1 drops the
  text of a garbled page and preprocessing's `--transcribe-missing-text`
  step reads every page without text with a model.
- A failed download, a response or local file that does not start with
  `%PDF`, or a `SourceDoc` with no local file and no `url`, raises inside
  `register()`; `ingest()` catches it, logs it once per filename, records
  it in `unreachable_pdfs.txt`, and continues. One dead municipal link
  excludes one document, not the run.
- A filename already in `Documents` short-circuits `register()` before the
  fetch and the quality gate, but `after_document` still runs for that
  `SourceDoc`. A re-run against an unchanged filename therefore still
  refreshes `MunicipalityMeta` (`kwp`) or publication metadata and
  scenario links (`scenarios`); it does not do nothing.
- `KwwSource.document_for()` writes an `OrganisationUnits` row during
  enumeration, before the PDF is fetched or gated, so a refused or
  unreachable `kwp` document can still leave that one row behind, unlike
  `Municipalities`/`MunicipalityMeta`, which wait for `after_document`.
- A job killed mid-download leaves nothing under the real filename:
  `download_pdf()` streams the body into a `.part` file in the data
  directory, so a PDF is never held in memory whole, and moves it into place
  only once the write completes. A failed or refused download removes the
  `.part` file.
- `fetch.get_num_pages()` checks for a `%PDF` header before calling
  `fitz.open()`, which can crash on a malformed file, and
  `fetch.download_pdf()` checks the same header on the first bytes of the
  body before it is kept; `pdf_quality.inspect()` performs no such check
  before its own `fitz.open()` call, so a malformed file already in the
  data directory reaches the quality gate unguarded.
- A worklist left over from an earlier run is deleted once the current
  run has nothing to report for that category (`_drop_stale`), so an
  empty `unreachable_pdfs.txt` never survives as this run's result.
- A KWW export that drops or renames a metadata column leaves that column
  out of `extract_meta()`'s result, rather than writing it as `NULL`, so a
  later, poorer export cannot erase a value an earlier one stored.
- Two municipalities sharing one file with no `Konvoi ID` between them are
  logged as a warning; a single member's convoy id suppresses the warning
  for the whole file, which is why `SHARED_FILE_OWNERS` exists as a manual
  correction.
- `profile.component("source", "SOURCE")` returning `None` ends the run
  with `SystemExit`, naming the missing `SOURCE` attribute;
  `"backfill_meta"` returning `None` also raises `SystemExit`, but names
  the `--backfill-meta` flag, not the attribute. So does calling the CLI
  without `--data-dir` when `--backfill-meta` is not given.

## Measured behaviour

- An earlier version of the quality gate refused any PDF with no text layer
  instead of registering it as a scan; that verdict kept eleven complete
  plans out of the corpus (`docpipe/store/schema.sql`, the
  `Documents.page_text_transcribed` comment; `docpipe/ingest/pdf_quality.py`
  module docstring).
- An earlier version of the garbled-text check also required the sample to
  contain no umlauts. That rule accepted German prose only and excluded the
  first non-German corpus's readable 318-page report.
- The check after it counted letters alone, refused a document with fewer
  than half letters on every sampled page, and refused garbled documents
  instead of registering them. A benchmark's corpus lost eleven files to it,
  ten of them readable tables of figures (budgets, passenger counts, income
  statements); under the count of broken words they are usable, and the one
  file garbled by a shifted map (three quarters or more of its words broken
  on every page) is registered for the model to read
  (`docpipe/ingest/pdf_quality.py` module docstring).
- The August 2026 KWW export carried 24 of the sheet's usual 35 metadata
  columns (`profiles/kwp/source.py`, the `extract_meta` docstring, comment).
- The smallest-ags rule for a shared, non-convoy file picked the wrong
  municipality in all three cases it is known to have applied to, which is
  why `SHARED_FILE_OWNERS` exists at all (`profiles/kwp/source.py`, comment
  on `group_keys_by_filename`).

## Modules

`docpipe/ingest/__init__.py` re-exports the area's public surface:
`Source`, `SourceDoc`, `UnusablePDF`, `ingest`, `register`. It is what
`docpipe/ingest/cli.py` imports from.

`docpipe/ingest/pipeline.py` holds the stage's orchestration: `register()`
for one document, `ingest()` for a whole run, and the worklist reporting
helpers. It is called by `docpipe/ingest/cli.py:main()`.

`docpipe/ingest/fetch.py` downloads a PDF to disk, streamed and atomically,
keeps the URL it came from beside it, refuses a second URL for a taken name
and a body over the size limit, and counts pages with PyMuPDF, guarding
both against a non-PDF file that could crash the process. It is called from
`register()`.

`docpipe/ingest/pdf_info.py` reads the title and creation date from a PDF's
information dictionary, for the folder source.

`docpipe/ingest/pdf_quality.py` grades a PDF's text layer as usable, a
scan, garbled, or unreadable, by sampling pages with PyMuPDF and applying
Stage 1's test of a garbled page (`docpipe/preprocessing/config.py`); it
states the fact and leaves the decision of what to do with it to the
caller. It is called from `register()`, whose `is_missing_text_layer()`
reading of its verdict decides refusal from registration.

`docpipe/ingest/models.py` holds the contract a profile implements:
`SourceDoc`, what a document is, and `Source`, how a profile yields and
finishes documents, plus the `UnusablePDF` exception. It is imported by
`docpipe/ingest/pipeline.py` and by `profiles/kwp/source.py` and
`profiles/scenarios/source.py`.

`docpipe/ingest/cli.py` is the command-line interface: argument parsing,
profile resolution, the `--backfill-meta` branch, and the call into
`docpipe.ingest.ingest()`. It holds no pipeline logic of its own.
`docpipe/ingest/folder.py` is the source of the `default` profile (see A
folder of PDFs under Method). `scripts/fileprocessing/` is the earlier name of
the command line and re-exports `main()` from `docpipe/ingest/cli.py`.

## Module reference

The docstring of each module of this stage, verbatim from the code and generated by `scripts/build_docs.py`. The chapter above is the account; this is the reference. Edit the docstring, not this page.

<details>
<summary><code>docpipe/ingest/__init__.py</code></summary>

__init__.py: Exposes the Source contract and the ingest and register
functions that get a profile's documents into its database.

</details>

<details>
<summary><code>docpipe/ingest/pipeline.py</code></summary>

pipeline.py: Registers a profile's documents in its database.

The core repeats four steps for every corpus: it fetches the file,
checks its text layer, writes the Documents row, and links versions.
A file that cannot be read is refused and left out of the corpus. A
file with no text layer at all, or with a garbled one, is registered
anyway and listed for preprocessing to read with the vision model,
because the pages exist to be read. A second URL that ends in the file
name of a download that came from another URL is refused, and so is a
download over the size limit; both are listed with the files that
could not be fetched. What the documents are and where they come from
is defined by the profile's Source.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/ingest/cli.py</code></summary>

cli.py: Command line for registering a profile's documents.

The work lives in `pipeline.py` (generic) and in the profile's `source.py`
(where its documents come from); this module is only the entry point. The
database and the PDF directory default to the profile's own.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/ingest/folder.py</code></summary>

folder.py: A folder of PDFs as a document source.

The source of a corpus that has no register: every PDF in a folder is one
document. A file is known by its name, so two files of one name in different
subfolders are refused and named. The subfolder a file lies in travels as
its `folder`, which a profile may offer as a filter. What the PDF says about
itself (its title, its creation date) travels as `title` and `created`; a
PDF that says nothing has the file name for a title and no date. It is read
for a document that is not registered yet, and a database made before the
date was kept gets its column on the first run.

The folder may be the data directory itself. Then only what lies directly
in it is read, because the stages keep their own output underneath. Any
other folder is read with its subfolders, and each file is copied into the
data directory once: the corpus is then complete in one place and does not
change when the folder does.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/ingest/fetch.py</code></summary>

fetch.py: Downloads a source PDF to disk and counts its pages.

download_pdf sends a configurable User-Agent (a browser's by default, because
municipal sites answer a default requests client with 403) and streams the
body into a temporary file in the data directory, so a PDF is never held in
memory whole and a killed job leaves no partial file for a later run to
reuse. A body over the size limit is refused with its size. A file is named
after the last segment of its URL, so two URLs can claim one name: the URL a
file came from is kept beside it, and a second, different URL for that name
is refused with both named, instead of being read from the first one's
bytes. get_num_pages and download_pdf both check the file for a %PDF header
before handing it to PyMuPDF, which can segfault on a truncated or non-PDF
file rather than raise.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/ingest/pdf_quality.py</code></summary>

pdf_quality.py: Grades what a source PDF's text layer is worth.

Stage 1 reads text with PyMuPDF, never OCR. A PDF with no text layer at all
yields nothing. A PDF with a broken glyph map yields characters no text
holds, and a page on which most words hold one has no text layer to read
either (`docpipe.preprocessing.config.garbled`, the rule `garbled_word_share`):
Stage 1 drops its text. Both are made good by preprocessing
--transcribe-missing-text, which renders each page without text and has the
model read it (page_text_without_layer).

`check()` reports the fact and nothing more. What to do about it is policy, and
lives in the ingest pipeline: a file that cannot be read is refused, a scan or
a garbled file is registered and put on a worklist. Keeping the two apart is
the point. This module used to decide both, and its verdict on a scan cost the
corpus eleven complete plans. It also took tables of figures for garbage: it
counted letters alone, and a budget of digits and dots has few of them. Ten of
the eleven files a benchmark's corpus lost to that verdict were readable.

</details>

<details>
<summary><code>docpipe/ingest/pdf_info.py</code></summary>

pdf_info.py: What a PDF says about itself in its information dictionary.

The software that wrote a PDF usually put the document's title and its
creation date into the file. A folder of PDFs has no register to say what
they are called, so this is the one place to learn it. A dictionary that is
empty, or says neither, gives nothing; so does one that cannot be read, and
that is said, once, in the log. Nothing here decides whether a document is
usable: the text layer is graded by pdf_quality.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/ingest/models.py</code></summary>

models.py: What a profile hands the ingest step.

The core knows a document by four things: what to call it, where to get it, who
it is, and which other documents are versions of it. Everything else is the
profile's business and travels in `meta` (written to DocumentMeta) or `payload`
(never inspected by the core).

Author: Felix Vossel

</details>

<details>
<summary><code>scripts/fileprocessing/__init__.py</code></summary>

__init__.py: CLI entry point for registering a profile's source PDFs.

The generic half lives in docpipe.ingest, the project-specific half in
profiles/<name>/source.py.

Runs as a command line module:
  python -m scripts.fileprocessing --profile kwp --source kww.xlsx
      --db data/kwp/kwp.db --data-dir data/kwp/pdf

</details>

<details>
<summary><code>scripts/fileprocessing/pipeline.py</code></summary>

pipeline.py: The earlier name of stage 1's command line.

`python -m scripts.fileprocessing` keeps working with the same arguments;
the entry point itself is `docpipe ingest` (docpipe/ingest/cli.py).

Author: Felix Vossel

</details>

[Back to the index](../README.md)
