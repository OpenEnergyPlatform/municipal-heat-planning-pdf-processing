"""
pipeline.py: Orchestrates the imageprocessing stage.

Enriches one PDF's output directory, or every PDF subdirectory under
a root directory with `--batch`, by sending each table and figure
image to a vision language model. `_build_parser` lists the CLI
flags.

Author: Felix Vossel
"""
from __future__ import annotations

import argparse
import copy
import json
import logging
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Optional

from docpipe import inflight, prompts, reading, usage
from docpipe.artifacts import VISUALS_VERSION, document_dirs
from docpipe.profile import add_profile_argument, program, require_profile

from docpipe.llm_preflight import assert_serving

from .config import (
    PROMPT_IDS,
    VLM_API_KEY,
    VLM_MODEL,
    VLM_BASE_URL,
    VLM_NUM_PARALLEL,
    SECTIONS_REFINED_JSON,
    SECTIONS_JSON,
    VISUALS_JSON,
    dump_json_atomic,
    longest_in,
    max_request_tokens,
)
from . import continuation, qa, replies
from .holes import count as count_holes
from .models import ProcessingStats
from .vision import create_client, check_model_available
from .process import process_table, process_figure

log = logging.getLogger(__name__)

# Documents (PDF output dirs) enriched concurrently. Their requests share
# DOC_PARALLEL × VLM_NUM_PARALLEL places (`places`): a document may use every
# place the others leave, so the last documents of a run are not held to
# their own share.
DOC_PARALLEL = inflight.DOC_PARALLEL


def places() -> inflight.Places:
    """The places of the vision model's requests in this process."""
    return inflight.places("vlm", VLM_NUM_PARALLEL, DOC_PARALLEL)


# ---------------------------------------------------------------------------
# Input resolution
# ---------------------------------------------------------------------------

# What this stage reads, best first: the Stage-4 output, else the Stage-3 one.
INPUT_JSONS = (SECTIONS_REFINED_JSON, SECTIONS_JSON)


def _resolve_input(output_dir: Path) -> Optional[Path]:
    """
    Best available input JSON inside a preprocessing output_dir: the Stage-4
    output, else the Stage-3 one. None if neither exists.
    """
    for candidate in INPUT_JSONS:
        p = output_dir / candidate
        if p.exists():
            return p
    return None


def _load_source_texts(output_dir: Path) -> dict[str, str]:
    """
    Maps table id → PyMuPDF source text, for the table QA gate. Empty if
    unreadable.

    Always read from the Stage-3 sections.json rather than the chosen
    input: Stage 4 does not preserve source_text.
    """
    p = output_dir / SECTIONS_JSON
    if not p.exists():
        return {}
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        log.warning("Could not read source texts (%s)", e)
        return {}
    out: dict[str, str] = {}
    for section in data.get("sections", []):
        for t in section.get("tables", []):
            if t.get("source_text"):
                out[t["id"]] = t["source_text"]
    return out


def _document_words(sections: list) -> set[str]:
    """The words of a document's section titles and texts: what the table
    check reads the PDF text under a table against (`qa.unreadable`)."""
    def text(value) -> str:
        if isinstance(value, str):
            return value
        if isinstance(value, list):
            return " ".join(text(v) for v in value)
        if isinstance(value, dict):
            return " ".join(text(v) for v in value.values())
        return ""
    found: set[str] = set()
    for section in sections:
        found |= qa.words(text(section.get("title")))
        found |= qa.words(text(section.get("content")))
    return found


# What an older run wrote for a table or figure it never got an object for:
# the model's plain-text answer, under this status. This version asks for the
# object only and no longer takes such an answer as read; the key is read here
# for the files that carry it, and written nowhere.
PLAIN_TEXT_STATUS = "plain_text"


def collect_cached(data: dict, into: dict) -> None:
    """Into *into*, by id: every table of *data* that carries its markdown
    and every figure that carries its description. What a later run does
    not ask the model for again, and what `docpipe status` counts as done."""
    for section in data.get("sections", []):
        for t in section.get("tables", []):
            if t.get("markdown"):
                into[t["id"]] = t
        for fig in section.get("figures", []):
            if fig.get("description"):
                into[fig["id"]] = fig


# ---------------------------------------------------------------------------
# Single-directory processing
# ---------------------------------------------------------------------------

