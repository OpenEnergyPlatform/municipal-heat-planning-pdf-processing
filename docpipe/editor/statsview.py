"""
statsview.py: what the newest statistics file of a harvest says, for the
Spec tab of `docpipe edit` (owner request 2026-11-27, point 6).

The run writes `<harvest>/stats/<pass>-<start>.json` (extraction/stats.py).
The page shows three parts of it where the owner decides: the states of
the coordinates per field and dimension, the wordings the model mapped onto
an entry although no listed spelling matched, and the answers outside a
closed list. This module only reads; it never writes a statistics file and
never judges a count. A file that is missing or cannot be read is said so,
with the reason, and the page shows nothing from it.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

STATS = "stats"


def _count(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) \
        else 0


def _states(raw) -> dict:
    """{field: {dimension: {state: coordinates}}}, the entries of the right
    shape only."""
    out: dict = {}
    if not isinstance(raw, dict):
        return out
    for field, axes in raw.items():
        if not isinstance(axes, dict):
            continue
        for axis, states in axes.items():
            if not isinstance(states, dict):
                continue
            kept = {str(state): _count(n) for state, n in states.items()
                    if isinstance(n, int) and not isinstance(n, bool)}
            if kept:
                out.setdefault(str(field), {})[str(axis)] = kept
    return out


def _rows(raw, keys: tuple, count: str) -> dict:
    """{dimension: [{key: text, ..., count: n}]} from the lists the
    statistics keep per dimension; a row that lacks a key is left out."""
    out: dict = {}
    if not isinstance(raw, dict):
        return out
    for axis, rows in raw.items():
        if not isinstance(rows, list):
            continue
        kept = [{**{k: str(row[k]) for k in keys}, count: _count(row.get(count))}
                for row in rows
                if isinstance(row, dict) and all(k in row for k in keys)]
        if kept:
            out[str(axis)] = kept
    return out


def parts(stats) -> dict:
    """The three parts the Spec tab shows, of one statistics object."""
    stats = stats if isinstance(stats, dict) else {}
    return {
        "documents": _count(stats.get("documents")),
        "tuples": _count(stats.get("tuples")),
        "states": _states(stats.get("coordinates_by_parameter_axis_state")),
        "foreign": _rows(stats.get("read_with_wording_off_the_list"),
                         ("value", "wording"), "coordinates"),
        "outside": _rows(stats.get("answers_outside_the_list"),
                         ("given", "wording"), "answers"),
    }


def newest(folder: Optional[Path], files) -> dict:
    """{"harvest": bool, "file": name or None, "written": time or None,
    "why": reason or None, "stats": the reduced parts or None} for the
    newest `stats/*.json` of the harvest *folder*; *files* reads (`checked`
    and `read`, as the editor's `Files`)."""
    out: dict = {"harvest": folder is not None, "file": None,
                 "written": None, "why": None, "stats": None}
    if folder is None:
        out["why"] = ("No harvest folder was given to the page (--harvest), "
                      "so there are no statistics to show.")
        return out
    try:
        place = files.checked(Path(folder) / STATS)
        found = sorted((p for p in place.glob("*.json") if p.is_file()),
                       key=lambda p: (p.stat().st_mtime, p.name))
    except OSError as exc:
        out["why"] = f"The statistics folder cannot be read: {exc}"
        return out
    if not found:
        out["why"] = ("The harvest folder holds no statistics file "
                      "(stats/*.json), so there are no statistics to show.")
        return out
    last = found[-1]
    out["file"] = last.name
    out["written"] = datetime.fromtimestamp(
        last.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d %H:%M")
    try:
        raw = json.loads(files.read(last).decode("utf-8"))
    except (OSError, ValueError) as exc:
        out["why"] = f"The statistics file cannot be read: {exc}"
        return out
    if not isinstance(raw, dict):
        out["why"] = "The statistics file is not a JSON object."
        return out
    out["stats"] = parts(raw)
    return out
