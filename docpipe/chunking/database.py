"""
database.py: Inserts sections, tables and images from merged data,
and writes FAISS embedding ids back to the database.

Documents themselves are populated by fileprocessing. The database
is the source of truth for what has been embedded and for FAISS id
allocation. Its schema lives only in the database file itself,
readable with `sqlite3 KWP.db .schema`: a checked-in copy of the
schema was removed because nothing read it, and an unchecked second
copy would only record what was once true.

Author: Felix Vossel
"""
from __future__ import annotations

import json
import logging
from collections import Counter
import re
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Optional

from docpipe.artifacts import COVER_KEY, document_dirs
from docpipe.captions import resolve_title
from .context import load_document
from .config import (
    DOCUMENT_JSON,
    PAGE_TRANSCRIPTION_REPORT_JSON,
    SECTIONS_JSON,
    EMBEDDING_TYPE_SECTION_TEXT,
    EMBEDDING_TYPE_SECTION_TITLE,
    EMBEDDING_TYPE_TABLE_TEXT,
    EMBEDDING_TYPE_TABLE_VL,
    EMBEDDING_TYPE_FIGURE_TEXT,
    EMBEDDING_TYPE_FIGURE_VL,
)

log = logging.getLogger(__name__)

# Which owner kind each embedding type belongs to.
_SECTION_TYPES = {EMBEDDING_TYPE_SECTION_TEXT, EMBEDDING_TYPE_SECTION_TITLE}
_TABLE_TYPES = {EMBEDDING_TYPE_TABLE_TEXT, EMBEDDING_TYPE_TABLE_VL}
_FIGURE_TYPES = {EMBEDDING_TYPE_FIGURE_TEXT, EMBEDDING_TYPE_FIGURE_VL}

# Every per-document lookup below must drive from Sections, whose index narrows
# to the one document first. CROSS JOIN pins that order and is otherwise an
# ordinary inner join; with a plain JOIN, SQLite instead drives from Embeddings
# on owner_kind alone and rescans that whole partition once per document —
# 338 ms rather than 1.1 ms per document at corpus scale. Do not "simplify"
# these back to JOIN; test_database.py asserts the resulting query plans.

# Items of one document that already carry an embedding, by piece and part.
_EXISTING_SECTION_SQL = (
    "SELECT s.section_number, e.embedding_type, e.piece, e.part "
    "FROM Sections s CROSS JOIN Embeddings e "
    "  ON e.owner_kind = 'section' AND e.owner_id = s.id "
    "WHERE s.document = ?"
)
_EXISTING_TABLE_SQL = (
    "SELECT s.section_number, t.block_id, e.embedding_type, e.piece, e.part "
    "FROM Sections s CROSS JOIN Tables t ON t.section = s.id "
    "CROSS JOIN Embeddings e "
    "  ON e.owner_kind = 'table' AND e.owner_id = t.id "
    "WHERE s.document = ?"
)
_EXISTING_FIGURE_SQL = (
    "SELECT s.section_number, i.block_id, e.embedding_type, e.piece, e.part "
    "FROM Sections s CROSS JOIN Images i ON i.section = s.id "
    "CROSS JOIN Embeddings e "
    "  ON e.owner_kind = 'figure' AND e.owner_id = i.id "
    "WHERE s.document = ?"
)

# All FAISS ids mapped to one document's items (section + table + figure owners).
_DOCUMENT_FAISS_IDS_SQL = (
    "SELECT e.faiss_id FROM Sections s CROSS JOIN Embeddings e "
    "  ON e.owner_kind = 'section' AND e.owner_id = s.id WHERE s.document = ? "
    "UNION ALL "
    "SELECT e.faiss_id FROM Sections s CROSS JOIN Tables t ON t.section = s.id "
    "CROSS JOIN Embeddings e "
    "  ON e.owner_kind = 'table' AND e.owner_id = t.id WHERE s.document = ? "
    "UNION ALL "
    "SELECT e.faiss_id FROM Sections s CROSS JOIN Images i ON i.section = s.id "
    "CROSS JOIN Embeddings e "
    "  ON e.owner_kind = 'figure' AND e.owner_id = i.id WHERE s.document = ?"
)


def _document_faiss_ids(doc_id: int, connection: sqlite3.Connection) -> list[int]:
    """Every FAISS id currently mapped to this document's items."""
    return [r[0] for r in connection.execute(
        _DOCUMENT_FAISS_IDS_SQL, (doc_id, doc_id, doc_id)
    ).fetchall()]


