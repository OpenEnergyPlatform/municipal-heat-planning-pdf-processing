"""
outcome.py: When a step over documents has failed (owner decision
2026-12-01, "Ja, dann scheitern").

A step that had documents to work on and in which every one of them failed
ends with an error, and the job stops there. Where only some fail, the step
ends as it did before: the documents that failed are named in its log, and
a later run takes them up (decision of 2026-11-12). A step with no document
to work on has not failed.

On 2026-12-01 the layout of a rehearsal processed none of its PDFs (OpenCV
was missing from the environment), and every step after it ended with 0
until the database step stopped at a table nothing had made.

Where a step counts its documents:

- Stages 1 to 3 (`preprocessing.pipeline.main`): a PDF whose result is
  None, or that raised.
- The merge, the database and the embed step (`chunking.pipeline.run`): a
  document that could not be merged; a document the database has no row
  for, so nothing of it is written, and the same in the embed step, the
  sync (`chunking.sync.run_sync`, not in a dry run) and the re-embedding
  (`chunking.reembed.run_reembed`).

Stages 4 and 5 and the harvest end with an error already when any document
failed, and the page index when it embedded no page; this rule changes
nothing there.

Author: Felix Vossel
"""
from __future__ import annotations

from typing import Mapping


class EveryDocumentFailed(RuntimeError):
    """Every document a step worked on failed."""


def check(step: str, outcomes: Mapping[str, bool]) -> None:
    """Raise EveryDocumentFailed where *outcomes* (a document's name ->
    whether it came through the step) holds documents and none came
    through."""
    if outcomes and not any(outcomes.values()):
        names = sorted(outcomes)
        raise EveryDocumentFailed(
            f"{step}: every one of its {len(names)} document(s) failed "
            f"({', '.join(names[:5])}{' ...' if len(names) > 5 else ''}); "
            f"the step ends here")
