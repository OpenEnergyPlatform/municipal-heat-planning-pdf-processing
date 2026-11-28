"""
wordlists.py: The word lists of the KWP profile that a person keeps in data
files of this folder (declared in `profile.DATA_FILES`, edited in the Sources
tab of `docpipe edit`), read once when the module is imported.

- konvoi_prefixes.json: file-name prefixes that are not a place name.
- graph_labels_en.json: the English captions of the graph's coordinates.

Author: Felix Vossel
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
KONVOI_PREFIXES_PATH = HERE / "konvoi_prefixes.json"
GRAPH_LABELS_PATH = HERE / "graph_labels_en.json"
# the prefix of a caption of an axis' `out:` entries
OUT_PREFIX = "out:"


def _entries(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# Filename prefixes that are not a place name (convoy plans are named after
# their lead municipality, behind one of these).
KONVOI_DROP_PREFIX = frozenset(_entries(KONVOI_PREFIXES_PATH))

_LABELS = _entries(GRAPH_LABELS_PATH)
# Short English captions of the coordinate values that make no OEO class of
# their own: the plan part, and an axis' `out:` entries.
SCENARIO_LABEL_EN = {key: label for key, label in _LABELS.items()
                     if not key.startswith(OUT_PREFIX)}
OUT_LABEL_EN = {key: label for key, label in _LABELS.items()
                if key.startswith(OUT_PREFIX)}