def connect(db_path: Path) -> sqlite3.Connection:
    """Open a connection with foreign-key enforcement enabled."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    # The embed step now prepares documents in a thread pool while the batches
    # it already has are being written back. sqlite3's default is to give up
    # after 5 s; a batch write on a half-gigabyte database over shared storage
    # can hold the lock longer than that, and the reader would fail rather than
    # wait for it.
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


_thread_state = threading.local()


def _worker_connection(db_path: Path) -> sqlite3.Connection:
    """The calling thread's connection to this DB, opened on first use.

    Each prepare worker asks two questions per document back to back, and every
    one of them used to cost a connect, two PRAGMAs and a close. One slot per
    thread: pointing at another database replaces the connection rather than
    piling connections up.
    """
    key = str(db_path)
    cached = getattr(_thread_state, "conn", None)
    if cached is not None:
        if cached[0] == key:
            return cached[1]
        cached[1].close()
    conn = connect(db_path)
    _thread_state.conn = (key, conn)
    return conn


def _ensure_bbox_columns(connection: sqlite3.Connection) -> None:
    """Add the `bbox` column to Segments/Tables/Images on a DB that predates it."""
    for table in ("Segments", "Tables", "Images"):
        cols = {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')}
        if "bbox" not in cols:
            connection.execute(f'ALTER TABLE "{table}" ADD COLUMN "bbox" TEXT')


def _ensure_page_source_column(connection: sqlite3.Connection) -> None:
    """Add `page_text_transcribed` to Documents on a DB that predates it."""
    cols = {row[1] for row in connection.execute('PRAGMA table_info("Documents")')}
    if "page_text_transcribed" not in cols:
        connection.execute(
            'ALTER TABLE "Documents" ADD COLUMN "page_text_transcribed" INTEGER')


def _ensure_caption_source_column(connection: sqlite3.Connection) -> None:
    """Add `caption_source` to Tables/Images on a DB that predates it."""
    for table in ("Tables", "Images"):
        cols = {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')}
        if "caption_source" not in cols:
            connection.execute(
                f'ALTER TABLE "{table}" ADD COLUMN "caption_source" TEXT')


def _ensure_context_sentence_column(connection: sqlite3.Connection) -> None:
    """Add `context_sentence` to Tables/Images on a DB that predates it: the
    sentence of context the item's vectors were embedded with, NULL for none
    (rule `context_sentence`, chunking/context.py)."""
    for table in ("Tables", "Images"):
        cols = {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')}
        if "context_sentence" not in cols:
            connection.execute(
                f'ALTER TABLE "{table}" ADD COLUMN "context_sentence" TEXT')


def _ensure_table_qa_column(connection: sqlite3.Connection) -> None:
    """Add `qa` to Tables on a DB that predates it. A row written before has
    NULL there, which reads as not checked; it is filled when its document is
    inserted again."""
    cols = {row[1] for row in connection.execute('PRAGMA table_info("Tables")')}
    if "qa" not in cols:
        connection.execute('ALTER TABLE "Tables" ADD COLUMN "qa" TEXT')


def enrich_page_source(db_path: Path, root_dir: Path,
                       *, force: bool = False) -> dict:
    """Record, per document, how many of its pages the MODEL read.

    Eleven plans of the heat-plan corpus have no PDF text layer. Stage 1
    renders those pages and a model transcribes them, and from there Stage 2,
    Stage 3, refinement, chunking and embedding run unchanged and know nothing
    about where the text came from. The section text of those plans is
    therefore itself a model reading, and so is every quote verified against
    it -- a passage can be found, be shown, and still be a transcription of
    something the page did not say.

    The count already exists: preprocessing writes it per document. It just
    never reached the database, so nothing downstream could tell the two
    kinds of plan apart. Additive, no model, one JSON read per directory.
    """
    root_dir = Path(root_dir)
    stats = {"documents": 0, "transcribed": 0, "pages": 0}
    candidates = document_dirs(root_dir, PAGE_TRANSCRIPTION_REPORT_JSON)
    if not candidates:
        log.warning("enrich-page-source: no transcription report under '%s'.",
                    root_dir)
        return stats

    cond = "" if force else " AND page_text_transcribed IS NULL"
    with closing(connect(db_path)) as conn:
        _ensure_page_source_column(conn)
        for pdf_dir in candidates:
            doc_id = _resolve_document_id(pdf_dir.name, conn)
            if doc_id is None:
                continue
            try:
                with open(pdf_dir / PAGE_TRANSCRIPTION_REPORT_JSON,
                          "r", encoding="utf-8") as f:
                    report = json.load(f)
            except (OSError, ValueError) as exc:
                log.warning("enrich-page-source: %s unreadable: %s",
                            pdf_dir.name, exc)
                continue
            pages = int(report.get("pages_transcribed") or 0)
            changed = conn.execute(
                "UPDATE Documents SET page_text_transcribed = ? "
                f"WHERE id = ?{cond}", (pages, doc_id)).rowcount
            if changed:
                stats["documents"] += 1
                stats["pages"] += pages
                if pages:
                    stats["transcribed"] += 1
        conn.commit()
    log.info("enrich-page-source: %d document(s), %d of them model-read "
             "(%d page(s))", stats["documents"], stats["transcribed"],
             stats["pages"])
    return stats


def note_holes(db_path: Path, root_dir: Path) -> dict:
    """Documents.holes of every document under *root_dir* from its merged
    document.json: the tables and figures an earlier stage left without
    content, with why (owner request 2026-11-19, `docpipe.visuals.holes`),
    as JSON, "[]" for none. A document.json merged before it carried them
    leaves the row as it is. Returns {"documents": written, "with_holes":
    documents that have some, "items": tables and figures without content}.
    No model, one JSON read per document."""
    root_dir = Path(root_dir)
    stats = {"documents": 0, "with_holes": 0, "items": 0}
    candidates = document_dirs(root_dir, DOCUMENT_JSON)
    if not candidates:
        return stats
    with closing(connect(db_path)) as conn:
        from docpipe.store.schema import add_missing_column
        add_missing_column(conn, "Documents", "holes", "TEXT")
        for pdf_dir in candidates:
            doc_id = _resolve_document_id(pdf_dir.name, conn)
            if doc_id is None:
                continue
            try:
                with open(pdf_dir / DOCUMENT_JSON, "r", encoding="utf-8") as f:
                    merged = json.load(f)
            except (OSError, ValueError) as exc:
                log.warning("holes: %s unreadable: %s", pdf_dir.name, exc)
                continue
            holes = merged.get("holes") if isinstance(merged, dict) else None
            if not isinstance(holes, list):
                continue
            conn.execute("UPDATE Documents SET holes = ? WHERE id = ?",
                         (json.dumps(holes, ensure_ascii=False), doc_id))
            stats["documents"] += 1
            stats["with_holes"] += bool(holes)
            stats["items"] += len(holes)
        conn.commit()
    log.info("holes: %d document(s) recorded, %d of them with %d table(s) "
             "and figure(s) without content", stats["documents"],
             stats["with_holes"], stats["items"])
    return stats


def cover_rows(merged: dict) -> list:
    """[(title, content, page_number)] of the covers a merged document.json
    keeps apart from its sections (`COVER_KEY`), in their order."""
    out = []
    for cover in merged.get(COVER_KEY) or () if isinstance(merged, dict) \
            else ():
        if isinstance(cover, dict):
            out.append((cover.get("title"), section_content(cover),
                        cover.get("page_number")))
    return out


def note_covers(db_path: Path, root_dir: Path) -> dict:
    """Covers of every document under *root_dir* from its merged
    document.json: the pages stage 4 set aside as put in front of the
    publication (owner decision 2026-12-14), each with its heading, text and
    page. A document whose covers stand as they are keeps their rows and
    their numbers, so that a value read from one still finds it; one whose
    covers changed gets them anew. Returns {"documents": written,
    "covers": rows written}. No model, one JSON read per document."""
    root_dir = Path(root_dir)
    stats = {"documents": 0, "covers": 0}
    candidates = document_dirs(root_dir, DOCUMENT_JSON)
    if not candidates:
        return stats
    ensure_format(db_path)
    with closing(connect(db_path)) as conn:
        for pdf_dir in candidates:
            doc_id = _resolve_document_id(pdf_dir.name, conn)
            if doc_id is None:
                continue
            try:
                with open(pdf_dir / DOCUMENT_JSON, "r", encoding="utf-8") as f:
                    merged = json.load(f)
            except (OSError, ValueError) as exc:
                log.warning("covers: %s unreadable: %s", pdf_dir.name, exc)
                continue
            now = cover_rows(merged)
            held = [tuple(row) for row in conn.execute(
                "SELECT title, content, page_number FROM Covers "
                "WHERE document = ? ORDER BY cover_number", (doc_id,))]
            if held == now:
                continue
            conn.execute("DELETE FROM Covers WHERE document = ?", (doc_id,))
            conn.executemany(
                "INSERT INTO Covers (document, cover_number, title, content, "
                "page_number) VALUES (?, ?, ?, ?, ?)",
                [(doc_id, number, *row) for number, row in enumerate(now)])
            stats["documents"] += 1
            stats["covers"] += len(now)
        conn.commit()
    log.info("covers: %d document(s) written, %d cover(s) set aside",
             stats["documents"], stats["covers"])
    return stats


def enrich_caption(db_path: Path, *, force: bool = False) -> dict:
    """Give every table and figure the sentence that names it. No model.

    Stage 2 links a caption block to a table by distance and, in a plan whose
    tables carry a rounding footnote, links the footnote: 15 of Kassel's 89
    tables were captioned "Hinweis: Wegen der Rundung von Zahlenwerten ...".
    The caption is the only line of a table a model can quote for the table's
    own year, and 240 of 379 tuples from the twelve titled tables carried a
    year read off another table's caption.

    Stage 3 settles this at write time now, but the corpus was built before
    that and re-preprocessing 1.082 plans costs GPU days. The rule is a pure
    function of the section text and the placeholder, so it runs here over
    the finished database instead: one pass, no model, additive.

    `caption_source` records what happened to each row -- 'stage' when the
    stored caption was kept, 'section_text' when it was replaced -- and is
    the resume marker: without `force` a row that already has it is skipped,
    so a second run updates nothing.

    What it does not reach is the vectors. A table is embedded as caption +
    markdown, and that text is built from the merged JSON, not from here, so
    a row marked 'section_text' is a row whose stored vector still encodes
    the footnote. It is not a regression -- the vector is the one that was
    always there -- and what a reader and the model are shown is now right.
    The vector follows when the plan is preprocessed again, where Stage 3
    settles the caption before anything is embedded.
    """
    stats = {"documents": 0, "tables": 0, "images": 0, "resolved": 0}
    cond = "" if force else " AND i.caption_source IS NULL"
    with closing(connect(db_path)) as conn:
        _ensure_caption_source_column(conn)
        documents = [row[0] for row in
                     conn.execute("SELECT id FROM Documents ORDER BY id")]
        for doc_id in documents:
            touched = False
            for table, key in (("Tables", "tables"), ("Images", "images")):
                rows = conn.execute(
                    f"SELECT i.id, i.block_id, i.caption, s.content "
                    f"FROM {table} i JOIN Sections s ON i.section = s.id "
                    f"WHERE s.document = ?{cond}",
                    (doc_id,)).fetchall()
                for row_id, block_id, caption, content in rows:
                    title = resolve_title(caption, content, block_id)
                    source = "stage" if title == caption else "section_text"
                    conn.execute(
                        f"UPDATE {table} SET caption = ?, caption_source = ? "
                        f"WHERE id = ?", (title, source, row_id))
                    stats[key] += 1
                    if source == "section_text":
                        stats["resolved"] += 1
                    touched = True
            if touched:
                stats["documents"] += 1
        conn.commit()
    log.info("enrich-caption: %d document(s), %d table(s) + %d figure(s) seen, "
             "%d title(s) taken from the section text", stats["documents"],
             stats["tables"], stats["images"], stats["resolved"])
    return stats


def _bbox_json(item: dict) -> Optional[str]:
    """Serialise an item's `bbox` (a list of rects) to JSON text, or None."""
    b = item.get("bbox")
    return json.dumps(b, ensure_ascii=False) if b else None


