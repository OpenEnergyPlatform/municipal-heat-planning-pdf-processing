"""
reading.py: The one JSON object a stage asked a model for, or why there is none.

Refinement, the visuals stage and page transcription ask for a JSON object
inside a reply schema. What comes back is read here, and read strictly: the
reply is that object and nothing else. Nothing is stripped (code fences, think
blocks), nothing is cut out of surrounding text, no bracket is closed, and
nothing is salvaged from a reply that was cut off. Every softener of that kind
turned a defective answer into content that then stood in a file as if it had
been read. A reply that is not exactly the object is classified instead, and
the stage asks again with the cause named (`say`), splits the request when the
reply was cut off, or ends the unit as a `Hole` that carries the cause.

The causes are the harvest's (`extraction.runner._reply_fault`), in its order;
a test holds the two against each other, so neither can drift. The harvest does
not call this module: it keeps its own reader and its own sentences.

The sentences the model hears are the profile's, in the language of that
profile's prompts for these stages
(`profiles/<name>/prompts/reading/phrases.json`, `docpipe/phrases.py`; a
table in its `reading.py` until 2026-11-10).

Author: Felix Vossel
"""
from __future__ import annotations

import contextlib
import contextvars
import json
from dataclasses import dataclass
from typing import Callable, Optional

from . import phrases as phrase_files
from . import shared
from .profile import ENV_VAR, Profile, active_profile

MODULE = "reading"

# Why a reply is not the object that was asked for. `wrong_shape` is the
# label of an object that was read well and is no use to the stage (a window
# whose list holds no section); `read` itself never gives it.
CAUSES = ("cut_off", "reasoning_only", "empty", "no_object", "syntax",
          "outside_text", "not_an_object", "missing_key", "wrong_shape")

# Why a unit ended without a result: a cause above, the server refusing the
# request itself (a 4xx), the server not answering at all, or an error of the
# stage's own after the reply had arrived.
HOLE_CAUSES = CAUSES + ("refused", "not_served", "error")


@dataclass(frozen=True)
class Hole:
    """A unit (a window, a cut request, an item, a page) that has no result,
    and the reason it has none. *detail* is for the log, not for a decision."""
    cause: str
    detail: str = ""

    def __post_init__(self) -> None:
        if self.cause not in HOLE_CAUSES:
            raise ValueError(f"{self.cause!r} is no cause of a hole; one of: "
                             f"{', '.join(HOLE_CAUSES)}")


# Checked as a set when first read: a profile that forgets one hears about it
# before the first request, not when that sentence is first needed.
REQUIRED = frozenset({
    "shape_rule", "reasoning_only", "empty", "no_object", "syntax",
    "outside_text", "not_an_object", "key_missing", "key_not_a_list",
    "key_not_text", "asked_anew", "syntax_shown", "outside_text_shown",
})

# What a comment said above a sentence while the sentences were tables in
# the profiles' modules: said once here, and shown there by the editor
# (`docpipe edit`).
NOTES = {
    "shape_rule": (
        "what is said back whatever went wrong: the shape that was asked "
        "for"),
}

# Complete tables per profile name: built once, whole before any thread sees
# one.
_checked = shared.PerKey("reading phrases")

# The profile that speaks where none is in force. The stages that write a
# corpus stop without a profile; the chat does not, it answers on the built-in
# one, and says so (`inference.wording.chat_profile`).
_SPEAKER: contextvars.ContextVar = contextvars.ContextVar(
    "reading_profile", default=None)


@contextlib.contextmanager
def speaking(profile: Profile):
    """Inside the block the sentences are *profile*'s, where a caller has a
    profile that is not the ambient one. A profile that is in force still
    speaks for the calls that name none outside the block."""
    token = _SPEAKER.set(profile)
    try:
        yield
    finally:
        _SPEAKER.reset(token)


def phrases(profile: Optional[Profile] = None) -> dict:
    """The profile's sentences, complete. Read once per profile."""
    profile = profile or _SPEAKER.get() or active_profile()
    if profile is None:
        raise LookupError(f"reading a model's reply needs a profile; set "
                          f"${ENV_VAR}")

    def build() -> dict:
        got = phrase_files.table(profile, MODULE)
        missing = sorted(REQUIRED - set(got))
        if missing:
            raise LookupError(
                f"the reading sentences of profile {profile.name!r} are "
                f"missing {missing} "
                f"({phrase_files.path_of(profile, MODULE)})")
        return got
    return _checked.get(profile.name, build)


def say(phrase: str, /, **values) -> str:
    """One sentence of the ambient profile, with its names filled in."""
    text = phrases()[phrase]
    return text.format(**values) if values else text


class Said(str):
    """A correction that quotes the reply it is about (`read`'s sentence for
    a reply that broke), and *shown*, the same without the quote, for the
    request that shows the reply as a turn of its own (`again`). Still the
    plain sentence for everything that only reads it."""
    shown: str

    def __new__(cls, text: str, shown: str):
        made = super().__new__(cls, text)
        made.shown = shown
        return made


