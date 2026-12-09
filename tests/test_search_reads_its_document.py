"""The vectors a search ranks for a document are read from that document
(`docpipe.inference.db.get_candidate_faiss_ids`, owner decision 2026-12-08,
"Ja, wie die Ernte": the node check of a rehearsal waited on a read
that walked every vector of the corpus once per document, 100 ms a call on
the 505,816 vectors of the KWP corpus).

The promise: the candidates of a document are its own vectors of the wanted
types, the sections' first, then the tables', then the figures', each by
owner, type, piece and part, AND reading them takes as many steps however
many other documents the corpus holds. Each half has a case that breaks it by
construction.
"""
from __future__ import annotations

import sqlite3

from docpipe.inference import db
from docpipe.store import schema

ALL_TYPES = sorted(db.SECTION_EMBEDDING_TYPES | db.TABLE_EMBEDDING_TYPES
                   | db.FIGURE_EMBEDDING_TYPES)
KIND_ORDER = {"section": 0, "table": 1, "figure": 2}
# The read as SQLite's planner ordered it by itself: from the vectors of an
# owner kind in the whole corpus to the document.
PLANNERS_OWN = (
    "SELECT e.faiss_id FROM Embeddings e JOIN Sections s "
    "ON e.owner_kind = 'section' AND e.owner_id = s.id "
    "WHERE s.document = ? AND e.embedding_type IN (?, ?)")
FORMAT_1 = """
DROP TABLE "Embeddings";
CREATE TABLE "Embeddings" (
    "faiss_id" INTEGER PRIMARY KEY, "embedding_type" TEXT NOT NULL,
    "owner_kind" TEXT NOT NULL, "owner_id" INTEGER NOT NULL,
    UNIQUE("owner_kind", "owner_id", "embedding_type"));
CREATE INDEX "idx_embeddings_owner" ON "Embeddings"("owner_kind", "owner_id");
"""


def corpus(documents: int, pieces: bool = True) -> tuple:
    """(connection, {document: [vector row, ...]}) of *documents* documents
    of two sections each, a table in each section (the second section's
    written first, so that table ids do not follow the sections) and a
    figure, their vectors written in an order that is none of the promised
    one (faiss ids count down, pieces come last first)."""
    conn = sqlite3.connect(":memory:")
    schema.apply(conn)
    if not pieces:
        conn.executescript(FORMAT_1)
    rows: dict = {}
    vectors: list = []
    for document in range(1, documents + 1):
        conn.execute('INSERT INTO "Documents" ("id", "external_id", "filename") '
                     "VALUES (?, ?, ?)",
                     (document, f"plan{document}", f"plan{document}.pdf"))
        sections = []
        for number in (1, 2):
            cursor = conn.execute(
                'INSERT INTO "Sections" ("document", "section_number") '
                "VALUES (?, ?)", (document, number))
            sections.append(cursor.lastrowid)
        tables = [conn.execute('INSERT INTO "Tables" ("section", "path") '
                               "VALUES (?, 't')", (section,)).lastrowid
                  for section in reversed(sections)]
        figure = conn.execute('INSERT INTO "Images" ("section", "path") '
                              "VALUES (?, 'f')", (sections[0],)).lastrowid
        mine = []
        for section in sections:
            for piece in ((1, 0) if pieces else (None,)):
                mine.append(("section_text", "section", section, piece))
            mine.append(("section_title", "section", section, None))
        for table in tables:
            mine += [("table_vl", "table", table, None),
                     ("table_text", "table", table, None)]
        mine += [("figure_vl", "figure", figure, None),
                 ("figure_text", "figure", figure, None)]
        rows[document] = mine
        vectors += mine
    written = {}
    for faiss_id, (kind_type, kind, owner, piece) in zip(
            range(10 * len(vectors), 0, -10), vectors):
        if pieces:
            conn.execute('INSERT INTO "Embeddings" ("faiss_id", '
                         '"embedding_type", "owner_kind", "owner_id", "piece") '
                         "VALUES (?, ?, ?, ?, ?)",
                         (faiss_id, kind_type, kind, owner, piece))
        else:
            conn.execute('INSERT INTO "Embeddings" VALUES (?, ?, ?, ?)',
                         (faiss_id, kind_type, kind, owner))
        written[(kind_type, kind, owner, piece)] = faiss_id
    found = {document: [(written[row], row[0], row[1], row[2], row[3])
                        for row in mine]
             for document, mine in rows.items()}
    return conn, found


def promised(vectors: list, types=ALL_TYPES) -> list:
    """*vectors* of *types* in the promised order, as the read returns them."""
    chosen = [v for v in vectors if v[1] in types]
    chosen.sort(key=lambda v: (KIND_ORDER[v[2]], v[3], v[1],
                               -1 if v[4] is None else v[4]))
    return [(faiss_id, kind_type, kind, owner)
            for faiss_id, kind_type, kind, owner, _piece in chosen]


def steps(conn: sqlite3.Connection, read) -> int:
    """The virtual machine steps SQLite takes for *read*()."""
    counted = [0]

    def tick():
        counted[0] += 1
        return 0
    conn.set_progress_handler(tick, 1)
    try:
        read()
    finally:
        conn.set_progress_handler(None, 1)
    return counted[0]


def test_a_document_reads_its_own_vectors_of_the_wanted_types_in_order():
    conn, vectors = corpus(3)
    got = db.get_candidate_faiss_ids(conn, 2, ALL_TYPES)
    assert got == promised(vectors[2])
    # the failure by construction: the order the vectors were written in is
    # not the promised one, and another document's vectors are others
    written = [(v[0], v[1], v[2], v[3]) for v in vectors[2]]
    assert written != got and sorted(written) == sorted(got)
    assert not set(got) & set(promised(vectors[3]))
    tables_only = sorted(db.TABLE_EMBEDDING_TYPES)
    assert (db.get_candidate_faiss_ids(conn, 2, tables_only)
            == promised(vectors[2], tables_only))
    assert db.get_candidate_faiss_ids(conn, 2, []) == []
    assert db.get_candidate_faiss_ids(conn, 4, ALL_TYPES) == []


def test_a_database_without_pieces_reads_by_owner_and_type():
    conn, vectors = corpus(2, pieces=False)
    assert db.get_candidate_faiss_ids(conn, 1, ALL_TYPES) == promised(vectors[1])


def test_reading_a_document_takes_as_many_steps_in_a_larger_corpus():
    small, _ = corpus(2)
    large, _ = corpus(60)

    def ours(conn):
        return lambda: db.get_candidate_faiss_ids(conn, 1, ALL_TYPES)

    assert steps(small, ours(small)) == steps(large, ours(large))
    # the failure by construction: the planner's own order walks the corpus,
    # and the count sees it
    def planners(conn):
        return lambda: conn.execute(
            PLANNERS_OWN, (1, "section_text", "section_title")).fetchall()

    assert steps(large, planners(large)) > 10 * steps(small, planners(small))