def _qa_json(item: dict) -> Optional[str]:
    """Serialise a table's `qa` (what stage 5 measured) to JSON text, or None
    where it measured nothing."""
    q = item.get("qa")
    return json.dumps(q, ensure_ascii=False) if q else None


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------

def _get_document_id(filename: str, connection: sqlite3.Connection) -> Optional[int]:
    """Look up the document ID by filename."""
    row = connection.execute(
        "SELECT id FROM Documents WHERE filename = ?", (filename,)
    ).fetchone()
    return row[0] if row else None


def _resolve_document_id(pdf_name: str, connection: sqlite3.Connection) -> Optional[int]:
    """
    Resolve a PDF directory name to a document ID.

    Tries pdf_name + '.pdf' first (the common case), then pdf_name alone.
    """
    doc_id = _get_document_id(pdf_name + ".pdf", connection)
    if doc_id is None:
        doc_id = _get_document_id(pdf_name, connection)
    return doc_id


def _sections_exist(document_id: int, connection: sqlite3.Connection) -> bool:
    """Check if sections for this document are already in the DB."""
    row = connection.execute(
        "SELECT EXISTS(SELECT 1 FROM Sections WHERE document = ?)",
        (document_id,)
    ).fetchone()
    return bool(row[0])


def _page_id(
    document_id: int,
    page_number: Optional[int],
    connection: sqlite3.Connection,
    cache: dict[int, int],
) -> Optional[int]:
    """Get-or-create the Pages row for (document, page_number); cached per run."""
    if page_number is None:
        return None
    if page_number in cache:
        return cache[page_number]
    connection.execute(
        "INSERT OR IGNORE INTO Pages (document, page_number) VALUES (?, ?)",
        (document_id, page_number),
    )
    row = connection.execute(
        "SELECT id FROM Pages WHERE document = ? AND page_number = ?",
        (document_id, page_number),
    ).fetchone()
    cache[page_number] = row[0]
    return row[0]


