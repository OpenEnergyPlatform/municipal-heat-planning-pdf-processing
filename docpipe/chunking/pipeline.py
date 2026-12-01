"""
pipeline.py: Orchestrates the chunkingandembedding stage: merge, then
the database step, then embedding.

Runs as a command line module:
  python -m docpipe.chunking /data/processed/ /path/to/KWP.db
      /path/to/faiss.index

Author: Felix Vossel
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Optional, Sequence

from docpipe import outcome, usage
from docpipe.artifacts import document_dirs
from docpipe.profile import add_profile_argument, program, resolve_profile
from docpipe.store import schema as store_schema

from .config import (
    ALLOW_MIXED_INDEX,
    EMBED_FLUSH_ITEMS,
    EMBED_PREPARE_AHEAD,
    EMBED_PREPARE_WORKERS,
    EMBED_SAVE_VECTORS,
    EMBEDDING_MODEL,
    DOCUMENT_JSON,
)
from .merge import merge_batch
from .database import (
    update_database,
    document_id,
    drop_wholes,
    ensure_format,
    wholes_of_index,
    enrich_bbox,
    enrich_caption,
    enrich_page_source,
    get_existing_embeddings,
    clear_embedding_ids,
    drop_embeddings_missing_from_index,
    get_document_faiss_ids,
    next_faiss_id,
)
from .chunking import build_embedding_inputs, fit_inputs
from .context import ask_all, load_document
from .embedding import (
    IncompleteIndex,
    Unembedded,
    fits_of,
    window_of,
    without_pictures,
    load_or_create_index,
    index_ids,
    save_index,
    remove_ids_from_index,
    create_embeddings,
    index_backend,
    load_embedder,
)

log = logging.getLogger(__name__)


def note_embedding(db_path: Path, embedder,
                   window_tokens: Optional[int] = None) -> None:
    """Record in the database which model builds its index, and the window
    its inputs were fitted to (*window_tokens*, the configured length where
    none is given).

    Raises `MixedIndex` before any vector is written when the index holds
    vectors of another model, unless that is allowed on purpose
    (`EMBEDDING_ALLOW_MIXED_INDEX`); then, like an index that records no
    model and so cannot be checked, it is a line in the log.
    """
    import sqlite3

    from docpipe import __version__
    from docpipe.embedding import config as backend
    model = getattr(embedder, "model", None)
    if not isinstance(model, str):
        model = EMBEDDING_MODEL
    with sqlite3.connect(str(db_path)) as connection:
        said = store_schema.note_embedding(
            connection, model, backend.EMBEDDING_DIM, index_backend(),
            window_tokens or backend.EMBEDDING_MAX_TOKEN_LENGTH, __version__,
            allow_mixed=ALLOW_MIXED_INDEX)
    if said:
        log.warning("%s", said)


def peak_rss_gb() -> float:
    """Peak resident memory of this process in GB, 0.0 where unavailable.

    Logged per flush so a memory trend is visible in the log while it grows.
    The run this was added for died at 194 GB with nothing in the log but the
    kill message, which said what happened and nothing about the approach.
    """
    try:
        import resource
    except ImportError:                      # not POSIX
        return 0.0
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # Linux reports KB, macOS bytes.
    return round(peak / (1024 ** 2 if sys.platform != "darwin" else 1024 ** 3), 1)


def prepared_ahead(pool, items, work, ahead=EMBED_PREPARE_AHEAD):
    """Yield work(item) in order, with at most `ahead` items in flight.

    Executor.map submits EVERY item immediately and makes only the consumption
    lazy (measured on Python 3.11: after the first result was taken, all
    500 tasks had already run). With preparation far faster than embedding, the
    finished results pile up until the whole corpus is resident - a million
    section texts for 1078 plans, which is what the OOM kill at 194 GB was. A
    sliding window keeps the overlap that made this a pool and bounds what is
    resident to a constant.
    """
    in_flight: deque = deque()
    for item in items:
        in_flight.append(pool.submit(work, item))
        if len(in_flight) >= ahead:
            yield in_flight.popleft().result()
    while in_flight:
        yield in_flight.popleft().result()


def run(
    data_dir: str | Path,
    db_path: str | Path,
    index_path: str | Path,
    *,
    step: Optional[str] = None,
    force: bool = False,
    also: Sequence[str | Path] = (),
    dry_run: bool = False,
) -> None:
    """
    Run the pipeline over the PDF subdirectories of `data_dir`.

    `step` limits the run to 'merge', 'db', 'embed' or the standalone
    'enrich-bbox', 'enrich-page-source', 'enrich-caption', 'reembed' or
    'sync'; None runs merge → db → embed (the db step backfills the page
    source and the captions itself). `force` ignores caches and clears old
    embeddings. 'reembed' writes `index_path` as a new file (see
    chunking/reembed.py). 'sync' merges, then writes each document into the
    database under the numbers its entries have and takes the vectors whose
    input changed out of `index_path` and of every file in `also`
    (chunking/sync.py); with `dry_run` it only counts, without merging.

    The embed step raises IncompleteIndex when inputs were left without a
    vector, after it saved the index with the ones that have one.
    """
    data_dir = Path(data_dir)
    db_path = Path(db_path)
    index_path = Path(index_path)

    if step == "sync":
        from .sync import run_sync
        if not dry_run:
            outcome.check("merge", merge_batch(data_dir, force=force))
            # Rule `context_sentence` on: each table and figure asked once for
            # its sentence (nothing when it is off); run_sync then finds the
            # entries whose sentence changed.
            ask_all(data_dir)
        run_sync(data_dir, db_path, [index_path, *[Path(p) for p in also]],
                 dry_run=dry_run)
        return

    # Standalone maintenance step: never part of the default merge→db→embed run.
    if step == "enrich-page-source":
        # Which plans are a reading of a reading. Standalone like enrich-bbox,
        # and run at the end of the db step too, so a new document carries it
        # without anyone remembering to ask.
        enrich_page_source(db_path, data_dir, force=force)
        return

    if step == "enrich-caption":
        # The sentence that names a table, taken from the section text where
        # Stage 2 linked a footnote instead. Pure SQL over the finished
        # database, so the corpus does not have to be preprocessed again.
        enrich_caption(db_path, force=force)
        return

    if step == "enrich-bbox":
        sep = "=" * 60
        log.info(sep)
        log.info("Additive bbox backfill (non-destructive; no re-embed)")
        log.info(sep)
        enrich_bbox(db_path, data_dir, force=force)
        return

    if step == "reembed":
        # Every item again, into a NEW index file under the ids the database
        # already gives them; the database is brought to format 2 (its
        # Embeddings table) and otherwise not written, the old file not at
        # all (chunking/reembed.py).
        from .reembed import run_reembed
        run_reembed(data_dir, db_path, index_path)
        return

    steps = [step] if step else ["merge", "db", "embed"]

    if "merge" in steps:
        sep = "=" * 60
        log.info(sep)
        log.info("Step 1: Merging preprocessing + imageprocessing outputs")
        log.info(sep)
        outcome.check("merge", merge_batch(data_dir, force=force))

    if "merge" in steps:
        # Rule `context_sentence` (off: nothing is asked).
        ask_all(data_dir)

    # Must run BEFORE the db step's forced delete removes the Embeddings rows,
    # or the embed step can no longer evict the stale vectors from the index.
    evict_ids: dict[str, list[int]] = {}
    if force and "db" in steps and "embed" in steps:
        for d in document_dirs(data_dir, DOCUMENT_JSON):
            ids = get_document_faiss_ids(db_path, d.name)
            if ids:
                evict_ids[d.name] = ids

    if "db" in steps:
        sep = "=" * 60
        log.info(sep)
        log.info("Step 2: Updating database")
        log.info(sep)
        # A database that has a row for none of the documents takes nothing
        # of them: the step ends (`outcome`), not the steps after it.
        outcome.check("database", update_database(db_path, data_dir,
                                                  force=force))
        # Which of these documents are a reading of a reading. One JSON read
        # per directory, no model, and it has to happen here or the eleven
        # textless plans are indistinguishable from the other 1,071 the
        # moment they are in the database.
        enrich_page_source(db_path, data_dir, force=force)
        # And the title of every table and figure. Stage 3 settles it at write
        # time, so this finds nothing to do on a freshly preprocessed plan --
        # it is here for the ones that were processed before it did.
        enrich_caption(db_path, force=force)

    if "embed" in steps:
        sep = "=" * 60
        log.info(sep)
        log.info("Step 3: Creating embeddings")
        log.info(sep)

        # Format 2: a vector per piece of its owner (store/schema.py).
        ensure_format(db_path)
        index, next_id = load_or_create_index(index_path)
        # Every id the index holds, read once: it settles both questions below.
        held = index_ids(index)
        # A run that died between a batch's DB write and the chunk's index save
        # leaves rows whose vector is not in the file. Unreconciled they read as
        # "already embedded" on the resume and the item is never searchable
        # again, without a single error line. This is the resume's first act.
        drop_embeddings_missing_from_index(db_path, held)
        # The DB is the id source of truth, but an id still living in the index
        # must not be handed out either: ntotal is a count, not a high-water
        # mark, and dips below one after an eviction.
        next_id = max(next_id, next_faiss_id(db_path),
                      (max(held) + 1) if held else 0)
        embedder = load_embedder(EMBEDDING_MODEL)
        # What one input holds: the embedder's window (owner decision
        # 2026-11-17, "Nichts kürzen"): an entry that does not fit is split
        # into parts, never cut (`fit_inputs`).
        window = window_of(embedder)
        fits = fits_of(window)
        log.info("Embedding window: %d tokens an input, %d of them the "
                 "frame; texts over their bytes counted %s",
                 window.limit, window.frame,
                 "by the embedder's tokenizer" if window.count else
                 "by their bytes (no tokenizer)")
        note_embedding(db_path, embedder, window.limit)

        # The vectors of whole owners, written before the entries of the
        # index were pieces, go: their owners are embedded again in pieces.
        wholes = wholes_of_index(db_path)
        if wholes:
            removed = remove_ids_from_index(index, wholes)
            # The index first, the database after, as sync does: a run
            # killed between them must not leave vectors no row names.
            save_index(index, index_path)
            drop_wholes(db_path, wholes)
            log.info("%d vector(s) of whole entries taken out (%d in this "
                     "index); their entries are embedded again as pieces",
                     len(wholes), removed)

        candidates = document_dirs(data_dir, DOCUMENT_JSON)

        log.info("Found %d PDFs with merged output", len(candidates))

        # Index eviction is the one part that must stay on this thread: it
        # mutates the FAISS index, which the embedding loop also writes to.
        if force:
            for pdf_dir in candidates:
                pdf_name = pdf_dir.name
                # Prefer the snapshot (rows may already be deleted); fall back
                # to a live read when the db step did not run this time.
                old_ids = evict_ids.get(pdf_name)
                stragglers = clear_embedding_ids(db_path, pdf_name)
                if old_ids is None:
                    old_ids = stragglers
                if old_ids:
                    remove_ids_from_index(index, old_ids)

        # Reading a document's merged JSON and asking the DB what it already has
        # took 6.6 s per document in the last full run — 91 of 184 minutes, with
        # every GPU idle, because all 800 documents were prepared before the
        # first batch was embedded. Prepared in a pool, the work overlaps with
        # the embedding instead of preceding it.
        unregistered: list = []

        def prepare(pdf_dir):
            pdf_name = pdf_dir.name
            doc_id = document_id(db_path, pdf_name)
            if doc_id is None:
                # Embedding it would burn GPU time on vectors whose DB write
                # cannot resolve an owner: they enter the index, nothing points
                # at them, and the next run does it again. Two such directories
                # put 1096 dead vectors into the heat-plan index per run.
                unregistered.append(pdf_name)
                return [], []
            existing = get_existing_embeddings(db_path, pdf_name, doc_id=doc_id)
            merged_data = load_document(pdf_dir)
            unfit: list = []
            fitted = fit_inputs(
                without_pictures(
                    build_embedding_inputs(merged_data, pdf_name, pdf_dir),
                    embedder), fits,
                lambda inp, reason: unfit.append((inp, reason)))
            return ([inp for inp in fitted if inp.key not in existing],
                    unfit)

        # Embedded in chunks rather than one pooled call: the pool keeps
        # preparing while the GPUs work on what is ready. A chunk still holds
        # thousands of items, which is what the length sorting in
        # create_embeddings needs to build length-homogeneous batches.
        pending: list = []
        docs_with_inputs = 0
        embedded = 0
        # Inputs a batch could not embed. The run goes on with the others and
        # ends on them: they have no row, so a rerun finds them again, but a
        # run that exits 0 over them tells the next stage the index is whole.
        missed = Unembedded()
        # The index is one file rewritten whole, so it is saved on vectors
        # added since the last save — not per chunk, which was a ~16 GB write
        # every 4096 items with the GPUs waiting for it.
        saved_ntotal = index.ntotal

        with ThreadPoolExecutor(max_workers=EMBED_PREPARE_WORKERS) as pool:
            for inputs, unfit in prepared_ahead(pool, candidates, prepare):
                for inp, reason in unfit:
                    missed.add([inp], reason)
                if not inputs:
                    continue
                docs_with_inputs += 1
                pending.extend(inputs)
                if len(pending) >= EMBED_FLUSH_ITEMS:
                    before = next_id
                    next_id = create_embeddings(
                        pending, index, next_id, db_path, embedder=embedder,
                        unembedded=missed,
                    )
                    embedded += next_id - before
                    pending = []
                    if index.ntotal - saved_ntotal >= EMBED_SAVE_VECTORS:
                        save_index(index, index_path)
                        saved_ntotal = index.ntotal
                    log.info("%d/%d docs prepared, %d items embedded, "
                             "peak RSS %.1f GB",
                             docs_with_inputs, len(candidates), embedded,
                             peak_rss_gb())

        if pending:
            before = next_id
            next_id = create_embeddings(
                pending, index, next_id, db_path, embedder=embedder,
                unembedded=missed,
            )
            embedded += next_id - before

        log.info(
            "Embedded %d new item(s) across %d/%d docs that had open items; "
            "%d item(s) failed",
            embedded, docs_with_inputs, len(candidates), len(missed),
        )
        if unregistered:
            log.warning(
                "%d processed director(ies) have no Documents row and were "
                "skipped: %s. They are output without a corpus entry — either "
                "register them or remove the directory.",
                len(unregistered), ", ".join(sorted(unregistered)[:5])
                + (" …" if len(unregistered) > 5 else ""))
        # What was embedded is kept either way; only then is the run said to
        # be incomplete, or to have failed where no document had a row to
        # hang its vectors on (`outcome`).
        save_index(index, index_path)
        skipped = set(unregistered)
        outcome.check("embed", {d.name: d.name not in skipped
                                for d in candidates})
        if missed:
            raise IncompleteIndex(missed.sentence())
        log.info("Embedding complete: %d total vectors in index", index.ntotal)


def _build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    p = argparse.ArgumentParser(
        prog=program("docpipe.chunking"),
        description="Chunking & Embedding – Merge, embed, and index pipeline outputs",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
Examples:
  python -m docpipe.chunking ./data/processed/ ./KWP.db ./faiss.index
  python -m docpipe.chunking ./data/processed/ ./KWP.db ./faiss.index --step merge
  python -m docpipe.chunking ./data/processed/ ./KWP.db ./faiss.index --step embed
  python -m docpipe.chunking ./data/processed/ ./KWP.db ./faiss.index --force
  python -m docpipe.chunking ./data/processed/ ./KWP.db ./faiss_new.index --step reembed
  python -m docpipe.chunking ./data/processed/ ./KWP.db ./faiss.index --step sync --also ./faiss_vllm.index
        """,
    )
    p.add_argument("data_dir", nargs="?", default=None,
                   help="Root with the PDF subdirectories "
                        "(default: the profile's processed directory)")
    p.add_argument("db_path", nargs="?", default=None,
                   help="SQLite database (default: the profile's)")
    p.add_argument("index_path", nargs="?", default=None,
                   help="FAISS index (default: the profile's)")
    p.add_argument(
        "--step", choices=["merge", "db", "embed", "enrich-bbox",
                           "enrich-page-source", "enrich-caption", "reembed",
                           "sync"],
        default=None,
        help="Run only a specific step (default: merge, db, embed). "
             "'enrich-bbox' additively backfills segment/table/image bbox from "
             "re-run Stage-3 outputs without re-embedding (index_path is ignored). "
             "'enrich-page-source' additively backfills how many pages of each "
             "document a model transcribed, from the preprocessing report. "
             "'enrich-caption' additively replaces a table/figure caption that "
             "does not open like one with the sentence before its placeholder "
             "in the section text (no model, data_dir is ignored). "
             "'reembed' embeds every item the database maps again, with the "
             "configured embedder, into index_path as a NEW file under the "
             "ids it already has; the database is brought to format 2 (its "
             "Embeddings table) and otherwise not written, the old index "
             "is not written, and an existing file is continued only when "
             "an earlier reembed wrote it. "
             "'sync' merges, then writes each document into the database "
             "under the numbers its sections, tables and figures already "
             "have, and takes every vector whose input changed out of "
             "index_path and the --also files; the embed step and a reembed "
             "of each --also file then embed what is missing.",
    )
    p.add_argument("--also", action="append", default=[], metavar="INDEX",
                   help="With --step sync: a further index built under the "
                        "database's ids (a reembed's file) to take the same "
                        "vectors out of; may be given more than once")
    p.add_argument("--dry-run", action="store_true",
                   help="With --step sync: count what would change, without "
                        "merging and without writing")
    add_profile_argument(p)
    p.add_argument("--force", action="store_true", help="Force re-processing")
    p.add_argument(
        "--log-level", default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
    )
    return p


