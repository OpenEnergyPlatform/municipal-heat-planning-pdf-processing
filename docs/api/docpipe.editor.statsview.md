# docpipe.editor.statsview

`docpipe/editor/statsview.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

statsview.py: what the newest statistics file of a harvest says, for the
Spec tab of `docpipe edit` (owner request 2026-11-27, point 6).

The run writes `<harvest>/stats/<pass>-<start>.json` (extraction/stats.py).
The page shows three parts of it where the owner decides: the states of
the coordinates per field and dimension, the wordings the model mapped onto
an entry although no listed spelling matched, and the answers outside a
closed list. This module only reads; it never writes a statistics file and
never judges a count. A file that is missing or cannot be read is said so,
with the reason, and the page shows nothing from it.

## Functions

### parts

```python
def parts(stats) -> dict
```

The three parts the Spec tab shows, of one statistics object.

### newest

```python
def newest(folder: Optional[Path], files) -> dict
```

{"harvest": bool, "file": name or None, "written": time or None,
"why": reason or None, "stats": the reduced parts or None} for the
newest `stats/*.json` of the harvest *folder*; *files* reads (`checked`
and `read`, as the editor's `Files`).

[Back to the index](../README.md)