# ---------------------------------------------------------------------------
# Delete (for --force)
# ---------------------------------------------------------------------------

def _delete_document_content(document_id: int, connection: sqlite3.Connection) -> None:
    """
    Delete all content for a document so it can be cleanly re-inserted.

    Embeddings are polymorphic (no FK) and must be deleted explicitly first;
    Sections/Pages then cascade to their children.
    """
    _delete_document_embeddings(document_id, connection)
    connection.execute("DELETE FROM Sections WHERE document = ?", (document_id,))
    connection.execute("DELETE FROM Covers WHERE document = ?", (document_id,))
    connection.execute("DELETE FROM Pages WHERE document = ?", (document_id,))


def _delete_document_embeddings(document_id: int, connection: sqlite3.Connection) -> None:
    """Delete every Embeddings row whose owner belongs to this document."""
    connection.execute(
        "DELETE FROM Embeddings WHERE owner_kind = 'section' AND owner_id IN "
        "(SELECT id FROM Sections WHERE document = ?)",
        (document_id,),
    )
    connection.execute(
        "DELETE FROM Embeddings WHERE owner_kind = 'table' AND owner_id IN "
        "(SELECT t.id FROM Tables t JOIN Sections s ON t.section = s.id "
        " WHERE s.document = ?)",
        (document_id,),
    )
    connection.execute(
        "DELETE FROM Embeddings WHERE owner_kind = 'figure' AND owner_id IN "
        "(SELECT i.id FROM Images i JOIN Sections s ON i.section = s.id "
        " WHERE s.document = ?)",
        (document_id,),
    )


# ---------------------------------------------------------------------------
# Insert (Step 2)
# ---------------------------------------------------------------------------

def section_content(section: dict) -> str:
    """A merged section's text as the Sections row holds it."""
    content = section.get("content", "")
    if isinstance(content, list):
        content = "\n".join(str(c) for c in content)
    return content


def table_values(section_id: Optional[int], t: dict) -> tuple:
    """A merged table as its Tables row holds it: (section, block_id, path,
    page_number, caption, markdown, bbox, qa, context_sentence); the
    sentences of a table asked in parts as one JSON list (`context.stored`)."""
    from .context import stored
    return (section_id, t.get("id"), t.get("path", ""), t.get("page_number"),
            t.get("caption"), t.get("markdown"), _bbox_json(t), _qa_json(t),
            stored(t.get("context_sentence")))


def image_values(section_id: Optional[int], fig: dict) -> tuple:
    """A merged figure as its Images row holds it: (section, block_id, path,
    page_number, caption, description, bbox, context_sentence)."""
    from .context import stored
    return (section_id, fig.get("id"), fig.get("path", ""), fig.get("page_number"),
            fig.get("caption"), fig.get("description"), _bbox_json(fig),
            stored(fig.get("context_sentence")))


def page_rows(section: dict) -> list:
    """The pages a merged section covers, as SectionPages holds them."""
    return sorted({pno for pno in section.get("pages", []) or []
                   if pno is not None})


def segment_rows(section: dict) -> list:
    """A merged section's segments as Segments holds them: (ordinal, page
    number, kind, ref, text, bbox), the ones a row is written for."""
    rows = []
    for ordinal, seg in enumerate(section.get("segments", []) or []):
        if not isinstance(seg, dict) or seg.get("page") is None:
            continue
        kind = seg.get("kind")
        if kind not in ("text", "table", "figure"):
            continue
        rows.append((ordinal, seg.get("page"), kind, seg.get("ref"),
                     seg.get("text"), _bbox_json(seg)))
    return rows


def insert_provenance(
    document_id: int,
    section_id: int,
    section: dict,
    connection: sqlite3.Connection,
    page_cache: dict[int, int],
) -> None:
    """Write one section's SectionPages and Segments rows."""
    # SectionPages: the distinct pages this chunk covers.
    connection.executemany(
        "INSERT OR IGNORE INTO SectionPages (section, page) VALUES (?, ?)",
        [(section_id, _page_id(document_id, pno, connection, page_cache))
         for pno in page_rows(section)],
    )
    # Segments: ordered, page-tagged content pieces (fine provenance).
    connection.executemany(
        "INSERT INTO Segments (section, ordinal, page, kind, ref, text, bbox) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(section_id, ordinal, _page_id(document_id, page, connection, page_cache),
          kind, ref, text, bbox)
         for ordinal, page, kind, ref, text, bbox in segment_rows(section)],
    )


