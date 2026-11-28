"""
choices.py: What the model is asked about a document's rows once they are
read (owner decisions 2026-11-25, on the OEKG's review of a bundle).

A reading asks each value by itself, at its line. What only shows once the
whole document is read is asked afterwards: which of the printed forms of
one name is the name and which its short form, which of the sentences read
for a scenario says what it assumes, whether words read as a region name a
place, which of the names read are one organisation. Each such question is
a step of the flow of its own: a preset of "Ask the model" whose request is
`choose`, standing at the top after the catalogue and before the writing,
with a prompt, inputs, an answer room and a temperature like every question.
The run does these steps once a document is folded, worked out and
completed (`runner.make_chooser`).

What a step asks and what becomes of an answer is the profile's:
`profiles/<name>/choices.py: QUESTIONS`, {preset: questions(report, spec)},
each a list of `Question`; a function that takes a third argument `fields`
is given the fields its step reads (setting `fields`). A question shows numbered things and is answered
with their numbers. Nothing here checks a row: an answer marks rows, and a
question nobody answered leaves them as they were read. An answer that is no
answer to its question (a number it did not show) is asked again with the
reason, as often as the flow says.

Author: Felix Vossel
"""
from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from typing import Callable, Optional

from .blocks import CHOICE, TEXT, Setting

# The kind of the steps (`rules.step_kind`) and of their requests. The kind
# has no prompt: each step names its own (`presets.Preset.prompt`).
CHOOSE = "choose"

# The settings of a step that chooses (owner request 2026-11-27): which
# fields of the Spec it reads, and whether its questions are asked side by
# side or one after the other. That a question is asked only where there are
# at least two things to choose among stays the profile's logic.
FIELDS = "fields"
ORDER = "questions_run"
SIDE_BY_SIDE, IN_ORDER = "side_by_side", "in_order"
RUN_ORDER = Setting(
    ORDER, CHOICE, "how its questions are asked", SIDE_BY_SIDE,
    choices=(SIDE_BY_SIDE, IN_ORDER),
    words=("side by side", "one after the other"),
    help="Side by side: the questions of a document are sent together, as "
    "many at once as the run allows. One after the other: each is sent "
    "after the answer to the one before has come.")


def fields_setting(default: str) -> Setting:
    """The setting that names the fields of the Spec a step reads, by their
    names, several separated by commas; *default* is the profile's."""
    return Setting(
        FIELDS, TEXT, "fields it reads", default,
        help="The fields of the Spec whose values this step asks about, by "
        "their names, several separated by commas. The questions are made "
        "from the values the reading found for these fields.")


def setting_of(node: dict, key: str, default):
    """The value of the setting *key* of the step *node*, *default* where
    its preset does not declare it."""
    from . import blocks
    from .engine import Engine
    if not any(one.key == key for one in blocks.settings_of(node)):
        return default
    return Engine.setting(node, key)


def fields_of(node: dict) -> Optional[tuple]:
    """The fields the step *node* reads, None where it names none (the
    profile's own fields are read)."""
    given = setting_of(node, FIELDS, None)
    names = tuple(name.strip() for name in str(given or "").split(",")
                  if name.strip())
    return names or None


def questions_of(questions: Callable, report, spec, fields) -> list:
    """What *questions* asks of the document, with the fields its step
    reads where it takes them (a parameter named `fields`)."""
    if fields is not None \
            and "fields" in inspect.signature(questions).parameters:
        return list(questions(report, spec, fields=fields))
    return list(questions(report, spec))


@dataclass
class Question:
    """One question about rows of a document.

    *shown* is what the request shows, the variable `question` of the
    step's inputs. *options* are what the form of the answer is built with
    (how many things it shows). *read(reply)* is the answer as the profile
    takes it, or None where the reply is no answer to this question, which
    is then asked again with *why(reply)*. *take(answer)* marks the rows.
    *noted* goes into the trace of the request beside its step: what it is
    asked of (`value`, `parameter`)."""
    shown: dict
    read: Callable
    take: Callable
    options: dict = field(default_factory=dict)
    why: Callable = lambda reply: ""
    noted: dict = field(default_factory=dict)


def not_shown(given, under: str) -> str:
    """The sentence a question is asked again with where its answer named
    a number it did not show under *under* (`wording.say`)."""
    from .wording import say
    return say("number_not_shown", given=given, under=under)


def numbers(given, size: int, least: int = 1) -> Optional[list]:
    """The whole numbers an answer gives under one key, each from *least*
    to *size*, none twice; None where one of them is no such number. A
    number alone counts as a list of one."""
    picks = given if isinstance(given, list) else [given]
    out: list = []
    for pick in picks:
        if isinstance(pick, bool):
            return None
        try:
            pick = int(str(pick).strip())
        except (TypeError, ValueError):
            return None
        if pick < least or pick > size or pick in out:
            return None
        out.append(pick)
    return out