def run_single(
    output_dir: Path,
    *,
    input_json: Optional[str] = None,
    dry_run: bool = False,
    force: bool = False,
    force_stale: bool = False,
    base_url: Optional[str] = None,
    model: Optional[str] = None,
    holes: Optional[list] = None,
) -> Optional[dict]:
    """
    Sends each table/figure image in one PDF's output directory to the vision
    model and writes the enriched output.

    Caching is item-level: tables that already have a "markdown" key and figures
    that already have a "description" key are reused from a previous enriched
    output unless *force* is set. A table that may continue the table before
    it (`continuation`) is asked after that table, shown its caption and head;
    its cached transcription is reused only where it was asked against the
    table before it. An item the model gave no object for has
    none, says why in "vlm_why", and is asked again by the next run. An item
    an older run stored as a plain-text answer is treated like one described
    under older prompts: said once, with its number, and asked again only with
    *force_stale*. *input_json* is relative to *output_dir*.

    *holes*, when given, gets one entry (`_hole_entry`) for a document with
    items that ended without content.

    Returns:
        Enriched data dict, or None on failure.
    """
    output_dir = Path(output_dir)
    model = model or VLM_MODEL
    out_path = output_dir / VISUALS_JSON

    changed = prompts.check(output_dir, PROMPT_IDS) if out_path.exists() else []
    if changed and not force:
        if force_stale:
            log.info("Prompts changed (%s) – re-describing every item",
                     ", ".join(changed))
            force = True
        else:
            log.warning("Cached items were described with older prompts (%s); "
                        "re-run with --force-stale to redo them", ", ".join(changed))

    cached_items: dict[str, dict] = {}       # id → cached table/figure dict
    if out_path.exists() and not force:
        try:
            with open(out_path, "r", encoding="utf-8") as f:
                cached_data = json.load(f)
            collect_cached(cached_data, cached_items)
            plain = [i for i, item in cached_items.items()
                     if item.get("vlm_status") == PLAIN_TEXT_STATUS]
            if plain and force_stale:
                log.info("%d cached item(s) were stored as a plain-text "
                         "answer by an older run, describing them again",
                         len(plain))
                for item_id in plain:
                    del cached_items[item_id]
            elif plain:
                log.warning("%d cached item(s) were stored as a plain-text "
                            "answer by an older run, which is no longer "
                            "taken as read; re-run with --force-stale to "
                            "ask for them again", len(plain))
            if cached_items:
                log.info(
                    "Loaded %d cached items from previous run: %s",
                    len(cached_items), out_path,
                )
        except (json.JSONDecodeError, KeyError) as e:
            log.warning("Could not load cache (%s), processing all items", e)

    if input_json:
        src_path = output_dir / input_json
    else:
        src_path = _resolve_input(output_dir)

    if src_path is None or not src_path.exists():
        log.error("No input file found in: %s", output_dir)
        return None

    log.info("Loading: %s", src_path)
    with open(src_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    stats = ProcessingStats()
    pending_tables = 0
    pending_figures = 0
    # The tables that may continue the table before them (owner decision
    # 2026-11-06).
    found = continuation.links(data["sections"])

    for section in data["sections"]:
        for t in section.get("tables", []):
            stats.total_tables += 1
            kept = cached_items.get(t["id"])
            if kept is None or (t["id"] in found and kept.get("after")
                                != found[t["id"]]["after"]):
                pending_tables += 1
        for fig in section.get("figures", []):
            stats.total_figures += 1
            if fig["id"] not in cached_items:
                pending_figures += 1

    cached_tables = stats.total_tables - pending_tables
    cached_figures = stats.total_figures - pending_figures

    log.info(
        "Found: %d tables (%d cached, %d pending), "
        "%d figures (%d cached, %d pending) in %d sections",
        stats.total_tables, cached_tables, pending_tables,
        stats.total_figures, cached_figures, pending_figures,
        len(data["sections"]),
    )

    stats.processed_tables = cached_tables
    stats.processed_figures = cached_figures

    if dry_run:
        log.info("Dry-run – skipping processing.")
        log.info(stats.summary())
        return data

    # Everything cached → skip the server, but still merge and write.
    if pending_tables == 0 and pending_figures == 0:
        log.info("All items cached – nothing to process.")
        log.info(stats.summary())
        enriched = _merge_cache(data, cached_items)
        _strip_source_text(enriched)
        _set_version(enriched)
        dump_json_atomic(enriched, out_path)
        return enriched

    # Every request of every document of the run holds one of the role's
    # places while it is out.
    shared_places = places()
    client = inflight.placed(create_client(base_url=base_url), shared_places)
    if not check_model_available(client, model):
        log.error(
            "Model '%s' not available at the vLLM endpoint. Serve it with: "
            "vllm serve <model> --served-model-name %s",
            model, model,
        )
        return None

    # Build the worklist: fill cached figures in place, collect the pending
    # ones, and every run of tables (`continuation.runs`): a run's tables are
    # asked in their order, each where its cache does not stand. The runs go
    # first, the longest first: a run is a chain of requests that wait for
    # each other, and the longest chain is the shortest time the document
    # can take, which it takes only where it starts first. Before, a
    # document's runs went after all its figures, and a run of a hundred
    # tables started last.
    enriched = copy.deepcopy(data)
    # ("figure", section_index, item_index, item, section) or
    # ("tables", [(section_index, item_index)])
    figures: list[tuple] = []

    for si, section in enumerate(enriched["sections"]):
        for fi, f in enumerate(section.get("figures", [])):
            if f["id"] in cached_items:
                section["figures"][fi] = cached_items[f["id"]]
            else:
                figures.append(("figure", si, fi, f, section))
    tasks: list[tuple] = [("tables", run) for run in inflight.longest_first(
        continuation.runs(enriched["sections"], found))] + figures

    log.info(
        "Processing %d pending items (%d table(s) that may continue the "
        "table before them) with the %d places the run's documents share",
        pending_tables + pending_figures, len(found), shared_places.count,
    )
    lock = threading.Lock()
    source_texts = _load_source_texts(output_dir)
    known_words = _document_words(enriched["sections"])

    def _one(kind: str, item: dict, section: dict,
             before: Optional[dict] = None) -> dict:
        try:
            if kind == "table":
                return process_table(
                    item, section, output_dir, client, stats,
                    model=model, lock=lock,
                    source_text=source_texts.get(item["id"], ""),
                    known_words=known_words,
                    before=before,
                )
            return process_figure(
                item, section, output_dir, client, stats,
                model=model, lock=lock,
            )
        except Exception as e:  # never let one item kill the whole run
            log.error("  ✗ %s %s crashed: %s", kind, item.get("id", "?"), e,
                      exc_info=True)
            # An item without content, counted like every other and with the
            # cause an error of our own is.
            with lock:
                stats.hole(kind, "error")
            return {**item, "vlm_why": "error"}

    def _enrich(task: tuple) -> list:
        if task[0] == "figure":
            _kind, si, fi, item, section = task
            return [("figure", si, fi, _one("figure", item, section))]
        run = task[1]
        sections = enriched["sections"]
        items = [sections[si]["tables"][ti] for si, ti in run]
        owner = {item["id"]: sections[si] for item, (si, _ti)
                 in zip(items, run)}
        done = continuation.transcribe_run(
            items, found, cached_items,
            lambda item, before: _one("table", item, owner[item["id"]],
                                      before))
        return [("table", si, ti, res) for (si, ti), res in zip(run, done)]

    if tasks:
        with ThreadPoolExecutor(max_workers=inflight.threads_for(
                len(tasks), shared_places)) as ex:
            for results in ex.map(_enrich, tasks):
                for kind, si, ti, res in results:
                    key = "tables" if kind == "table" else "figures"
                    enriched["sections"][si][key][ti] = res

    # Write unconditionally, to persist partial progress.
    _strip_source_text(enriched)
    _set_version(enriched)
    log.info("Writing: %s", out_path)
    dump_json_atomic(enriched, out_path)
    prompts.record(output_dir, PROMPT_IDS)

    log.info(stats.summary())
    if holes is not None and stats.hole_causes:
        holes.append(_hole_entry(output_dir, stats))
    return enriched


def _hole_entry(output_dir: Path, stats: ProcessingStats) -> dict:
    """What a document left without content, in the units each number counts:
    tables and figures, and how many items each cause is the cause of."""
    return {"document": output_dir.name, "tables": stats.failed_tables,
            "figures": stats.failed_figures, "causes": dict(stats.hole_causes)}


def summarise(holes: list) -> str:
    """One sentence for the items a run left without content, in tables,
    figures and documents. *holes* are the entries `run_single` adds, one per
    document."""
    causes: dict = {}
    for entry in holes:
        for cause, n in entry["causes"].items():
            causes[cause] = causes.get(cause, 0) + n
    return (f"Stage 5: {sum(h['tables'] for h in holes)} table(s) and "
            f"{sum(h['figures'] for h in holes)} figure(s) in {len(holes)} "
            f"document(s) have no content; item(s) by cause: "
            + ", ".join(f"{c} {n}" for c, n in sorted(causes.items()))
            + "; the next run asks only for those")


def _strip_source_text(enriched: dict) -> None:
    """Drop the QA-only source_text from every table before writing the output.

    process_table already strips it on the normal path; this also covers the
    crash-fallback branch.
    """
    for section in enriched.get("sections", []):
        for t in section.get("tables", []):
            if isinstance(t, dict):
                t.pop("source_text", None)


def _set_version(enriched: dict) -> None:
    """Put this file's own version first, in place.

    The output is a copy of its input, and an input read from sections.json
    carries that file's version: the two are counted apart, so whatever the
    copy brought is replaced rather than kept.
    """
    rest = {k: v for k, v in enriched.items() if k != "version"}
    enriched.clear()
    enriched["version"] = VISUALS_VERSION
    enriched.update(rest)


def _merge_cache(data: dict, cached_items: dict[str, dict]) -> dict:
    """Merges cached table/figure dicts into a fresh data structure."""
    merged = copy.deepcopy(data)
    for section in merged["sections"]:
        section["tables"] = [
            cached_items.get(t["id"], t) for t in section.get("tables", [])
        ]
        section["figures"] = [
            cached_items.get(f["id"], f) for f in section.get("figures", [])
        ]
    return merged


# ---------------------------------------------------------------------------
# Batch mode
# ---------------------------------------------------------------------------

def run_batch(
    root_dir: Path,
    **kwargs,
) -> dict[str, bool]:
    """
    Runs enrichment for every document directory under *root_dir*, at any
    depth, that contains one of the expected structured output JSONs.

    Returns:
        Dict mapping directory name → success boolean.
    """
    root_dir = Path(root_dir)
    results: dict[str, bool] = {}

    # The largest first, by the bytes of what each reads: before, the
    # documents went in the order of their folders, and the largest of the
    # scenario rebuild ran alone for 80 minutes at the end (2026-11-11).
    candidates = inflight.largest_first(document_dirs(root_dir, *INPUT_JSONS),
                                        *INPUT_JSONS)

    if not candidates:
        log.warning("No PDF output directories found in '%s'.", root_dir)
        return results

    sep = "=" * 60
    log.info(sep)
    log.info("Batch: %d directories in '%s'", len(candidates), root_dir)
    for d in candidates:
        log.info("  - %s", d.name)
    log.info(sep)

    def _process(d: Path) -> tuple[str, bool]:
        try:
            result = run_single(d, **kwargs)
            return d.name, result is not None
        except Exception as e:
            log.error("Error processing '%s': %s", d.name, e, exc_info=True)
            return d.name, False

    total = len(candidates)
    # Results are collected in the main thread (no dict races).
    doc_workers = DOC_PARALLEL if DOC_PARALLEL > 1 else 1
    if doc_workers > 1:
        log.info("Processing %d dirs with %d concurrent workers", total, doc_workers)
        done = 0
        with ThreadPoolExecutor(max_workers=doc_workers) as ex:
            futures = [ex.submit(_process, d) for d in candidates]
            for fut in as_completed(futures):
                name, ok_flag = fut.result()
                results[name] = ok_flag
                done += 1
                log.info("[%d/%d] %s → %s", done, total, name,
                         "ok" if ok_flag else "FAILED")
    else:
        for i, d in enumerate(candidates):
            log.info("[%d/%d] %s", i + 1, total, d.name)
            name, ok_flag = _process(d)
            results[name] = ok_flag

    ok = sum(1 for v in results.values() if v)
    log.info("%s", sep)
    log.info("Batch complete: %d/%d succeeded", ok, len(candidates))
    log.info(sep)
    return results


# ---------------------------------------------------------------------------
# Unified entry point
# ---------------------------------------------------------------------------

def run(
    input_path: str | Path,
    *,
    batch: bool = False,
    **kwargs,
) -> Optional[dict] | dict[str, bool]:
    """Entry point: auto-selects single or batch mode."""
    input_path = Path(input_path)

    if batch:
        return run_batch(input_path, **kwargs)
    else:
        return run_single(input_path, **kwargs)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=program("docpipe.visuals"),
        description="Image Processing – Vision-LLM enrichment of tables and figures",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
Examples:
  # Single PDF output directory
  python -m docpipe.visuals ./output/my_pdf

  # Batch: all PDF subdirs
  python -m docpipe.visuals ./output/ --batch

  # Dry-run (statistics only)
  python -m docpipe.visuals ./output/my_pdf --dry-run

  # Force re-processing (ignore cache)
  python -m docpipe.visuals ./output/my_pdf --force

  # Custom model / vLLM endpoint
  python -m docpipe.visuals ./output/my_pdf \\
      --model Qwen/Qwen3.5-122B-A10B-FP8 --base-url http://gpu-server:8001/v1
        """,
    )
    p.add_argument(
        "input", nargs="?", default=None,
        help="Preprocessing output directory (single PDF, or root with --batch); "
             "default: the profile's processed directory",
    )
    p.add_argument(
        "--batch", action="store_true",
        help="Process all PDF subdirectories under the input path",
    )
    p.add_argument(
        "--dry-run", action="store_true",
        help="Only report statistics, do not call the vLLM server",
    )
    p.add_argument(
        "--force-stale", action="store_true",
        help="re-describe items whose prompts changed since the cached run",
    )
    p.add_argument(
        "--force", action="store_true",
        help="Re-process even if %s already exists" % VISUALS_JSON,
    )
    p.add_argument(
        "--input-json", default=None,
        help="Override input JSON path (relative to output dir)",
    )
    p.add_argument(
        "--model", default=None,
        help="vLLM vision model / served-model-name (default: %s)" % VLM_MODEL,
    )
    p.add_argument(
        "--base-url", default=None,
        help="vLLM OpenAI-compatible base URL (default: %s)" % VLM_BASE_URL,
    )
    p.add_argument(
        "--count-holes", action="store_true",
        help="Print how many tables, figures and documents under the input "
             "have no content, as three numbers, then exit (what a job "
             "compares to know whether another pass filled any)",
    )
    p.add_argument(
        "--print-context-budget", action="store_true",
        help="Print the worst-case tokens one request needs, then exit "
             "(feed it to the server's --max-model-len)",
    )
    add_profile_argument(p)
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

    profile = require_profile(args)
    usage.begin("visuals")

    if args.input is None:
        args.input = str(profile.processed_dir)
    if args.count_holes:
        print(*count_holes(args.input))
        sys.exit(0)
    # The texts the run shows, measured where it reads them: the documents
    # under --input, in the file --input-json names where it names one.
    budget = max_request_tokens(longest_in(
        args.input, (args.input_json,) if args.input_json else ()))

    # Lets the job script derive --max-model-len from the code instead of
    # restating it in a comment that nothing checks.
    if args.print_context_budget:
        print(budget)
        sys.exit(0)

    # The sentences a retry says are the profile's, and a profile that lacks
    # one hears about it now, not in the middle of the first document. A run
    # that asks nothing of the model (the budget above, a dry run) needs none.
    if not args.dry_run:
        reading.phrases()

    holes: list = []
    common = dict(
        dry_run=args.dry_run,
        force=args.force,
        force_stale=args.force_stale,
        base_url=args.base_url,
        model=args.model,
        holes=holes,
    )

    if args.input_json:
        common["input_json"] = args.input_json

    # The request log of the stage, each document's in its folder (owner
    # request 2026-11-19, A3); a dry run asks nothing and writes none.
    from docpipe.extraction import trace
    if not args.dry_run:
        trace.open_stage(args.input, args.batch, "visuals",
                         prompt_ids=PROMPT_IDS,
                         model=args.model or VLM_MODEL)
    try:
        # The CLI may point at another server than the config default, so the
        # check has to use what run_* will actually talk to.
        if not args.dry_run:
            assert_serving(args.base_url or VLM_BASE_URL, VLM_API_KEY,
                           args.model or VLM_MODEL, budget,
                           what="image enrichment", role="vlm",
                           shapes=dict((replies.TABLE,
                                        replies.TABLE_CONTINUED,
                                        replies.FIGURE)))
        if args.batch:
            results = run_batch(Path(args.input), **common)
            ok = sum(1 for v in results.values() if v)
            code = 0 if ok == len(results) else 1
        else:
            result = run_single(Path(args.input), **common)
            code = 0 if result is not None else 1
        # An item without content is a result with a cause and does not change
        # the exit code; it is said once, in the units it is counted in.
        if holes:
            log.warning("%s", summarise(holes))
        sys.exit(code)
    except Exception as e:
        log.error("Fatal error: %s", e, exc_info=True)
        sys.exit(1)
    finally:
        trace.close_stage()


if __name__ == "__main__":
    main()