def _insert_sections(
    document_id: int,
    merged_data: dict,
    connection: sqlite3.Connection,
) -> None:
    """
    Insert all sections (with page provenance), tables and images for one
    document. Sections are numbered by their index in the sections list.

    A section's children go out per statement, not per row: the corpus holds
    hundreds of thousands of segments and one execute() each is that many
    round trips into sqlite for nothing.
    """
    # Segments.page / SectionPages.page are FKs to Pages.id, not page numbers.
    page_cache: dict[int, int] = {}

    for sec_idx, section in enumerate(merged_data.get("sections", [])):
        cursor = connection.execute(
            "INSERT INTO Sections (document, section_number, title, content, page_number) "
            "VALUES (?, ?, ?, ?, ?)",
            (document_id, sec_idx, section.get("title"), section_content(section),
             section.get("page_number")),
        )
        section_id = cursor.lastrowid

        insert_provenance(document_id, section_id, section, connection, page_cache)

        connection.executemany(
            "INSERT INTO Tables (section, block_id, path, page_number, caption, markdown, bbox, qa, "
            "context_sentence) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [table_values(section_id, t) for t in section.get("tables", [])],
        )

        connection.executemany(
            "INSERT INTO Images (section, block_id, path, page_number, caption, description, bbox, "
            "context_sentence) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [image_values(section_id, fig) for fig in section.get("figures", [])],
        )


def update_database(
    db_path: Path,
    root_dir: Path,
    *,
    force: bool = False,
) -> dict:
    """
    Read merged output.json for each PDF and insert its sections, page
    provenance, tables and images into the database.

    Documents must already exist in the DB (created by fileprocessing).
    Returns {document: whether it is in the database now}: False for a
    document the database has no row for, whose content is not written
    (`outcome.check`).
    """
    root_dir = Path(root_dir)

    candidates = document_dirs(root_dir, DOCUMENT_JSON)
    written: dict = {}

    if not candidates:
        log.warning("No PDF directories with merged output found in '%s'.", root_dir)
        return written

    log.info("Step 2: Inserting sections for %d documents", len(candidates))
    # The tables of this code's format, Covers among them.
    ensure_format(db_path)

    with closing(connect(db_path)) as conn:
        _ensure_bbox_columns(conn)
        _ensure_table_qa_column(conn)
        _ensure_context_sentence_column(conn)
        for i, pdf_dir in enumerate(candidates):
            pdf_name = pdf_dir.name
            doc_id = _resolve_document_id(pdf_name, conn)

            if doc_id is None:
                log.warning(
                    "[%d/%d] Document not found in DB for '%s' – skipping",
                    i + 1, len(candidates), pdf_name,
                )
                written[pdf_name] = False
                continue

            written[pdf_name] = True
            if _sections_exist(doc_id, conn) and not force:
                log.debug("[%d/%d] '%s' already populated – skipping", i + 1, len(candidates), pdf_name)
                continue

            if force and _sections_exist(doc_id, conn):
                _delete_document_content(doc_id, conn)

            merged_data = load_document(pdf_dir)

            _insert_sections(doc_id, merged_data, conn)
            conn.commit()

            n_sec = len(merged_data.get("sections", []))
            n_tbl = sum(len(s.get("tables", [])) for s in merged_data["sections"])
            n_fig = sum(len(s.get("figures", [])) for s in merged_data["sections"])
            n_seg = sum(len(s.get("segments", []) or []) for s in merged_data["sections"])
            log.info(
                "[%d/%d] %s: %d sections, %d tables, %d images, %d segments",
                i + 1, len(candidates), pdf_name, n_sec, n_tbl, n_fig, n_seg,
            )

    note_holes(db_path, root_dir)
    note_covers(db_path, root_dir)
    log.info("Step 2 complete.")
    return written


# ---------------------------------------------------------------------------
# Additive bbox backfill (non-destructive)
# ---------------------------------------------------------------------------

# SECTIONS_JSON, imported above, carries the raw geometry-bearing sections:
# the source of bbox. Refinement rewrites the text and drops the boxes.


def _norm_seg_text(text: Optional[str]) -> str:
    """Whitespace-collapsed key for matching a text segment across JSON/DB."""
    return re.sub(r"\s+", " ", text or "").strip()


def _bbox_lookups_from_stage3(stage3: dict) -> tuple[dict, dict]:
    """
    Build (media_by_id, text_by_page_text) bbox lookups from a Stage-3 doc.

    media_by_id:       block id           → bbox JSON  (tables + figures + media segments)
    text_by_page_text: (page, norm_text)  → bbox JSON  (text segments)
    """
    media_by_id: dict[str, str] = {}
    text_by_page_text: dict[tuple, str] = {}
    for section in stage3.get("sections", []):
        for item in (section.get("tables") or []) + (section.get("figures") or []):
            if isinstance(item, dict) and item.get("id") and item.get("bbox"):
                media_by_id[item["id"]] = json.dumps(item["bbox"], ensure_ascii=False)
        for seg in section.get("segments") or []:
            if not isinstance(seg, dict) or not seg.get("bbox"):
                continue
            bbox_json = json.dumps(seg["bbox"], ensure_ascii=False)
            if seg.get("kind") == "text":
                text_by_page_text[(seg.get("page"), _norm_seg_text(seg.get("text")))] = bbox_json
            elif seg.get("ref"):
                media_by_id.setdefault(seg["ref"], bbox_json)
    return media_by_id, text_by_page_text