def with_note(messages: list, note: str) -> list:
    """*messages* with *note* said at their end: in the last message where
    that is the user's, else as a message of its own."""
    last = messages[-1] if messages else None
    if not last or last.get("role") != "user":
        return [*messages, {"role": "user", "content": note}]
    content = last.get("content")
    joined = (f"{content}\n\n{note}" if isinstance(content, str)
              else [*(content or ()), {"type": "text", "text": note}])
    return [*messages[:-1], {**last, "content": joined}]


def again(base: list, reply, correction: str, cause: str,
          fits: Optional[Callable[[list], bool]] = None,
          echo: bool = True) -> list:
    """The messages of the next attempt after a reply that could not be read
    (owner decision 2026-11-17: nothing is cut): *base*, the whole reply as
    the model's turn (*echo*, else none) and what was wrong with it
    (*correction*; where the reply is shown, a `Said` correction leaves its
    quote out, so the reply is in the request once), where that fits the
    window (*fits*; without one it fits). Else *base* asked anew, its cause
    named in one sentence at its end (`asked_anew`), and neither the reply
    nor anything quoted from it."""
    if echo:
        correction = getattr(correction, "shown", correction)
        tried = [*base, {"role": "assistant",
                         "content": reply if isinstance(reply, str) else ""},
                 {"role": "user", "content": correction}]
    else:
        tried = with_note(list(base), correction)
    if fits is None or fits(tried):
        return tried
    return with_note(list(base), say("asked_anew", cause=cause) + _shape())


def loads_object(text) -> Optional[dict]:
    """The one JSON object a reply was asked for, or None.

    Whitespace around it is no text. Anything else around it, a fence, a think
    block, a second object, prose, is not this object.
    """
    text = (text or "").strip()
    if not text:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def first(response):
    """The first choice of a response; None when it carries none."""
    choices = getattr(response, "choices", None)
    return choices[0] if choices else None


_DECODER = json.JSONDecoder()


def _shape() -> str:
    """What is said back whatever went wrong: the shape that was asked for.
    Looked up when a reply failed, so a reply that is fine needs no table."""
    return say("shape_rule")


_KEY_NOT = {list: "key_not_a_list", str: "key_not_text"}


def read(choice, key: Optional[str] = None, of: type = list) -> tuple:
    """(object, "", "") for a reply that is exactly one JSON object; else
    (None, cause, sentence) for the retry.

    *key*, when given, has to be in the object as an instance of *of* (a list
    for a window's sections, text for a table's markdown). The sentence is
    empty for a reply that was cut off: that reply is never asked again as it
    stands, the stage splits the request or gives the unit more room.

    *choice* is the first choice of a response (`first`), None for a response
    without one, which is an empty reply.
    """
    message = getattr(choice, "message", None)
    content = getattr(message, "content", None)
    text = content.strip() if isinstance(content, str) else ""
    thought = getattr(message, "reasoning_content", None)
    thought = thought.strip() if isinstance(thought, str) else ""
    ran_out = getattr(choice, "finish_reason", None) == "length"

    data = loads_object(text)
    if data is not None:
        # Present first: for `of=object` (a key of any kind) a missing key
        # would otherwise be the None that `.get` hands back, an instance of
        # object, and a reply without its answer would read as one.
        if key is None or (key in data and isinstance(data[key], of)):
            return data, "", ""
        which = "key_missing" if key not in data else _KEY_NOT[of]
        return None, "missing_key", say(which, key=key) + _shape()

    if not text and thought:
        # The answer went into the think block and the reply stayed empty.
        return None, "reasoning_only", say("reasoning_only") + _shape()
    if not text:
        return ((None, "cut_off", "") if ran_out
                else (None, "empty", say("empty") + _shape()))
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        # A reply that ran into its limit is unreadable BECAUSE it was cut, so
        # its syntax error is the consequence and not the cause.
        if ran_out:
            return None, "cut_off", ""
        start = text.find("{")
        if start == -1:
            return None, "no_object", say("no_object") + _shape()
        try:
            _obj, end = _DECODER.raw_decode(text, start)
        except json.JSONDecodeError:
            # The whole reply, with the place where it breaks named
            # (owner decision 2026-11-17: nothing is cut).
            return None, "syntax", Said(
                say("syntax", position=exc.pos - start, message=exc.msg,
                    around=text) + _shape(),
                say("syntax_shown", position=exc.pos - start,
                    message=exc.msg) + _shape())
        extra = (text[:start] + text[end:]).strip()
        return None, "outside_text", Said(
            say("outside_text", extra=extra) + _shape(),
            say("outside_text_shown") + _shape())
    # It parsed, and `loads_object` did not take it: not an object.
    return None, "not_an_object", say(
        "not_an_object", kind=type(parsed).__name__) + _shape()