def main() -> None:
    """CLI entry point."""
    parser = _build_parser()
    args = parser.parse_args()

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s [%(levelname)s] %(name)s %(message)s",
        datefmt="%H:%M:%S",
    )

    profile = resolve_profile(args)
    usage.begin("chunking")
    if profile is not None:
        args.data_dir = args.data_dir or str(profile.processed_dir)
        args.db_path = args.db_path or str(profile.db_path)
        args.index_path = args.index_path or str(profile.index_path)
    missing = [n for n in ("data_dir", "db_path", "index_path") if not getattr(args, n)]
    if missing:
        raise SystemExit(f"missing path(s): {', '.join(missing)} — give them or a --profile")

    try:
        run(
            data_dir=args.data_dir,
            db_path=args.db_path,
            index_path=args.index_path,
            step=args.step,
            force=args.force,
            also=args.also,
            dry_run=args.dry_run,
        )
        sys.exit(0)
    except IncompleteIndex as e:
        log.error("Embedding incomplete: %s", e)
        sys.exit(1)
    except outcome.EveryDocumentFailed as e:
        log.error("%s", e)
        sys.exit(1)
    except store_schema.MixedIndex as e:
        log.error("Embedding stopped: %s", e)
        log.error("Set EMBEDDING_MODEL to %s to continue the index, or run "
                  "without --step and with --force to embed the whole corpus "
                  "with %s, or set EMBEDDING_ALLOW_MIXED_INDEX=1 to mix them "
                  "on purpose.", e.recorded, e.configured)
        sys.exit(1)
    except Exception as e:
        log.error("Fatal error: %s", e, exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()