def enrich_bbox(db_path: Path, root_dir: Path, *, force: bool = False) -> dict:
    """
    Backfill the `bbox` column on existing Segments/Tables/Images rows from
    Stage-3 outputs, updating that column only — no delete, re-embed or re-chunk.

    Requires Stage 3 to have been re-run so each doc's sections.json
    carries the geometry. `force` also re-derives rows that already have a bbox;
    by default those are skipped, so a partial run resumes. Returns a stats dict
    of updated counts.
    """
    root_dir = Path(root_dir)
    stats = {"documents": 0, "segments": 0, "tables": 0, "images": 0}

    candidates = document_dirs(root_dir, SECTIONS_JSON)
    if not candidates:
        log.warning("enrich-bbox: no Stage-3 outputs found under '%s'.", root_dir)
        return stats

    log.info("enrich-bbox: %d documents", len(candidates))
    cond = "" if force else " AND bbox IS NULL"

    with closing(connect(db_path)) as conn:
        _ensure_bbox_columns(conn)
        for pdf_dir in candidates:
            doc_id = _resolve_document_id(pdf_dir.name, conn)
            if doc_id is None:
                continue

            with open(pdf_dir / SECTIONS_JSON, "r", encoding="utf-8") as f:
                stage3 = json.load(f)
            media_by_id, text_by_page_text = _bbox_lookups_from_stage3(stage3)
            if not media_by_id and not text_by_page_text:
                continue

            rows = conn.execute(
                "SELECT sg.id, p.page_number, sg.kind, sg.ref, sg.text "
                "FROM Segments sg "
                "JOIN Sections s ON sg.section = s.id "
                "JOIN Pages p ON sg.page = p.id "
                f"WHERE s.document = ?{cond}",
                (doc_id,),
            ).fetchall()
            for seg_id, page_number, kind, ref, text in rows:
                if kind == "text":
                    bbox_json = text_by_page_text.get((page_number, _norm_seg_text(text)))
                else:
                    bbox_json = media_by_id.get(ref)
                if bbox_json is not None:
                    conn.execute("UPDATE Segments SET bbox = ? WHERE id = ?",
                                 (bbox_json, seg_id))
                    stats["segments"] += 1

            for table, key in (("Tables", "tables"), ("Images", "images")):
                for row_id, block_id in conn.execute(
                    f"SELECT t.id, t.block_id FROM {table} t "
                    f"JOIN Sections s ON t.section = s.id "
                    f"WHERE s.document = ?{cond}",
                    (doc_id,),
                ).fetchall():
                    bbox_json = media_by_id.get(block_id)
                    if bbox_json is not None:
                        conn.execute(f"UPDATE {table} SET bbox = ? WHERE id = ?",
                                     (bbox_json, row_id))
                        stats[key] += 1

            conn.commit()
            stats["documents"] += 1

    log.info(
        "enrich-bbox complete: %d docs, %d segments, %d tables, %d images updated",
        stats["documents"], stats["segments"], stats["tables"], stats["images"],
    )
    return stats


# ---------------------------------------------------------------------------
# Embeddings (Step 4)
# ---------------------------------------------------------------------------

def get_existing_embeddings(
    db_path: Path,
    pdf_name: str,
    *,
    doc_id: Optional[int] = None,
) -> set[tuple]:
    """
    Items of this PDF that already have embeddings, as a set of
    (embedding_type, section_index, item_id, piece, part) — item_id is the
    table/figure block id, None for section-level embeddings; piece None for
    a vector of a whole owner written before pieces. Empty if the doc is
    unknown.

    Runs on the calling thread's connection. Pass `doc_id` when the caller has
    already resolved it — the prepare loop asks document_id() first.
    """
    existing: set[tuple] = set()

    conn = _worker_connection(db_path)
    if doc_id is None:
        doc_id = _resolve_document_id(pdf_name, conn)
    if doc_id is None:
        return existing

    for section_number, etype, piece, part in conn.execute(
            _EXISTING_SECTION_SQL, (doc_id,)):
        existing.add((etype, section_number, None, piece, part))

    for section_number, block_id, etype, piece, part in conn.execute(
        _EXISTING_TABLE_SQL, (doc_id,)
    ):
        existing.add((etype, section_number, block_id, piece, part))

    for section_number, block_id, etype, piece, part in conn.execute(
        _EXISTING_FIGURE_SQL, (doc_id,)
    ):
        existing.add((etype, section_number, block_id, piece, part))

    return existing


# The FAISS id of each embedded item of one document, by the key
# get_existing_embeddings uses. CROSS JOIN for the same reason as above.
_EMBEDDING_IDS_SQL = (
    "SELECT e.embedding_type, s.section_number, NULL, e.piece, e.part, "
    "e.faiss_id "
    "FROM Sections s CROSS JOIN Embeddings e "
    "  ON e.owner_kind = 'section' AND e.owner_id = s.id WHERE s.document = ? "
    "UNION ALL "
    "SELECT e.embedding_type, s.section_number, t.block_id, e.piece, e.part, "
    "e.faiss_id "
    "FROM Sections s CROSS JOIN Tables t ON t.section = s.id "
    "CROSS JOIN Embeddings e "
    "  ON e.owner_kind = 'table' AND e.owner_id = t.id WHERE s.document = ? "
    "UNION ALL "
    "SELECT e.embedding_type, s.section_number, i.block_id, e.piece, e.part, "
    "e.faiss_id "
    "FROM Sections s CROSS JOIN Images i ON i.section = s.id "
    "CROSS JOIN Embeddings e "
    "  ON e.owner_kind = 'figure' AND e.owner_id = i.id WHERE s.document = ?"
)


def ids_of_document(connection: sqlite3.Connection, doc_id: int) -> dict:
    """{(embedding_type, section_index, item_id, piece, part): faiss_id} of
    one document, read only: what a new index file has to hold under the
    same ids (chunking/reembed.py)."""
    return {(etype, section_number, item_id, piece, part): int(faiss_id)
            for etype, section_number, item_id, piece, part, faiss_id
            in connection.execute(_EMBEDDING_IDS_SQL, (doc_id, doc_id, doc_id))}


def ensure_format(db_path: Path) -> int:
    """Bring the database at *db_path* up to the format of this code
    (`store.schema.migrate`; format 2 gives Embeddings its pieces). Returns
    the format it had."""
    from docpipe.store import schema as store_schema
    with closing(connect(db_path)) as conn:
        return store_schema.migrate(conn)


def wholes_of_index(db_path: Path) -> list:
    """The FAISS ids of every vector of a whole owner, written before the
    entries of the index were pieces (piece NULL): the embed step takes
    them out of the index and embeds their owners again in pieces."""
    with closing(connect(db_path)) as conn:
        return [int(row[0]) for row in conn.execute(
            "SELECT faiss_id FROM Embeddings WHERE piece IS NULL")]


def drop_wholes(db_path: Path, ids) -> int:
    """Delete the Embeddings rows of *ids*; returns how many went."""
    ids = [int(i) for i in ids]
    if not ids:
        return 0
    with closing(connect(db_path)) as conn:
        conn.executemany("DELETE FROM Embeddings WHERE faiss_id = ?",
                         [(i,) for i in ids])
        conn.commit()
    return len(ids)


def embedding_ids(db_path: Path, doc_id: int) -> dict:
    """`ids_of_document` on the calling thread's connection."""
    return ids_of_document(_worker_connection(db_path), doc_id)


def clear_embedding_ids(db_path: Path, pdf_name: str) -> list[int]:
    """
    Clear all embeddings for a given PDF and return the old FAISS IDs so they
    can be removed from the index.
    """
    old_ids: list[int] = []

    with closing(connect(db_path)) as conn:
        doc_id = _resolve_document_id(pdf_name, conn)
        if doc_id is None:
            return old_ids

        old_ids = _document_faiss_ids(doc_id, conn)
        _delete_document_embeddings(doc_id, conn)
        conn.commit()

    log.info("Cleared %d embedding IDs for '%s'", len(old_ids), pdf_name)
    return old_ids


def get_document_faiss_ids(db_path: Path, pdf_name: str) -> list[int]:
    """
    Read-only snapshot of every FAISS id currently mapped to a document; [] if
    the doc is unknown.

    Must be called BEFORE the db step's --force delete removes the Embeddings
    rows, or the ids are gone and their vectors are orphaned in the index.
    """
    with closing(connect(db_path)) as conn:
        doc_id = _resolve_document_id(pdf_name, conn)
        if doc_id is None:
            return []
        return _document_faiss_ids(doc_id, conn)


def document_id(db_path: Path, pdf_name: str) -> Optional[int]:
    """The Documents row id for this processed directory, or None.

    Asked BEFORE embedding: a directory whose document was never registered
    (renamed in the register, an import that failed, a leftover from an older
    corpus) produces perfectly good vectors that no row can ever point at.

    Shares the calling thread's connection with get_existing_embeddings, which
    the prepare loop calls straight afterwards.
    """
    return _resolve_document_id(pdf_name, _worker_connection(db_path))


def drop_embeddings_missing_from_index(db_path: Path, known_ids) -> int:
    """Delete Embeddings rows whose vector is not in the index. Returns the count.

    A DB row is written per batch, the index is persisted per flush chunk, so a
    crash between the two (an OOM kill, a node failure, a timeout) leaves rows
    pointing at vectors that never reached the file. The next run reads those
    rows as "already embedded" and skips the item forever: the DB says it is
    searchable, the index has nothing, and no error is ever raised. Reconciling
    at startup turns that silent hole into re-work.

    An EMPTY index is not treated as "nothing is embedded" — that is what a
    mistyped index path looks like, and it would delete every row in the
    database. It is refused loudly instead.
    """
    known = {int(i) for i in known_ids}
    if not known:
        log.warning("index holds no vectors — skipping the embedding "
                    "reconciliation instead of dropping every row")
        return 0
    with closing(connect(db_path)) as conn:
        conn.execute("CREATE TEMP TABLE known_ids (faiss_id INTEGER PRIMARY KEY)")
        conn.executemany("INSERT OR IGNORE INTO known_ids VALUES (?)",
                         ((i,) for i in known))
        dropped = conn.execute(
            "DELETE FROM Embeddings WHERE faiss_id NOT IN "
            "(SELECT faiss_id FROM known_ids)").rowcount
        conn.commit()
    if dropped:
        log.warning("%d embedding row(s) had no vector in the index (a crash "
                    "between the DB write and the index save) — cleared, they "
                    "will be embedded again", dropped)
    return int(dropped)


def next_faiss_id(db_path: Path) -> int:
    """
    Smallest FAISS id not currently claimed by any Embeddings row.

    Seed id allocation from here, not from index.ntotal: ntotal is a live count
    and can dip below the high-water mark after an eviction, so it hands back an
    id another row still holds and the faiss_id PK rejects the insert.
    """
    with closing(connect(db_path)) as conn:
        row = conn.execute(
            "SELECT COALESCE(MAX(faiss_id), -1) + 1 FROM Embeddings"
        ).fetchone()
    return int(row[0])


_EMBEDDING_UPSERT_SQL = (
    "INSERT INTO Embeddings (faiss_id, embedding_type, owner_kind, owner_id, "
    "piece, part, page, first_line, last_line) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
    "ON CONFLICT(owner_kind, owner_id, embedding_type, piece, part) "
    "DO UPDATE SET faiss_id = excluded.faiss_id, page = excluded.page, "
    "first_line = excluded.first_line, last_line = excluded.last_line"
)


class EmbeddingWriter:
    """Writes FAISS ids for many batches and many documents over one connection.

    Batches are packed by text length and straddle documents freely, so a
    connection per (batch, document) pair came to roughly one connect, two
    PRAGMAs and a document lookup per embedding. What a document's rows are
    called cannot change while it is being embedded, so every lookup here is
    read once per document and kept.
    """

    def __init__(self, db_path: Path):
        self._conn = connect(db_path)
        self._doc_ids: dict[str, Optional[int]] = {}
        self._sections: dict[int, dict[int, int]] = {}
        self._blocks: dict[tuple[int, str], dict[tuple[int, Optional[str]], int]] = {}

    def __enter__(self) -> "EmbeddingWriter":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def commit(self) -> None:
        """Write what `write` added to disk: once per batch, whatever the
        number of documents it holds (a commit per document of a batch was
        up to twenty commits, each a sync of the file, per batch)."""
        self._conn.commit()

    def close(self) -> None:
        self._conn.commit()
        self._conn.close()

    def _document_id(self, pdf_name: str) -> Optional[int]:
        if pdf_name not in self._doc_ids:
            self._doc_ids[pdf_name] = _resolve_document_id(pdf_name, self._conn)
        return self._doc_ids[pdf_name]

    def _section_ids(self, doc_id: int) -> dict[int, int]:
        """section_number → Sections.id, one query for the whole document."""
        cached = self._sections.get(doc_id)
        if cached is None:
            cached = self._sections[doc_id] = dict(self._conn.execute(
                "SELECT section_number, id FROM Sections WHERE document = ?",
                (doc_id,),
            ))
        return cached

    def _block_ids(self, doc_id: int, table: str) -> dict[tuple[int, Optional[str]], int]:
        """(Sections.id, block_id) → row id for one document's Tables or Images.

        The subquery keeps this one statement per document however many sections
        it has; a parameter list would run into SQLite's variable limit.
        """
        key = (doc_id, table)
        cached = self._blocks.get(key)
        if cached is None:
            cached = self._blocks[key] = {
                (section, block_id): row_id
                for section, block_id, row_id in self._conn.execute(
                    f"SELECT section, block_id, id FROM {table} WHERE section IN "
                    "(SELECT id FROM Sections WHERE document = ?)",
                    (doc_id,),
                )
            }
        return cached

    def write(
        self,
        pdf_name: str,
        records: list[tuple],
    ) -> None:
        """Write one document's share of a batch; see write_embedding_ids_batch.
        A record is (embedding_type, section_index, item_id, faiss_id) and,
        after it, (piece, part, page, first_line, last_line); a record of
        four is piece 0, part 0."""
        if not records:
            return

        doc_id = self._document_id(pdf_name)
        if doc_id is None:
            # This return used to be silent, and it cost 1096 vectors on every
            # single run: the batch is already IN the FAISS index by the time
            # this is called, so dropping its rows leaves that many vectors
            # nothing can resolve, and the next run embeds the same document
            # again. The embed step now skips such documents up front; this
            # stays as the backstop and says so out loud.
            log.error(
                "%s: no Documents row — %d embedding(s) already in the FAISS "
                "index have no row to hang off and cannot be found again. "
                "Register the document or remove its processed directory.",
                pdf_name, len(records))
            return

        sections = self._section_ids(doc_id)
        rows: list[tuple] = []
        unresolved: list[tuple] = []

        for record in records:
            embedding_type, section_index, item_id, faiss_id = record[:4]
            rest = tuple(record[4:9])
            piece, part, page, first_line, last_line = (
                rest + (0, 0, None, None, None)[len(rest):])
            section_db_id = sections.get(section_index)
            if section_db_id is None:
                unresolved.append((embedding_type, item_id))
                continue

            if embedding_type in _SECTION_TYPES:
                owner_kind, owner_id = "section", section_db_id
            elif embedding_type in _TABLE_TYPES:
                owner_kind = "table"
                owner_id = self._block_ids(doc_id, "Tables").get(
                    (section_db_id, item_id))
            elif embedding_type in _FIGURE_TYPES:
                owner_kind = "figure"
                owner_id = self._block_ids(doc_id, "Images").get(
                    (section_db_id, item_id))
            else:
                continue

            if owner_id is None:
                # The vector is in FAISS but has no row to hang off: a search
                # can return it and nothing can say what it is. Counted and
                # reported below rather than skipped in silence.
                unresolved.append((embedding_type, item_id))
                continue

            rows.append((faiss_id, embedding_type, owner_kind, owner_id,
                         piece, part, page, first_line, last_line))

        self._conn.executemany(_EMBEDDING_UPSERT_SQL, rows)

        if unresolved:
            kinds = Counter(t for t, _ in unresolved)
            log.warning(
                "%s: %d of %d embeddings have no owner row (%s). Those vectors "
                "stay in the FAISS index with nothing in the database to "
                "explain them — a search can return one and get no answer.",
                pdf_name, len(unresolved), len(records),
                ", ".join(f"{k}={n}" for k, n in sorted(kinds.items())),
            )


def write_embedding_ids_batch(
    db_path: Path,
    pdf_name: str,
    records: list[tuple],
) -> None:
    """
    Write FAISS embedding ids to the DB in one transaction.

    `records` are (embedding_type, section_index, item_id, faiss_id, piece,
    part, page, first_line, last_line); item_id is the table/figure block
    id, None for sections. Records whose owner row
    cannot be resolved are skipped and counted — the vector is already in the
    FAISS index, so skipping one means index and database have drifted apart,
    which is worth a line in the log rather than silence.

    One-shot wrapper. The embed loop keeps a single EmbeddingWriter for the
    whole chunk instead of reconnecting per batch and document.
    """
    if not records:
        return

    with EmbeddingWriter(db_path) as writer:
        writer.write(pdf_name, records)
