"""
addressed.py: One document read in pieces of numbered lines, one question per
request, every answer an address (owner decisions 2026-11-08 evening, both
profiles).

Every request carries its instruction, the smallest part of the plan that
answers its question, and one question; every answer is an address, a
number or a few words, and code looks up what an address names
(`units.py`). Nothing is a conversation: an answer that did not hold is
asked again as a request of its own, with what did not hold (`follow`), as
often as the flow says, once by default (`flow.Numbers.follow_ups`).

The steps of a document (`Reader`):

1. Its passages as numbered lines and pieces of at most eight
   (`units.Chunk`); a figure transcribed once per run into its caption and
   its numbers and kept under the harvest (`Transcripts`); its image goes
   only to a question about a coordinate that asks for it, once a request
   (`image`, owner decision 2026-11-12). A field of numbers reads a figure
   in the pieces of its numbers, any other field in the piece of its
   caption (`units.pieces_for`).
2. What the plan settles for all its values and its own years, where the
   spec asks them (`Spec.plan_fields`). Where the spec keeps a list of
   works (`Spec.works`), every piece is asked once which of its lines
   speak of another work and which line shows the rest are this
   publication's own (`work`, owner decisions 2026-11-09): a value takes
   the work of the line it stands in only from such a line, else asks its
   own (`work_coordinate`).
3. The fields a document has once (`Parameter.once_per_document`): the
   title page and the pieces a search finds best for a sentence written
   for the field, the run's budget of them, as many a request as the flow
   says, every find kept (`docfield`); a field with a list the budget times
   the flow's factor (`flow.Numbers`).
4. Every other field in every piece, the pieces best first for the
   field's sentences (`find`): each value an address and its words, and
   where the field has a list, its entry (owner decision 2026-11-09).
5. Each coordinate of each value on its own (`coord`): the value's line
   with the head of its table or the sentences beside it, the headings up
   to it, the title page and the plan's settings; the answer an address and
   words, or 0. An entry of a list is asked once per wording (`list`), a
   name of the document's list of scenarios or works once per name
   (`names`), an entry of its own where the words name no such thing. A
   dimension no shown line says (0) is asked again
   with the pieces before and after the value's, then with the pieces a
   search finds best for a sentence of how the plan would print the answer
   (HyDE, `phrase`): the run's budget of them by kind, five a request, the
   model fetching more itself (`search`); what only the value's own passage
   can say is not searched, and no work is. A find from another passage is
   asked whether it speaks about the value (`check`). A year still open is
   asked last with the plan's base and target years.
6. A value stated for a group of scenarios takes the members the document
   names, one row each, where the field takes groups
   (`Parameter.takes_group`).

The two checks are unchanged: a coordinate's quote is the line its address
names, which stands in what the request showed, and its answer stands in
that line (`pipeline.merge_field`). A value is folded as before.

Author: Felix Vossel
"""
from __future__ import annotations

import collections
import contextlib
import contextvars
import copy
import dataclasses
import decimal
import hashlib
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Sequence

import regex

from .. import rules, shared
from . import archive, fields, lookup, trace
from . import flow as flow_map
from .fields import (EXHAUSTED, NUMBER, OUT_OF_SLICE, READ, SAID_UNSTATED,
                     UNBACKED)
from .pipeline import Row, Source, merge_field, row_label
from .reading import (CUT, GETS, NO_ANSWER, TOO_LONG, Read, link_ranges,
                      slots_of, span_rows)
from .units import (Chunk, Cut, Line, cut_pieces, letter_headings,
                    letter_settings, letter_title_page,
                    Passage, Shown, address_of, chunks_of, own_lines,
                    passage_lines, passage_of, pieces_for, sentences_of,
                    short_quote, title_page_of)
from .verify import (canonical_number, flat, left_out, min_quote_chars,
                     numbers_in)
from .spec import group_taken
from .wording import say

log = logging.getLogger(__name__)

# The requests and their prompts, one task each.
KINDS = ("transcribe", "find", "docfield", "coord", "list", "names",
         "search", "check", "follow", "work", "phrase", "assign")
PROMPT_IDS = {kind: f"extraction/{kind}" for kind in KINDS}
# Requests a profile may leave unwritten: the check of a find from another
# passage, the names request and the work request of a run that builds no
# list of names or works (`runner.names_asked`), the sentence a search
# goes with, without which it goes with the field's, and the question of
# which field a number no question took belongs to, without which none is
# asked (`assign`, owner decision 2026-11-17).
OPTIONAL = ("check", "names", "work", "phrase", "assign")

# Why a find or a coordinate's answer does not hold beyond the two checks of
# the harvest: its address names no line the request showed, or its words
# do not stand in the line it names (`schema.DROP_REASONS`).
NOT_AN_ADDRESS = "not_an_address"
WORDS_NOT_IN_LINE = "words_not_in_line"

# What bounds the reading are numbers of the flow (`flow.Numbers`, owner
# decisions 2026-11-08 and 2026-11-09), which a run reads from its profile's
# file (`runner.take_flow`) and a reading made without one takes from the
# default profile's (`flow.default`): the pieces a search shows, first the
# best of each kind up to its share, then the best of the rest, and how many
# a request shows; the lines of a piece; how often an answer that did not hold is asked
# again. The title page, the headings up to a place and the entries of a list
# are shown whole.

# The two fixed entries a names request shows beside the names, each under
# its number with what it means (owner decision 2026-12-14): a name not on
# the document's list yet, and words that name nothing of the list's kind.
# The answer of a names request is always the number of an entry. Until then
# it answered "new" or 0, and 0 was read as "no entry fits": of the names of
# six publications read with an empty list 36 of 37 were answered "new",
# with a list that held other names 62 of 96 were answered 0.
NEW = "new"
NONE = "none"


@dataclass
class Asking:
    """What a box of the flow asks with (`engine.Engine`): its id, which
    every request it sends carries in the trace (`box`); *refused(Found)*
    -> (reason, sentence) of the first own check that refuses a find, None
    where every check lets it be; how often an answer that did not hold is
    asked again, None for the flow's number. Whether a find of another
    passage speaks about the value the question asks itself, in the own
    values of the step after it that checks (`targets.keep_find`)."""
    box: Optional[str] = None
    refused: Optional[Callable] = None
    follow_ups: Optional[int] = None
    # Where the question stands (`engine.Scope`), and the steps after it
    # asked inside its answers, by their target (a list entry, a name;
    # owner decision 2026-11-12 evening).
    scope: object = None
    nested: Optional[dict] = None


# The box asking now, in this thread and the jobs it runs side by side
# (`runner.run_each` hands its context on).
ASKING: contextvars.ContextVar = contextvars.ContextVar("asking",
                                                        default=None)


@contextlib.contextmanager
def asking(what: Asking):
    token = ASKING.set(what)
    try:
        yield what
    finally:
        ASKING.reset(token)


def asking_box() -> Optional[str]:
    """The id of the box asking now, None outside a box."""
    what = ASKING.get()
    return what.box if what is not None else None


def searched_for() -> dict:
    """What a search is for, as its trace names it (owner decision
    2026-11-14): the box asking now, and where it asks about a value's
    dimension, the field, the dimension, the value and the passage of the
    value (as its requests name them)."""
    what = ASKING.get()
    out: dict = {}
    if what is None:
        return out
    if what.box:
        out["box"] = what.box
    scope = what.scope
    coord = scope.get("coord") if scope is not None \
        and hasattr(scope, "get") else None
    if coord is not None:
        try:
            claim = coord.row.claim
            out.update(parameter=coord.read.batch.parameter.uri,
                       coordinate=coord.slot.name, value=coord.row.label,
                       owner=((claim.get("at") or {}).get("owner")
                              or [None, None])[1])
        except AttributeError:
            pass
    return out


# {kind of request: the prompt a step of "Ask the model" asks it with},
# where that step's prompt is not the prompt of its kind (owner decision
# 2026-11-12 evening: every question is "Ask the model", whose prompt may be
# changed): the request then goes as the general step's does (`Asks.own`).
PROMPT: contextvars.ContextVar = contextvars.ContextVar("prompt",
                                                        default=None)


@contextlib.contextmanager
def prompting(kind: str, prompt):
    """The requests of *kind* asked with *prompt* while the block runs; with
    None, with the prompt of their kind."""
    held = PROMPT.get() or {}
    if prompt is None and kind not in held:
        yield
        return
    now = {key: value for key, value in held.items() if key != kind}
    if prompt is not None:
        now[kind] = prompt
    token = PROMPT.set(now)
    try:
        yield
    finally:
        PROMPT.reset(token)


def own_prompt(kind: str):
    """The prompt the step asking now asks requests of *kind* with, None
    for the prompt of the kind."""
    return (PROMPT.get() or {}).get(kind)
# The entries of a list of works and of scenarios beside the names.
THIS_PUBLICATION = "work:this_publication"
ANOTHER_WORK = "out:another_work"
SEVERAL = "out:several"
# A year a text names in words or in a span (rule `year_words`): four
# digits standing alone, not part of a longer number.
_YEAR = re.compile(r"(?<![\d.,])(\d{4})(?![\d]|[.,]\d)")


def years_in(text: str) -> list:
    """The years *text* names, as their four digits, in order."""
    least, most = rules.get("year_words")
    return [one for one in _YEAR.findall(text or "")
            if least <= int(one) <= most]


def span():
    """What makes a span of years between two of them (rules `span_words`,
    `span_dashes`)."""
    def made():
        words = "|".join(re.escape(w) for w in rules.get("span_words"))
        dashes = re.escape(rules.get("span_dashes"))
        parts = ([rf"\b({words})\b"] if words else []) \
            + ([rf"[{dashes}]"] if dashes else [])
        return re.compile("|".join(parts) or r"(?!)", re.I)
    return rules.derived("addressed.span", made)


def _question():
    """A search sentence that is a question, which a search takes and the
    run counts (owner decision 2026-11-08: "So pingelig wäre ich da
    nicht"): it ends in a question mark or begins with one of the rule
    `question_words`."""
    def made():
        words = "|".join(re.escape(w) for w in rules.get("question_words"))
        parts = [r"\?\s*$"] + ([rf"^\s*({words})\b"] if words else [])
        return re.compile("|".join(parts), re.I)
    return rules.derived("addressed.question", made)


def told(why: str, entry) -> str:
    """Why a find or an answer did not hold, in the profile's words, with
    the address and the words it gave; where the rule `answer_with` has the
    answer name its line by its words, in the sentence that asks for them
    and not for an address (`<why>_quote`, owner decision 2026-11-12)."""
    entry = entry if isinstance(entry, dict) else {}
    if address_key() == "quote" and why in (NOT_AN_ADDRESS,
                                            WORDS_NOT_IN_LINE):
        return say(f"{why}_quote", quote=entry.get("quote"),
                   words=entry.get("words"))
    return say(why, at=entry.get("at"), words=entry.get("words"))


def refusals(refused: list) -> list:
    """What a follow-up tells of the finds that did not hold: each as it
    was given, and why in the profile's words."""
    out = []
    for entry, why in refused:
        if "told" in entry:
            # An own check of the flow: asked again with its sentence.
            out.append({**{k: v for k, v in entry.items() if k != "told"},
                        "why": entry["told"]})
            continue
        text = say(why, given=entry.get("entry")) if why == "not_an_option" \
            else told(why, entry)
        out.append({**entry, "why": text})
    return out


def joined(held: list, more: list) -> list:
    """*held* and those finds of *more* that are not among them: what the
    rule `same_find_by` names (a line, its cell, its words) once."""
    by = rules.get("same_find_by")

    def key(got) -> tuple:
        return tuple(part for name, part in (
            ("line", id(got.lines[0][0])), ("cell", got.cell),
            ("words", flat(got.words).casefold())) if name in by)
    taken = {key(got) for got in held}
    return held + [got for got in more if key(got) not in taken]


def work_read(claim: dict) -> Optional[dict]:
    """How a value read its work, its `work` fields, None where it read
    none."""
    if claim.get("work_state") != READ:
        return None
    return {key: copy.deepcopy(value) for key, value in claim.items()
            if key == "work" or key.startswith("work_")}


# A number as the words of a find print it, with its sign.
_FIRST_NUMBER = re.compile(r"[-−–]?\d(?:[\d.,]*\d)?")


def number_of(words: str) -> Optional[str]:
    """The number the words of a find print, with its sign (owner decision
    2026-11-01), in `canonical_number`'s spelling: the words themselves
    where they are a number, else the one number they print ("750.940
    kWh", "ca. 8,8 GWh"); None where they print none or more than one
    ("800 / 750", "2019 bis 2021"). A signed number and its magnitude are
    one number ("-1.155"). Where the rule `sign_belongs` is off the sign
    stays outside the number: its magnitude."""
    one = _number_of(words)
    if one and one.startswith("-") and rules.get("sign_belongs") != "on":
        return one[1:]
    return one


def _number_of(words: str) -> Optional[str]:
    whole = canonical_number(words)
    if whole is not None:
        return whole
    found = numbers_in(words or "")
    found = {n for n in found if "-" + n not in found}
    if len(found) == 1:
        return next(iter(found))
    if found and not rules.get("first_number_only"):
        # The first number the words print, in reading order.
        for found_at in _FIRST_NUMBER.finditer(words or ""):
            one = canonical_number(found_at.group(0))
            if one is not None:
                return one
    return None


def is_question(sentence: str) -> bool:
    """Is a search sentence a question rather than a sentence of the
    plan?"""
    return bool(_question().search(sentence or ""))


# -- grammars ----------------------------------------------------------------

def _format(name: str, schema: dict) -> dict:
    return {"type": "json_schema",
            "json_schema": {"name": name, "schema": in_reply_order(schema)}}


def in_reply_order(node):
    """A reply form, or an example of a reply, with its keys in the order
    the rule `reply_order` says (owner decision 2026-11-17, from the
    literature on forced formats: the order of an answer's keys can change
    what the model writes, so it is a setting that can be measured).
    "address_first" keeps every form as it is written, the line before its
    words; "words_first" puts "words" first in every object that has it,
    so the model writes the words of the value before it names their
    line. Nothing else changes: the same keys, the same checks."""
    if rules.get("reply_order") != "words_first":
        return node
    return _words_first(node)


def _words_first(node):
    if isinstance(node, list):
        return [_words_first(one) for one in node]
    if not isinstance(node, dict):
        return node
    out = {key: _words_first(value) for key, value in node.items()}
    properties = out.get("properties")
    if isinstance(properties, dict) and "words" in properties:
        out["properties"] = {"words": properties["words"],
                             **{key: value for key, value
                                in properties.items() if key != "words"}}
    elif "words" in out and "properties" not in out:
        out = {"words": out["words"],
               **{key: value for key, value in out.items()
                  if key != "words"}}
    return out


def reply_format(schema: dict) -> dict:
    """The form of the answer of a general step's request (`general`):
    its own JSON schema as the grammar."""
    return _format("reply", schema)


def address_key() -> str:
    """How an answer names its line: "at", the number of the line, or
    "quote", the words of the line (rule `answer_with`)."""
    return "quote" if rules.get("answer_with") == "quote" else "at"


def _found() -> dict:
    key = address_key()
    return {"type": "object",
            "properties": {key: {"type": "string"},
                           "words": {"type": "string"}},
            "required": [key, "words"], "additionalProperties": False}

# What a search may fetch itself (owner decision 2026-11-07, kept by the
# plan of 2026-11-09): the piece before or after a shown one, a table or
# figure by its placeholder, the pieces a pattern stands in, the pieces
# best for a sentence of its own. The kinds stand in `reading.GETS`, the one
# list; the rule `fetches` allows some of them. Since 2026-11-12 (owner
# decision: where the document prints a missing detail at another place or
# points to it, the model may fetch that place itself) a request at a
# value's own place, of a field the document has once, of a name and of a
# cited work's details may fetch too, each step by its own value of the
# rule; a coordinate request may also ask for the picture of a figure it
# shows (`IMAGE`), and is then asked again with the picture beside it.
IMAGE = "image"
# The key of a request's payload that carries the picture's file to the
# runner, which sends it beside the message and not in it (`runner.own`).
PICTURE = "_picture"
# The part of a picture a request asked for (owner decision 2026-11-17, from
# the literature on reading figures: the model names a region and gets it
# cut out of the stored crop at the size of a whole picture, sharper): four
# numbers from 0 to 1000, left, top, right and bottom. The payload shows it
# under this key, and the runner cuts the picture by it.
REGION = "image_region"
# The section a line stands in, from its start in the order of the plan
# (owner decision 2026-11-17, from the literature on reading long
# documents: after a hit the model reads its whole section), as many
# pieces as the rule `fetch_section_pieces` says.
SECTION = "section"


def fetches(image: bool = False) -> list:
    """What a reply may fetch itself (rule `fetches` of the step that
    asks), in the order of `GETS` and then the section of a line; with
    *image* the picture of a shown figure too, where the rule allows it."""
    allowed = rules.get("fetches")
    return [get for get in GETS + (SECTION,) if get in allowed] \
        + ([IMAGE] if image and IMAGE in allowed else [])


def more_schema(image: bool = False) -> dict:
    properties = {"get": {"enum": fetches(image)},
                  "at": {"type": "string"},
                  "id": {"type": "string"},
                  "pattern": {"type": "string"},
                  "text": {"type": "string"}}
    if IMAGE in properties["get"]["enum"] and rules.get("image_regions"):
        properties["region"] = {"type": "array", "minItems": 4,
                                "maxItems": 4,
                                "items": {"type": "integer", "minimum": 0,
                                          "maximum": 1000}}
    return {"type": "array", "items": {
        "type": "object", "properties": properties,
        "required": ["get"], "additionalProperties": False}}


def region_of(ask) -> Optional[list]:
    """The region of a picture an ask names ([left, top, right, bottom] from
    0 to 1000), None where it names none or one that is no part of the
    picture: four numbers, each from 0 to 1000, the right one past the left
    one and the bottom one past the top one."""
    raw = ask.get("region") if isinstance(ask, dict) else None
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    try:
        left, top, right, bottom = (int(x) for x in raw)
    except (TypeError, ValueError):
        return None
    if not (0 <= left < right <= 1000 and 0 <= top < bottom <= 1000):
        return None
    return [left, top, right, bottom]


def with_more(properties: dict, more: bool, image: bool = False) -> dict:
    """*properties* of a reply with "more" beside them where *more* and the
    step allows a way of fetching (rule `fetches`)."""
    if more and fetches(image):
        return {**properties, "more": more_schema(image)}
    return properties


def asked_more(reply) -> list:
    """What a reply asks to fetch ("more"), [] where it asks nothing."""
    more = reply.get("more") if isinstance(reply, dict) else None
    return [ask for ask in more if isinstance(ask, dict)] \
        if isinstance(more, list) else []


# The coordinate requests whose follow-up may fetch as they may.
FETCHING = ("search", "coord")


# A find of a field with a list: the number of its entry beside its address
# and words (owner decision 2026-11-09).
def _entry_found() -> dict:
    key = address_key()
    return {"type": "object",
            "properties": {"entry": {"type": "integer"},
                           key: {"type": "string"},
                           "words": {"type": "string"}},
            "required": ["entry", key, "words"],
            "additionalProperties": False}


def found_format(closed: bool = False, more: bool = False) -> dict:
    """The finds of a request: each an address and the words of the value,
    and where the field has a list the number of its entry (*closed*); an
    empty list where nothing shown holds one. With *more* the pieces it
    asks to see besides (`fetches`)."""
    return _format("found_reply", {
        "type": "object",
        "properties": with_more({"found": {"type": "array", "items":
                                           _entry_found() if closed
                                           else _found()}}, more),
        "required": ["found"], "additionalProperties": False})


def work_format() -> dict:
    """The answer of a piece's work request: the lines of other works, each
    an address and the name as a line prints it, and the line that shows
    the rest are this publication's own (`own`), 0 where none does."""
    key = address_key()
    return _format("work_reply", {
        "type": "object",
        "properties": {"found": {"type": "array", "items": _found()},
                       "own": {"type": "object",
                               "properties": {
                                   key: {"type": ["string", "integer"]},
                                   "words": {"type": "string"}},
                               "required": [key],
                               "additionalProperties": False}},
        "required": ["found", "own"], "additionalProperties": False})


def work_choice_format() -> dict:
    """The work of one value, asked as an entry of the document's list of
    works: its number, 0 for none, and the line that shows it. No words:
    the line is what shows the work (owner decision 2026-12-14; asked for
    words, 278 of 427 answers of six publications gave the value's own)."""
    return _format("work_choice_reply", {
        "type": "object",
        "properties": {"entry": {"type": "integer"},
                       address_key(): {"type": ["string", "integer"]}},
        "required": ["entry"], "additionalProperties": False})


def phrase_format() -> dict:
    """A sentence as the plan would print what a search looks for."""
    return _format("phrase_reply", {
        "type": "object", "properties": {"phrase": {"type": "string"}},
        "required": ["phrase"], "additionalProperties": False})


def coord_format(several: bool, more: bool = False,
                 image: bool = False) -> dict:
    """A coordinate's answer: an address and its words, or 0 (owner
    decision 2026-11-09: the sentence a search goes with is a request of
    its own, `phrase`); one that may name several entries lists its
    finds. With *more* the pieces it asks to see besides (`fetches`), with
    *image* the picture of a figure it shows among them."""
    if several:
        properties = {"found": {"type": "array", "items": _found()}}
        required = ["found"]
    else:
        properties = {address_key(): {"type": ["string", "integer"]},
                      "words": {"type": "string"}}
        required = [address_key()]
    return _format("coordinate_reply", {
        "type": "object", "properties": with_more(properties, more, image),
        "required": required, "additionalProperties": False})


def entry_format(several: bool = False, more: bool = False) -> dict:
    """The number of a list's entry; a list of them where several may be
    meant. With *more* the pieces it asks to see besides (`fetches`)."""
    one: dict = {"type": "integer"}
    entry = {"type": "array", "items": one} if several else one
    return _format("entry_reply", {
        "type": "object", "properties": with_more({"entry": entry}, more),
        "required": ["entry"], "additionalProperties": False})


def year_format() -> dict:
    """The last question of a year: the line that names the plan's state,
    its words and the entry of the plan's years it means, 0 for none."""
    return _format("plan_year_reply", {
        "type": "object",
        "properties": {address_key(): {"type": ["string", "integer"]},
                       "words": {"type": "string"},
                       "entry": {"type": "integer"}},
        "required": ["entry"], "additionalProperties": False})


def lines_format() -> dict:
    """A figure transcribed: its caption (title, axes, legend) and its
    numbers, each a line (owner decision 2026-11-09)."""
    lines = {"type": "array", "items": {"type": "string"}}
    return _format("lines_reply", {
        "type": "object",
        "properties": {"caption": lines, "numbers": lines},
        "required": ["caption", "numbers"], "additionalProperties": False})


def about_format() -> dict:
    return _format("check_reply", {
        "type": "object", "properties": {"about": {"enum": ["yes", "no"]}},
        "required": ["about"], "additionalProperties": False})



# -- what a request shows ----------------------------------------------------

def field_shown(parameter, full: Optional[bool] = None) -> dict:
    """A field as a request shows it: its name and what a value of it is,
    in short where the spec writes that (`brief`) or whole as the rule
    `field_text` says (*full* says it for the caller)."""
    if full is None:
        full = rules.get("field_text") == "whole"
    means = parameter.description if full \
        else (getattr(parameter, "brief", None) or parameter.description)
    return {"name": parameter.label, "means": means}


def field_example(parameter) -> Optional[dict]:
    """The example the spec gives of a field, as a request shows it beside
    the field (rule `field_example`, input `shows._field_example`, owner
    request 2026-11-24): the line a document prints ("line") and the values
    it gives ("values"), a value of a list as its words and the name of the
    entry they mean ("entry_name": the answer names an entry by its number
    in the request's list, which the example cannot know). None where the
    spec gives none."""
    example = getattr(parameter, "example", None)
    if not isinstance(example, dict) or not example.get("source"):
        return None
    values = []
    for one in example.get("tuples") or ():
        if not isinstance(one, dict) or one.get("value") in (None, ""):
            continue
        if getattr(parameter, "is_entry", False) and one.get("value_raw"):
            values.append({"words": one["value_raw"],
                           "entry_name": one["value"]})
        else:
            values.append(one["value"])
    return {"line": example["source"], "values": values} if values else None


def block_payload(passage: Optional[Passage], shown: Shown,
                  letter: str = "") -> dict:
    """A block of lines as a request shows it: its passage's kind, page and
    title, and the lines with their addresses."""
    out: dict = {}
    if passage is not None:
        out["kind"] = passage.kind
        if passage.page is not None and rules.get("show_passage_page"):
            out["page"] = passage.page
        if passage.kind != "section" and passage.title \
                and rules.get("show_passage_title"):
            out["title"] = passage.title
    out["lines"] = shown.rendered(letter)
    return out


def first_address(shown: Shown, cells: bool, letter: str = "") -> str:
    """An address for a request's example: the first of its own lines that
    is no title or head, with *cells* a cell of it where it has cells."""
    block = shown.blocks.get(letter) \
        or next(iter(shown.blocks.values()), None)
    if block is None or not block.entries:
        return "1"
    entries = [e for e in block.entries
               if e[1].role in ("body", "text", "figure", "number",
                                "foot")] \
        or block.entries
    number, line, _ = entries[0]
    wanted = rules.get("example_cell")
    cell = f".{min(wanted, len(line.cells))}" \
        if cells and line.cells and len(line.cells) > 1 else ""
    return f"{block.letter}{number}{cell}"


def shown_example(example):
    """The reply a request shows as its example, as the rules say
    (`show_example`: none at all, `show_empty_example`: of the two a request
    that finds values shows, only the one with a find); None stays None,
    and no example at all is the empty tuple."""
    if example is None:
        return None
    if not rules.get("show_example"):
        return ()
    if isinstance(example, (tuple, list)) and len(example) > 1 \
            and not rules.get("show_empty_example"):
        return (example[0],)
    return example


def point(shown: Shown, cells: bool = False, letter: str = "",
          at: Optional[str] = None) -> dict:
    """What an example answer names its line with: the address of the
    request's first line of its own (or *at*), or, where the rule
    `answer_with` has the answer quote, the words of that line."""
    at = first_address(shown, cells, letter) if at is None else at
    if address_key() == "at":
        return {"at": at}
    address = address_of(at)
    found = shown.find(address) if address is not None else None
    return {"quote": found[0].text if found is not None else ""}


def find_example(shown: Shown, closed: bool = False,
                 letter: str = "") -> tuple:
    """The two replies a request that finds values shows (owner decision
    2026-11-09: "immer ein Positiv und ein Negativbeispiel"): one find at
    the request's own first line, and where the field has a list with the
    number of its entry; and the empty one, where no shown line prints a
    value."""
    one = {**point(shown, True, letter), "words": fields.said()}
    if closed:
        one = {"entry": 1, **one}
    return {"found": [one]}, {"found": []}


@dataclass
class Found:
    """What an answer's address names: the lines, their passage, the cell
    and the words, or the reason it names nothing."""
    lines: list = field(default_factory=list)        # [(Line, Source)]
    passage: Optional[Passage] = None
    cell: Optional[int] = None
    words: str = ""
    letter: str = ""
    why: Optional[str] = None
    # The lines its quote is: the named ones, and where they are too short
    # to name a place, the shown lines around them (`Shown.around`).
    quoted: list = field(default_factory=list)
    # The number of the entry of the request's list a find names, where the
    # field has a list (owner decision 2026-11-09), 0 for none.
    entry: Optional[int] = None
    # The entry it named is none of the list's and the rule `outside_list`
    # keeps its wording (entry 0).
    outside: bool = False
    # Its quote stands in no shown line and was found in another passage of
    # the document, which is its place (rule `check_quote_shown` off).
    elsewhere: bool = False
    # How its lines print the words, where the words left something out of
    # them (rule `answer_leaves_out`): the stretch from the first of them to
    # the last. Empty where the words stand in the lines as they are.
    printed: str = ""

    @property
    def quote(self) -> str:
        return " ".join(line.text for line, _ in self.quoted or self.lines)

    @property
    def source(self) -> Optional[Source]:
        return self.lines[0][1] if self.lines else None


def second_ways(ways: list) -> dict:
    """The note a request carries that went through the second way of the
    rules *ways* (owner decision 2026-11-11): their names, so that
    a run shows what it used. Nothing where it went through none."""
    return {"second_way": ",".join(ways)} if ways else {}


def fixed_entries(new: bool = True) -> list:
    """[(which, label, what it means)] of the fixed entries a names request
    shows after the names (`NEW`, `NONE`), in the profile's words. Where
    the words may become a new entry (*new*): the entry of a name not on
    the list yet, and with it, where the rule `name_may_be_none` is on, the
    entry of words that name nothing of the list's kind. Where they may
    not: the entry of words that name none of the list's entries, always,
    since such words have no other entry to take."""
    out = []
    if new:
        out.append((NEW, say("name_new"), say("name_new_means")))
    if new and rules.get("name_may_be_none"):
        out.append((NONE, say("name_none"), say("name_none_means")))
    if not new:
        out.append((NONE, say("name_none_closed"),
                    say("name_none_means_closed")))
    return out


def fixed_numbers(listed) -> dict:
    """{`NEW`, `NONE`: number} of the fixed entries in the list a names
    request showed (*listed*, its lines), by their labels: what a stand-in
    for the model answers a names request by."""
    labels = {say("name_new"): NEW, say("name_none"): NONE,
              say("name_none_closed"): NONE}
    out: dict = {}
    for line in listed or ():
        number, _, rest = str(line).partition(" ")
        for label, which in labels.items():
            if number.isdigit() and (rest == label
                                     or rest.startswith(f"{label} (")):
                out[which] = int(number)
    return out


# A find's entry that is no number of its request's list (`not_an_option`,
# owner decision 2026-09-11).
NOT_AN_OPTION = "not_an_option"


def listing(options, two_step: bool = True) -> tuple:
    """(lines, choices, grouped) of a list as a request shows it (owner
    decision 2026-11-17: nothing is cut): every entry with its number in
    the list and what it means, never only its name. *choices* are what a
    number picks, the entries' labels. *grouped* is always False: a list is
    no longer asked group first, a list that does not fit a request is asked
    in parts (`Reader.entry_picks`); the flag and *two_step* stay for the
    callers that unpack them."""
    lines = []
    for i, option in enumerate(options, start=1):
        text = f"{i} {option.label}"
        if option.definition:
            text += f" (means: {option.definition})"
        lines.append(text)
    return lines, [option.label for option in options], False


def picked_entry(entry, size: int) -> Optional[int]:
    """The number a find names of a list of *size*, 0 for none; None where
    it names no number of the list."""
    if isinstance(entry, bool):
        return None
    try:
        number = int(str(entry).strip())
    except (TypeError, ValueError):
        return None
    return number if 0 <= number <= size else None


def share_of(chunk: Chunk) -> str:
    """The kind of passage a piece counts under in a search's shares: a
    table, a figure, else text ("section")."""
    kind = chunk.passage.kind
    return kind if kind in ("table", "figure") else "section"


def shares_problem(shares: dict) -> Optional[str]:
    """Why *shares* (the shares of tables, figures and text of a search)
    cannot be scaled, None where they can: for the check of the values of
    the flow. Three shares of 0 are honoured by `budgeted` (no kind first),
    never counted as 1."""
    if shares and not any(max(0, int(n)) for n in shares.values()):
        return ("the three shares of a search are 0, so that no kind of "
                "chunk is taken first; give one of them a share or accept "
                "the order of the ranking")
    return None


def budgeted(ranked: list, budget: int, shares: dict) -> list:
    """The pieces a search shows of *ranked*, best first (owner decisions
    2026-11-09: 50 pieces, 20 of tables, 15 of figures, 15 of text, filled
    up): the best of each kind of passage up to its share, the shares
    scaled to *budget*, then the best of the rest up to *budget*; in the
    order of *ranked*."""
    budget = max(0, int(budget))
    # Three shares of 0 take no kind first: the pieces are the best of all,
    # in order (they never count as 1 each).
    total = sum(max(0, int(n)) for n in shares.values())
    room = {kind: (max(0, int(n)) * budget // total if total else 0)
            for kind, n in shares.items()}
    picked: set = set()
    for chunk in ranked:
        kind = share_of(chunk)
        if room.get(kind, 0) > 0:
            room[kind] -= 1
            picked.add(chunk.key)
    for chunk in ranked:
        if len(picked) >= budget:
            break
        picked.add(chunk.key)
    return [chunk for chunk in ranked if chunk.key in picked]


def trace_pick(document_id: int, ranked: list, picked: list) -> None:
    """The pieces a search takes (`budgeted`) in its trace (`pick`, owner
    decision 2026-11-14): each with its place in the search's order and the
    place of its passage among the passages of its kind in the vector
    search, where the vector search ran in this search."""
    if not trace.enabled():
        return
    state = trace.search_state(document_id)
    vector = state["vector"] if state is not None else {}
    at = {chunk.key: place for place, chunk in enumerate(ranked, 1)}
    out = []
    for chunk in picked:
        place = vector.get(tuple(chunk.owner))
        out.append([*chunk.key, at.get(chunk.key),
                    place[0] if place else None])
    trace.in_search("pick", document_id, ranked=len(ranked), pieces=out)


def _fold(text: str) -> str:
    """*text* as the check that words stand in a line compares it: its
    spaces flattened, and its case folded unless the rule `match_case`
    says it counts."""
    text = flat(text)
    return text if rules.get("match_case") else text.casefold()


def quoted_address(shown: Shown, quote: str) -> Optional[str]:
    """The address of the shown lines that hold *quote*, characters that
    count as the same compared as the same (rule `same_characters`): the
    lines of the request's own passage first, one line or a stretch of
    consecutive ones; None where no shown line holds it."""
    wanted = _fold(quote)
    if not wanted:
        return None
    for letter in sorted(shown.blocks, key=lambda one: one != ""):
        entries = shown.blocks[letter].entries
        folded = [_fold(line.text) for _, line, _ in entries]
        text = " ".join(folded)
        at = text.find(wanted)
        if at < 0:
            continue
        end, start, first, last = at + len(wanted), 0, None, None
        for i, part in enumerate(folded):
            if first is None and start + len(part) > at:
                first = i
            if start < end:
                last = i
            start += len(part) + 1
        if first is None or last is None:
            continue
        one, other = entries[first][0], entries[last][0]
        return f"{letter}{one}" if one == other else f"{letter}{one}-{other}"
    return None


def has_address(reply) -> bool:
    """Does the answer name a line: an address, or, where the rule
    `answer_with` has it quote, a quote?"""
    if not isinstance(reply, dict):
        return False
    quote = reply.get("quote")
    return address_of(reply.get("at")) is not None or (
        rules.get("answer_with") == "quote" and isinstance(quote, str)
        and bool(quote.strip()))


def quoted_elsewhere(passages: dict, quote: str) -> tuple:
    """(the passage shown alone, the address of its lines that hold
    *quote*) of the first of *passages*, in the document's order, whose
    lines hold it (`quoted_address`); (None, None) where none does."""
    for passage in passages.values():
        alone = Shown()
        alone.add("", "passage", [(line, passage.source)
                                  for line in passage.lines])
        at = quoted_address(alone, quote)
        if at is not None:
            return alone, at
    return None, None


def found_note(index: int, entry, got: Optional["Found"]) -> dict:
    """One find of an answer as the trace notes what became of it (owner
    decision 2026-11-14): its place in the answer's list, the address it
    gave, the passage and lines that address names (and the cell), and
    whether the code found it elsewhere than in the shown lines."""
    out: dict = {"i": index}
    if isinstance(entry, dict) and entry.get("at") is not None:
        out["at"] = entry.get("at")
    if got is not None and got.lines:
        (first, source), (last, _) = got.lines[0], got.lines[-1]
        out["place"] = [source.owner_kind, source.owner_id, first.number,
                        last.number] + ([got.cell] if got.cell else [])
    if got is not None and got.elsewhere:
        out["elsewhere"] = True
    return out


def resolve(shown: Shown, entry, passages: dict,
            whole: bool = False) -> Found:
    """The lines an answer's address names in what *shown* showed, its
    words checked against them: `NOT_AN_ADDRESS` where it names no shown
    line or cell, `WORDS_NOT_IN_LINE` where its words do not stand in what
    it names. Words left empty are the cell's, or the lines' of a stretch;
    a single line without a cell needs words, unless the answer's form asks
    none (*whole*: the line is the answer's words). An answer that names its line
    by its words (rule `answer_with`) whose words stand in no shown line is
    looked for in every passage of *passages*, the document's, where the
    rule `check_quote_shown` is off (owner decision 2026-11-12); an address
    is never: the rule is about the quote."""
    at = entry.get("at") if isinstance(entry, dict) else None
    words = entry.get("words") if isinstance(entry, dict) else None
    words = words.strip() if isinstance(words, str) else ""
    placed = False
    if isinstance(entry, dict) and rules.get("answer_with") == "quote":
        # The answer names its line by its words: the code finds the line
        # among the shown ones (rule `answer_with`).
        quote = entry.get("quote")
        if isinstance(quote, str) and quote.strip():
            at = quoted_address(shown, quote)
            if at is None and not rules.get("check_quote_shown"):
                # In no shown line: the first passage of the document that
                # holds it is its place, shown as the passage alone.
                alone, at = quoted_elsewhere(passages, quote)
                if alone is not None:
                    shown, placed = alone, True
            if at is None:
                return Found(words=words, why="quote_not_in_source")
    address = address_of(at)
    if address is None:
        return Found(words=words, why=NOT_AN_ADDRESS)
    lines = shown.stretch(address)
    if not lines:
        return Found(words=words, why=NOT_AN_ADDRESS)
    line, source = lines[0]
    passage = passages.get((source.owner_kind, source.owner_id))
    cell = address.cell
    if cell is not None and (not line.cells or not 0 < cell <= len(line.cells)):
        return Found(words=words, why=NOT_AN_ADDRESS)
    text = " ".join(one.text for one, _ in lines)
    found = Found(lines, passage, cell, words, address.letter,
                  quoted=shown.around(address, min_quote_chars()),
                  elsewhere=placed)
    if not words:
        if cell is not None:
            found.words = line.cells[cell - 1]
        elif address.last is not None or whole:
            found.words = text
        else:
            found.why = WORDS_NOT_IN_LINE
            return found
    # Empty words are always refused; words that do not stand in the lines,
    # as they are or with what the rule `answer_leaves_out` lets them leave
    # out, only where the rule `check_answer_in_quote` is on.
    as_it_is = bool(found.words) and _fold(found.words) in _fold(text)
    span = (None if as_it_is or not found.words
            else left_out(found.words, text))
    if not found.words or (rules.get("check_answer_in_quote")
                           and not as_it_is and span is None):
        found.why = WORDS_NOT_IN_LINE
        return found
    if span is not None:
        # How the lines print the words that left something out of them:
        # the stretch from the first of them to the last.
        found.printed = flat(text)[span[0]:span[1]]
    if line.cells and rules.get("move_to_cell"):
        # The cell the words stand in, where the address names another one
        # and only one cell holds them.
        holding = [i for i, one in enumerate(line.cells, start=1)
                   if _fold(found.words) in _fold(one)]
        if (cell is None or cell not in holding) and len(holding) == 1:
            found.cell = holding[0]
    return found


# -- the plan's figures, transcribed once ------------------------------------

def write_whole(path: Path, text: str) -> None:
    """Write *path* under a name of its own and put it in place, so that a
    thread or process reading it never finds it half written."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}."
                         f"{threading.get_ident()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


class Transcripts:
    """figure -> its caption and its numbers, transcribed once per run and
    kept under the harvest (`transcripts/<document>.json`): a figure whose
    image and prompt are those of the kept transcription is not asked again
    (owner decision 2026-11-08, e); one kept in another form is (owner
    decision 2026-11-09: caption and numbers apart).

    *ask(source, document_id)* is the transcription request where the
    step that writes out the figures gives none (`__call__`), the reply as
    a dict or None; *fingerprint* says which prompt and model wrote it (a
    text, or a function that tells it where it is read, in the step that
    transcribes, whose model it names, `fingerprint_of`),
    *image_key(source)* which image (None where the figure has none: then
    nothing is asked and its description stands for it)."""

    def __init__(self, ask: Optional[Callable], store: Optional[Path],
                 fingerprint, image_key: Callable,
                 trace: Optional[Callable] = None):
        self.ask = ask
        self.store = Path(store) if store else None
        self._fingerprint = fingerprint
        self.image_key = image_key
        self.trace = trace
        # Two calls for one document change its file one after the other.
        self._locks = shared.Locks("transcripts of a document")

    @property
    def fingerprint(self) -> str:
        return self.fingerprint_of()

    def fingerprint_of(self, told: Optional[dict] = None) -> str:
        """What names the prompt and model a transcription is written with,
        and *told*, the prompt, inputs and answer form of the step that
        writes it where they are not its preset's (`engine.Engine.
        writes_figures`): a transcription kept from another is written
        again."""
        made = self._fingerprint
        if callable(made):
            return made(told) if told else made()
        if not told:
            return made
        said = json.dumps(told, sort_keys=True, ensure_ascii=False,
                          default=str)
        return hashlib.sha256(f"{made}|{said}".encode("utf-8")
                              ).hexdigest()[:16]

    def _path(self, document_id: int) -> Optional[Path]:
        return self.store / f"{document_id}.json" if self.store else None

    def _load(self, document_id: int) -> dict:
        path = self._path(document_id)
        if path is None or not path.is_file():
            return {}
        try:
            return dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return {}

    def __call__(self, document_id: int, figures: list,
                 each: Optional[Callable] = None,
                 ask: Optional[Callable] = None,
                 told: Optional[dict] = None) -> tuple:
        """The transcriptions of *figures* (`_transcribe`), one call at a
        time for a document: the second finds what the first kept."""
        with self._locks.held(document_id):
            return self._transcribe(document_id, figures, each, ask, told)

    def _transcribe(self, document_id: int, figures: list,
                    each: Optional[Callable] = None,
                    ask: Optional[Callable] = None,
                    told: Optional[dict] = None) -> tuple:
        """({figure id: {"caption": [lines], "numbers": [lines]}}, asked)
        of *figures*: the kept ones read, the others asked (*each(jobs,
        run)* runs them side by side) and kept. *ask(source, document_id)*
        is the request of the step that writes them out (this one's own
        where None), *told* what names its prompt, inputs and answer form
        (`fingerprint_of`)."""
        asking = ask if ask is not None else self.ask
        # (owner decision 2026-11-17, from the literature on transcribing a
        # chart several times, Self-Ensembling 2026): a figure is written
        # out `transcribe_times` times and each number is the median of the
        # transcriptions; the kept transcript is named by the times and the
        # temperature, and with 1 by what it always was named by.
        times = max(1, int(rules.get("transcribe_times")))
        temperature = float(rules.get("transcribe_temperature"))
        mark = self.fingerprint_of(told)
        if times > 1 and mark:
            mark = hashlib.sha256(
                f"{mark}|times={times}|temperature={temperature}".encode(
                    "utf-8")).hexdigest()[:16]
        kept = self._load(document_id)
        # The side-by-side jobs add to it.
        merged = shared.Shared([], "repeated transcriptions")
        out: dict = {}
        wanted = []
        for source in figures:
            key = self.image_key(source)
            if key is None:
                continue
            entry = kept.get(str(source.owner_id)) or {}
            if entry.get("image") == key \
                    and entry.get("prompt") == mark \
                    and isinstance(entry.get("caption"), list) \
                    and isinstance(entry.get("numbers"), list):
                out[source.owner_id] = {"caption": list(entry["caption"]),
                                        "numbers": list(entry["numbers"])}
            elif asking is not None:
                wanted.append((source, key))

        def lines_of(reply, name: str) -> Optional[list]:
            lines = reply.get(name) if isinstance(reply, dict) else None
            if not isinstance(lines, list):
                return None
            return [str(line).strip() for line in lines if str(line).strip()]

        def read(reply) -> Optional[dict]:
            caption, numbers = lines_of(reply, "caption"), \
                lines_of(reply, "numbers")
            if caption is None or numbers is None:
                return None
            return {"caption": caption, "numbers": numbers}

        def one(job):
            source, key = job
            first = read(asking(source, document_id))
            if first is None or times == 1:
                return source, key, first
            # The repeats are requests of their own, at their own
            # temperature and never answered from the run's cache.
            step = rules.STEP.get()
            node = {"id": step.ident if step is not None else "",
                    "box": step.kind if step is not None else "transcribe"}
            again = []
            for n in range(2, times + 1):
                with rules.in_step(rules.stepped(node, {
                        "temperature": temperature,
                        "same_request_once": False})), repeating(n):
                    got = read(asking(source, document_id))
                if got is not None:
                    again.append(got)
            if not again:
                return source, key, first
            lines, tally = merge_transcripts([first, *again])
            with merged.changing() as repeated:
                repeated.append({"repeats": len(again), **tally})
            return source, key, lines
        done = (each(wanted, one) if each is not None
                else [one(job) for job in wanted])
        changed = False
        for source, key, lines in done:
            if not lines or not (lines["caption"] or lines["numbers"]):
                continue
            out[source.owner_id] = lines
            kept[str(source.owner_id)] = {"image": key, **lines,
                                          "prompt": mark}
            changed = True
        path = self._path(document_id)
        if changed and path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            archive.keep(path)
            write_whole(path, json.dumps(kept, ensure_ascii=False,
                                         indent=1))
        merged = merged.copy()
        if merged and self.trace is not None:
            self.trace("transcribed_again", document_id, times=times,
                       figures=len(merged),
                       requests=sum(m["repeats"] for m in merged),
                       lines=sum(m["lines"] for m in merged),
                       numbers_changed=sum(m["changed"] for m in merged))
        return out, len(wanted)


# The request number of a transcription after the first, which the request
# notes (`repeat`).
REPEAT: contextvars.ContextVar = contextvars.ContextVar("repeat", default=0)


@contextlib.contextmanager
def repeating(n: int):
    """The requests asked while the block runs are the *n*-th transcription
    of a figure (`Transcripts`)."""
    token = REPEAT.set(n)
    try:
        yield
    finally:
        REPEAT.reset(token)


def merge_transcripts(transcripts: list) -> tuple:
    """(the kept transcript, {"lines": matched lines, "changed": numbers
    that differ from the first's}) of several transcriptions of one figure
    (owner decision 2026-11-17, from the literature on transcribing a chart
    several times, Self-Ensembling 2026). A number is read as the harvest reads
    a printed one: with its sign in front (rule `sign_belongs`), grouped by
    spaces (rule `thousands_spaces`) or plain. The caption is the first's. A line
    of numbers whose words without the numbers are the same in every
    transcription, once in each and with as many numbers, takes number by
    number the median of the values the transcriptions print, the lower
    middle one for an even count, written as the transcription it comes
    from printed it; any other line stays as the first has it, and a line
    only a later transcription has is not added. A number that cannot be
    read keeps the first's text."""
    from .verify import _NUMBER, _signed, _space_grouped

    def split(line: str) -> tuple:
        # A number as the harvest reads a printed one: with its sign where
        # the rule `sign_belongs` is on, grouped by spaces, or plain.
        parts = ([_signed().pattern] if rules.get("sign_belongs") == "on"
                 else []) + [_space_grouped().pattern, _NUMBER.pattern]
        number = re.compile("|".join(parts))
        found = list(number.finditer(line))
        words = " ".join(number.sub("#", line).casefold().split())
        return words, [m.group(0) for m in found], found

    first = transcripts[0]
    others = [{} for _ in transcripts[1:]]
    for table, one in zip(others, transcripts[1:]):
        seen: dict = {}
        for line in one["numbers"]:
            words, tokens, _ = split(line)
            seen.setdefault(words, []).append(tokens)
        table.update(seen)
    out, matched, changed = [], 0, 0
    own = collections.Counter(split(line)[0] for line in first["numbers"])
    for line in first["numbers"]:
        words, tokens, found = split(line)
        held = [table.get(words) for table in others]
        if not tokens or own[words] != 1 \
                or any(h is None or len(h) != 1 or len(h[0]) != len(tokens)
                       for h in held):
            out.append(line)
            continue
        matched += 1
        pieces, last = [], 0
        for i, token in enumerate(tokens):
            texts = [token] + [h[0][i] for h in held]
            values = [canonical_number(t) for t in texts]
            chosen = token
            if all(v is not None for v in values):
                ranked = sorted(range(len(texts)),
                                key=lambda j: decimal.Decimal(values[j]))
                chosen = texts[ranked[(len(texts) - 1) // 2]]
            if values[0] != canonical_number(chosen):
                changed += 1
            pieces.append(line[last:found[i].start()] + chosen)
            last = found[i].end()
        out.append("".join(pieces) + line[last:])
    return ({"caption": list(first["caption"]), "numbers": out},
            {"lines": matched, "changed": changed})


def image_key(path: Optional[str]) -> Optional[str]:
    """What names an image for its kept transcription: its bytes' hash."""
    if not path:
        return None
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]
    except OSError:
        return None


# -- the document ------------------------------------------------------------

@dataclass
class Entry:
    """One entry of a document's list of names: what it is called in
    requests and in the graph, the work it belongs to, the line it was
    first read at, and how the value it was first read for read its work
    (its `work*` fields), which a later name of the entry whose own work
    stayed open takes (owner decision 2026-11-09)."""
    label: str
    name: str
    work: int = 0
    quote: str = ""
    work_read: Optional[dict] = None


@dataclass
class PieceWork:
    """What a piece's work request answered (owner decisions 2026-11-09):
    the finds of other works, each (the (passage, line) pairs it covers or
    None for the whole piece, the number of its entry of the document's
    list of works, the find), the line that shows the rest of the piece is
    this publication's own (None where none does), and what the request
    showed, which a work read from it is checked against."""
    finds: list = field(default_factory=list)
    own: Optional["Found"] = None
    evidence: list = field(default_factory=list)


class Names:
    """A document's list of scenarios or works, built piece by piece: a
    name is asked against the list so far and is an entry or a new one
    (`names`, owner decisions 2026-11-08: two equal names of two studies
    are two entries; nothing is merged by its spelling)."""

    def __init__(self, kind: str, first: Optional[Entry] = None):
        self.kind = kind
        self.entries: list = [first] if first else []
        self.lock = threading.Lock()
        self.asked: dict = {}

    def add(self, name: str, work: int = 0, quote: str = "",
            work_read: Optional[dict] = None) -> int:
        """The number of a new entry for *name*, or of the entry a request
        beside this one added for the same name of the same work; a label
        another entry has already is told apart by its work."""
        name = name.strip()
        two = rules.get("same_name_two_entries")
        with self.lock:
            for i, entry in enumerate(self.entries, start=1):
                if entry.name == name and (entry.work == work or not two):
                    return i
            label = name
            if two and any(e.label == label for e in self.entries):
                label = f"{name} ({work})"
            self.entries.append(Entry(label, name, work, quote, work_read))
            return len(self.entries)

    def shown(self, works: Optional["Names"] = None,
              lines: bool = False) -> list:
        """[(number, text)] of the list as a request shows it, each under
        its work where the entries have works, ordered by work; with
        *lines* each with the line it was first read in, as the request
        for the entry of a name shows it where the rule `names_list_lines`
        is on (owner decision 2026-11-25), so that a short form and the
        name in full are seen to be one thing."""
        with self.lock:
            entries = list(enumerate(self.entries, start=1))
        if works is not None and rules.get("names_list_order") == "by_work":
            entries.sort(key=lambda pair: (pair[1].work, pair[0]))
        out = []
        for number, entry in entries:
            if works is not None and 0 < entry.work <= len(works.entries):
                text = f"{works.entries[entry.work - 1].label}: {entry.name}"
            else:
                text = entry.label
            line = " ".join(entry.quote.split()) if lines else ""
            out.append((number, f"{text} (line: {line})" if line else text))
        return out


def label_regex(labels: tuple) -> str:
    """A pattern for any of *labels*, the longest first, "Abb." also as
    "Abb", then the number as printed: "7", "7.2", "4-1", "A.3"."""
    words = sorted({re.escape(x.strip().rstrip(".")) for x in labels
                    if x.strip().rstrip(".")}, key=lambda x: -len(x))
    return (r"(?<!\w)(" + "|".join(words) + r")\.?[  ]*"
            r"((?:[A-Za-z]\.)?\d+(?:[.\-]\d+)*)(?![\w])")


def labels_and_numbers(text: str, labels: tuple) -> list:
    """[(label without its period, case-folded; number)] printed in *text*.
    A number is taken whole, so that "4" is not found in "41" or "4.1"."""
    if not text or not labels:
        return []
    return [(m.group(1).casefold(), m.group(2).casefold())
            for m in re.finditer(label_regex(labels), text, re.IGNORECASE)]


def label_and_number(text: str, labels: tuple, start: bool = False):
    """The first label and number of *text* (at its start where *start*)."""
    if not text or not labels:
        return None
    m = re.compile(label_regex(labels), re.IGNORECASE).search(text.lstrip())
    if m is None or (start and m.start() != 0):
        return None
    return m.group(1).casefold(), m.group(2).casefold()


def label_names(title_label: str, said: str) -> bool:
    """Does the label *said* in a text name an item whose title has
    *title_label*? One is the other or its abbreviation (a prefix)."""
    a, b = title_label.casefold().rstrip("."), said.casefold().rstrip(".")
    return a.startswith(b) or b.startswith(a)


class Plan:
    """One document as numbered lines and pieces, and what its requests
    share while it is read: its title page, its settings, its years, the
    entries its wordings were read as, and its lists of names."""

    def __init__(self, document_id: int, sources: list, transcripts: dict,
                 chunk_units: Optional[int] = None, *, numbers=None,
                 cut: Optional[Cut] = None,
                 cutting: Optional[Callable] = None):
        # How many lines a piece holds is the flow's (`flow.Numbers`); the
        # title page and the headings are shown whole (owner decision
        # 2026-11-17). *chunk_units* says another size of the pieces, *cut* how the
        # flow's split box cuts them (`units.Cut`); *cutting()* is the
        # context the pieces are cut in (the split box's own values,
        # `engine.Engine.step`).
        self.numbers = numbers or flow_map.default()
        if cut is None:
            cut = Cut(lines=flow_map.number(self.numbers, "piece_lines")
                      if chunk_units is None else chunk_units)
        elif chunk_units is not None:
            cut = dataclasses.replace(cut, lines=chunk_units)
        self.cut = cut
        self.document_id = document_id
        self.sources = list(sources)
        self.by_owner = {(s.owner_kind, s.owner_id): s for s in sources}
        self.passages: dict = {}
        self.chunks: list = []
        cutting = cutting or contextlib.nullcontext
        with cutting():
            for source in sources:
                passage = passage_of(source,
                                     transcripts.get(source.owner_id)
                                     if source.owner_kind == "figure"
                                     else None)
                if not passage.lines:
                    continue
                self.passages[passage.owner] = passage
        # The pieces as the split box cuts them: each a piece of one
        # passage (`Chunk`); a piece over several passages is a group of
        # them (`groups`), asked together.
        with cutting():
            self.chunks, self.groups = cut_pieces(
                list(self.passages.values()), cut)
        self.group_of = {chunk.key: group for group in self.groups
                         for chunk in group}
        self.by_key = {chunk.key: chunk for chunk in self.chunks}
        self.position = {chunk.key: i for i, chunk in enumerate(self.chunks)}
        # The pieces a field of numbers reads, and those any other field
        # reads (`units.pieces_for`), each with the place of its pieces.
        self.views = {numbers: pieces_for(self.chunks, numbers)
                      for numbers in (True, False)}
        self.places = {numbers: {chunk.key: i for i, chunk in
                                 enumerate(view)}
                       for numbers, view in self.views.items()}
        self.title_page = title_page_of(list(self.passages.values()))
        # The pages put in front of the publication (Covers), as passages
        # and as the lines a request shows of them: none of the plan's
        # pieces, shown only where a step asks what the publication says of
        # itself (`profiles/scenarios/blocks.publication_title`).
        self.cover_passages: dict = {}
        self.cover: list = []             # [(Line, Source)]
        # What the publication is called, where a step has said it before
        # its list of works is used, and the fields a step has given for
        # the document already, which no later step asks again (owner
        # decision 2026-12-14).
        self.publication_title: Optional[str] = None
        self.given: set = set()
        self.settings: list = []          # [(Line, Source)]
        self.bases: list = []             # `pipeline.named_years` entries
        self.lists: dict = {}
        self.names: dict = {}             # kind -> Names
        self.works_of: dict = {}          # piece key -> PieceWork
        # Whether the works of the pieces were asked: by their step, or in
        # a pass that skips it by the first value that asks its work.
        self.works_built = False
        self.lock = threading.Lock()
        # Threads of a document share these: one lock per key, the steps
        # that have asked a first request, and what is built once per key
        # (whole before any thread sees it).
        self._locks = shared.Locks("keys of a plan")
        self._headings = shared.PerKey("headings of a plan")
        self._first = shared.Shared(set(), "steps with a first request")
        # Set while this context builds a request only to measure it.
        self._measure = contextvars.ContextVar("measuring", default=False)
        # Where each dimension was read for the values of a passage (owner
        # decision 2026-11-17): {(dimension, value's passage): {piece key:
        # how many values read it there}}, for the search of the same
        # dimension of the other values of that table or section.
        self.read_at: dict = {}
        # {labels: {number: [(label, piece key)]}} of the text pieces that
        # print a label and number (`mentioning`), built on first use.
        self._mentions = shared.PerKey("mentions of a plan")
        # The values of each field read and checked so far, as (their
        # entries, their number in the field's unit), for the conditions a
        # value is checked against (`engine.Engine.conditions`).
        self.values_read: dict = {}

    def document(self) -> list:
        """What a quote may stand in anywhere in the document, in its order
        (`pipeline.place_of`): each passage as a value read from it is
        checked against it, a figure as its transcription."""
        return [passage.source for passage in self.passages.values()]

    @staticmethod
    def part(numbers: bool) -> bool:
        """Does a field read a figure in the pieces of its numbers? A
        field of numbers does, any other field reads its caption, as the
        rule `figure_part` says (by the kind of field, or always one)."""
        return {"caption": False, "numbers": True}.get(
            rules.get("figure_part"), bool(numbers))

    def pieces(self, numbers: bool) -> list:
        """The pieces a field reads, of numbers or not (`pieces_for`)."""
        return self.views[self.part(numbers)]

    def places_of(self, numbers: bool) -> dict:
        """{piece key: its place} among `pieces`."""
        return self.places[self.part(numbers)]

    def first_request(self) -> bool:
        """Is this the first request the step that runs makes in this
        document? Told once per step (rule `show_title_page`, "first")."""
        step = rules.STEP.get()
        key = step.ident if step is not None else ""
        with self._first.changing() as first:
            if self._measure.get():
                # A request built to measure records nothing.
                return key not in first
            if key in first:
                return False
            first.add(key)
            return True

    def key_lock(self, key):
        return self._locks.of(key)

    @contextlib.contextmanager
    def measuring(self):
        """A request built only to measure it: it does not count as the
        first request of its step (`first_request`)."""
        token = self._measure.set(True)
        try:
            yield
        finally:
            self._measure.reset(token)

    def headings(self, owner: tuple) -> list:
        """[(Line, Source)] of the titles of every section up to a passage
        in reading order, its own last (`lookup.sections_up_to`); none is
        left out (owner decision 2026-11-17)."""
        def build() -> list:
            got: list = []
            for section in lookup.sections_up_to(self.sources, tuple(owner),
                                                 len(self.sources)):
                title = lookup.title_of(section)
                if title:
                    got.append((Line(len(got) + 1, title, (), "heading"),
                                Source(section.owner_kind, section.owner_id,
                                       title, section.provenance)))
            return got

        return self._headings.get(owner, build)

    def chunk_of(self, owner: tuple, number: int,
                 numbers: Optional[bool] = None) -> Optional[Chunk]:
        """The piece of a passage that holds its line *number*, of those a
        field of numbers or another field reads where *numbers* says which;
        a line every piece shows is the first piece's."""
        chunks = self.chunks if numbers is None else self.pieces(numbers)
        pieces = [c for c in chunks if c.owner == tuple(owner)]
        return next((c for c in pieces if number in c.numbers),
                    pieces[0] if pieces else None)

    def note_read(self, name: str, owner: tuple, key: tuple) -> None:
        """Dimension *name* was read in piece *key* for a value of passage
        *owner*."""
        with self.lock:
            places = self.read_at.setdefault((name, tuple(owner)), {})
            places[tuple(key)] = places.get(tuple(key), 0) + 1

    def read_near(self, name: str, owner: tuple) -> list:
        """[piece key] where dimension *name* was read for the values of
        passage *owner*, the piece most values read it in first, in the
        order they were read where two are as often."""
        with self.lock:
            places = list((self.read_at.get((name, tuple(owner))) or {})
                          .items())
        return [key for key, _count in sorted(places,
                                              key=lambda kv: -kv[1])]

    def mentioning(self, owner: tuple) -> list:
        """[piece key] of the text pieces that name the table or figure
        *owner* by the label and number of its title line, in the document's
        order (owner decision 2026-11-17, from the literature on DocFS: the
        scenario or year of a table often stands in the paragraph that
        discusses it).

        The labels are the rule `item_labels`. A text names the item where
        a label and the same number stand in it as a word ("Tabelle 4" is
        not "Tabelle 41" or "Tabelle 4.1"), and the label is the title
        line's label or an abbreviation of it or the other way round: one
        label without its final period is a prefix of the other ("Tab.",
        "Tab" and "Tabelle" name each other, "Abb." and "Abbildung", "Fig."
        and "Figure"). Plans number tables and figures each by themselves,
        so "Abbildung 4" does not name "Tabelle 4"."""
        passage = self.passages.get(tuple(owner or ()))
        if passage is None or passage.kind not in ("table", "figure"):
            return []
        labels = tuple(str(x) for x in rules.get("item_labels") or ()
                       if str(x).strip())
        if not labels:
            return []
        title = next((line.text for line in passage.lines if line.text), "")
        own = label_and_number(title, labels, start=True)
        if own is None:
            return []
        def build() -> dict:
            made: dict = {}
            for chunk in self.chunks:
                if chunk.owner[0] != "section":
                    continue
                text = " ".join(chunk.passage.line(n).text
                                for n in chunk.numbers)
                for label, number in labels_and_numbers(text, labels):
                    made.setdefault(number, []).append((label, chunk.key))
            return made

        index = self._mentions.get(labels, build)
        label, number = own
        keys: list = []
        for said, key in index.get(number, ()):
            if label_names(label, said) and key not in keys:
                keys.append(key)
        return keys

    def piece_of_quote(self, owner, quote, numbers: bool) -> Optional[Chunk]:
        """The piece of passage *owner* whose line a quote is, of the pieces
        a field of numbers or another field reads; None where no line of
        the passage is the quote or holds it."""
        passage = self.passages.get(tuple(owner or ()))
        wanted = flat(quote or "").casefold()
        if passage is None or not wanted:
            return None
        number = next((line.number for line in passage.lines
                       if line.text and (
                           flat(line.text).casefold() in wanted
                           or wanted in flat(line.text).casefold())), None)
        if number is None:
            return None
        return self.chunk_of(passage.owner, number, numbers)

    def beside(self, chunk: Chunk, numbers: bool = False,
               own: bool = False) -> list:
        """The pieces right before and after *chunk* among those a field of
        numbers or another field reads, as many on each side as the rule
        `beside_pieces` says, and with *own* the piece itself between
        them."""
        view = self.pieces(numbers)
        at = self.places_of(numbers).get(chunk.key)
        if at is None:
            return [chunk] if own else []
        near = rules.get("beside_pieces")
        around = [at + d for d in range(-near, 0)] \
            + ([at] if own else []) \
            + [at + d for d in range(1, near + 1)]
        return [view[i] for i in around if 0 <= i < len(view)]


def printed_numbers(line: Line) -> list:
    """[(cell or None, text)] of the numbers a line of a table or figure
    prints, counted for `numbers_untaken`: each cell of a table's row that
    prints a number other than a year, numbered from 1 as an address names
    it, or a line of a figure's numbers whole; [] for any other line."""
    def counts(text: str) -> bool:
        years = {canonical_number(year) for year in years_in(text)}
        return bool(numbers_in(text) - years)
    if line.role == "body" and line.cells:
        return [(at, cell) for at, cell in enumerate(line.cells, 1)
                if counts(cell)]
    if line.role == "number" and counts(line.text):
        return [(None, line.text)]
    return []


def numbers_untaken(plan: Plan, claims: list) -> dict:
    """The numbers of the plan's tables and figures no value took (owner
    decision 2026-11-17, from the literature on reading numbers: find every
    number, then see which no question took): per kind the passages, their
    numbers and those no value's address names, and per passage with any
    untaken [kind, id, untaken, numbers], most first. A number is a cell of
    a table's row or a line of a figure's numbers that prints a number
    other than a year (`printed_numbers`); a value takes the cell its
    address names, else the numbers of its line that print its words.
    Counted only: nothing is asked or left out for it."""
    kinds: dict = {}
    passages: list = []
    for owner, passage, units in _number_units(plan, claims):
        numbers = len(units)
        untaken = sum(1 for _line, _cell, _text, taken in units
                      if not taken)
        if not numbers:
            continue
        tally = kinds.setdefault(passage.kind, {"passages": 0, "numbers": 0,
                                                "untaken": 0})
        tally["passages"] += 1
        tally["numbers"] += numbers
        tally["untaken"] += untaken
        if untaken:
            passages.append([owner[0], owner[1], untaken, numbers])
    passages.sort(key=lambda p: (-p[2], -p[3]))
    return {"kinds": kinds, "passages": passages}


def _number_units(plan: Plan, claims: list):
    """(owner, passage, [(line, cell, text, taken)]) of each table and
    figure of *plan*, the units `printed_numbers` counts in its lines and
    whether a value of *claims* took each: the one way `numbers_untaken` and
    `untaken_items` decide it. A value takes the cell its address names,
    else the numbers of its line that print its words, and a figure's line
    it stands at."""
    cells: dict = collections.defaultdict(set)
    words: dict = collections.defaultdict(list)
    for claim in claims:
        at = claim.get("at") or {}
        owner = tuple(at.get("owner") or ())
        if len(owner) != 2 or at.get("line") is None:
            continue
        key = (owner, int(at["line"]))
        if at.get("cell"):
            cells[key].add(int(at["cell"]))
        else:
            words[key].append(flat(str(claim.get("value_raw") or "")))
    for owner, passage in plan.passages.items():
        if passage.kind not in ("table", "figure"):
            continue
        units = []
        for line in passage.lines:
            key = (owner, line.number)
            for cell, text in printed_numbers(line):
                said = [w for w in words.get(key, ()) if w]
                taken = (cell is not None and cell in cells.get(key, ())) \
                    or (cell is None and key in words) \
                    or any(w in flat(text) for w in said)
                units.append((line, cell, text, bool(taken)))
        yield owner, passage, units


def number_tokens(text: str) -> list:
    """The numbers *text* prints other than years, each as printed, in
    order."""
    from .verify import _NUMBER
    years = {canonical_number(year) for year in years_in(text)}
    return [m.group(0) for m in _NUMBER.finditer(text or "")
            if canonical_number(m.group(0)) not in years]


@dataclass
class Untaken:
    """A number of a table or figure that no value took (owner decision
    2026-11-17, from the literature on reading numbers: every number no
    question took is asked which field it is): its passage, its line, its
    cell (None in a figure's line of numbers), the number as the line
    prints it and the line's text. `row` makes it a place a request shows
    as the place of a value (`shows`)."""
    owner: tuple
    line: int
    cell: Optional[int]
    words: str
    text: str = ""

    @property
    def row(self):
        from types import SimpleNamespace
        return SimpleNamespace(claim={
            "at": {"owner": list(self.owner), "line": self.line,
                   **({"cell": self.cell} if self.cell else {})},
            "value_raw": self.words})


def untaken_items(plan: Plan, claims: list) -> list:
    """The numbers of the plan's tables and figures no value of *claims*
    took, in the plan's order, each as an `Untaken` (owner decision
    2026-11-17): every number other than a year a cell of a table's row
    prints, one item each ("12 / 15" gives two items of one cell address),
    and for a figure's line of numbers each number of the line other than a
    year, one item each. Taken as `numbers_untaken` counts."""
    out = []
    for owner, _passage, units in _number_units(plan, claims):
        for line, cell, text, taken in units:
            if taken:
                continue
            for token in number_tokens(text):
                out.append(Untaken(owner, line.number, cell, token,
                                   line.text))
    return out


def title_page_shown(plan: Plan) -> bool:
    """Does the request that is built now show the title page (rule
    `show_title_page`)? "first" shows it in the first request the step
    makes in the document only."""
    mode = rules.get("show_title_page")
    if mode == "never":
        return False
    return plan.first_request() if mode == "first" else True


def show_value(plan: Plan, claim: dict, headings: Optional[bool] = None,
               plain: bool = False) -> tuple:
    """(Shown, payload) of a value's place as the requests about its
    coordinates show it (they are built from their step's inputs,
    `shows`): its line with its table's title and head, or the sentences
    before and after it; the headings up to it, the title page and the
    plan's settings, as the step that asks says (rules `show_headings`,
    `show_title_page`, `show_settled`); the value as its words and its
    address. *headings* False shows none whatever the rules say, *plain*
    asks only for the lines of the place: the title page and the settings
    stand in what a quote may cite, as the rules `show_*` do not touch
    them."""
    at = claim.get("at") or {}
    owner = tuple(at.get("owner") or ())
    passage = plan.passages.get(owner)
    shown = Shown()
    if passage is None:
        return shown, {}
    first = int(at.get("line") or 1)
    last = int(at.get("last") or first)
    from .shows import around
    shown.add("", "passage", passage_lines(passage,
                                           around(passage, first, last)))
    if plain:
        heads = []
        title_page, settings = plan.title_page, plan.settings
    else:
        heads = plan.headings(owner) if headings is not False \
            and rules.get("show_headings") else []
        title_page = plan.title_page if title_page_shown(plan) else []
        settings = plan.settings if rules.get("show_settled") else []
    shown.add(letter_headings(), "headings", heads, renumber=True)
    shown.add(letter_title_page(), "title_page", title_page, renumber=True)
    shown.add(letter_settings(), "settings", settings, renumber=True)
    value_at = f"{first}" + (f".{at['cell']}" if at.get("cell") else "") \
        + (f"-{last}" if last != first else "")
    words = claim.get("value_raw") or claim.get("value")
    parts = {} if plain else {"passage": block_payload(passage, shown)}
    if heads:
        parts["headings"] = shown.rendered(letter_headings())
    if title_page and not plain:
        parts["title_page"] = shown.rendered(letter_title_page())
    if settings and not plain:
        parts["settings"] = shown.rendered(letter_settings())
    payload = {"value": {"words": words, "at": value_at}, **parts}
    return shown, payload


# -- the requests ------------------------------------------------------------

@dataclass
class Asks:
    """The requests of the harvest, each (payload, document_id, *, shape,
    example, **noted) -> the reply as a dict, CUT or None; a request that
    finds values shows two replies, *example* a pair (`find_example`).
    *follow* is a request asked again with what did not hold: (kind,
    payload, document_id, *, shape, example, **noted). *check*, *names*,
    *work* and *phrase* are None where the profile writes no prompt for them
    (`OPTIONAL`)."""
    find: Callable
    docfield: Callable
    coord: Callable
    list: Callable
    search: Callable
    follow: Callable
    names: Optional[Callable] = None
    check: Optional[Callable] = None
    work: Optional[Callable] = None
    phrase: Optional[Callable] = None
    assign: Optional[Callable] = None
    # A request of a general step (`general`, owner decision 2026-11-12):
    # (prompt, payload, document_id, *, shape, example, follow, **noted),
    # the prompt the id of a prompt file or {"text": its own}.
    own: Optional[Callable] = None
    # The lines of a figure (`Transcripts`), None where the profile writes
    # no prompt for them: the flow says so where its step is on
    # (`flow.prompt_problems`).
    transcribe: Optional[Callable] = None


@dataclass
class Counts:
    """What the requests of a document came to, for the trace and the
    statistics: requests per kind, refusals per reason, and the search
    sentences that were questions."""
    asked: collections.Counter = field(default_factory=collections.Counter)
    failed: collections.Counter = field(default_factory=collections.Counter)
    questions: int = 0
    # The numbers no question took that were asked which field they belong
    # to, and what it came to: "asked", "named" (a field) and "none".
    assigned: collections.Counter = field(default_factory=collections.Counter)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def ask(self, kind: str, n: int = 1) -> None:
        with self.lock:
            self.asked[kind] += n

    def fail(self, why: str, n: int = 1) -> None:
        with self.lock:
            self.failed[why] += n

    def question(self) -> None:
        with self.lock:
            self.questions += 1


class Reader:
    """The reading of a document (`Plan`): what it settles and its years
    (`settled`), its fields asked once (`docfield`), every other field in
    its pieces (`find`) and each value's coordinates (`coordinates`).

    *spec* is the document's spec, *asks* its requests (`Asks`).
    *order(document_id, sentences, chunks)* is every piece best first for
    search sentences (the reranker over all pieces), *search_order* the
    same from the passages the vector search finds best, their pieces
    reranked first (`make_order`). *probes(parameter, document_id)* is a
    field's search sentences, *known(claim, asked)* what a value has read
    in the plan's words (`runner.row_context`), *span_marks* what a value
    stated for a span of years takes on each of its rows. *plan_fields*
    are what the profile asks once of a plan ("settings", "base_year",
    "target_year"; each {"name", "means", "sentence"}), *works* the field
    whose finds name other works and the fields each of them is asked
    ({"name", "means", "fields": {uri: question}}), None where the profile
    keeps no list of works. *frame_slots* date a value by the plan's years.
    *each(jobs, run)* runs jobs side by side. *rerank(document_id,
    sentences, chunks)* orders the pieces a search shows; *budget* is how
    many pieces a search shows, *shares* how many of them each kind of
    passage gets first ("table", "figure", "section"), *per_request* how
    many a request shows (owner decisions 2026-11-09: 50, 20/15/15, 5).
    *context(document_id)* is what the document says of itself (its title,
    its municipality), which a search sentence is written with. *numbers*
    are the numbers of the flow the reading is bounded by (`flow.Numbers`,
    the default profile's where none are given): they say *budget*, *shares*
    and *per_request* where those are not given, how many times the budget
    a field with a list reads and how often an answer that did not hold is
    asked again. *image_of(source)* is the picture of a figure a coordinate
    request may ask for (`IMAGE`), None where the run attaches none.
    *front(document_id)* is what stands before the document's own pages:
    {"cover": the passages of the pages put in front of it (Covers),
    "doi": the DOI the corpus index holds for it}, {} where nothing does.
    *catalogue(doi)* is the record the catalogue holds under a DOI, None
    where it holds none or the run looks nothing up there, so that a dry run
    can keep a look-up instead of making it.
    """

    def __init__(self, spec, asks: Asks, order: Callable, *,
                 search_order: Optional[Callable] = None,
                 rerank: Optional[Callable] = None,
                 probes: Optional[Callable] = None,
                 known: Optional[Callable] = None,
                 span_marks: Optional[dict] = None,
                 plan_fields: Optional[dict] = None,
                 works: Optional[dict] = None,
                 frame_slots: Optional[list] = None,
                 each: Optional[Callable] = None, trace=None,
                 budget: Optional[int] = None,
                 shares: Optional[dict] = None,
                 per_request: Optional[int] = None,
                 context: Optional[Callable] = None, numbers=None,
                 flow: Optional[list] = None,
                 image_of: Optional[Callable] = None,
                 front: Optional[Callable] = None,
                 catalogue: Optional[Callable] = None):
        self.spec = spec
        self.image_of = image_of or (lambda source: None)
        self.front = front or (lambda document_id: {})
        self.catalogue = catalogue or (lambda doi: None)
        self.asks = asks
        self.order = order
        self.search_order = search_order or order
        self.rerank = rerank or (lambda document_id, sentences, chunks:
                                 list(chunks))
        self.probes = probes or (lambda parameter, document_id: [])
        self.known = known or (lambda claim, asked: {})
        # The conversations of the values of a document, by value
        # (`_talk`, the rule `conversation`).
        # Values are asked in threads, so each change is made under its lock.
        self._talks = shared.Shared({}, "conversations of the values")
        # None: the rule `span_marks` as the step that runs reads it.
        self._span_marks = span_marks
        self.plan_fields = dict(plan_fields or {})
        self.works_field = works
        self.frame_slots = list(frame_slots or ())
        self.each = each or (lambda jobs, run: [run(job) for job in jobs])
        self.trace = trace
        self.numbers = numbers or flow_map.default()
        # What the run was given for the search instead of its numbers; the
        # numbers themselves are read at use, where a step may set its own.
        self._budget, self._per_request = budget, per_request
        self._shares = None if shares is None else dict(shares)
        self.context = context or (lambda document_id: {})
        # The drawing of the flow the document is read by (`engine.Engine`),
        # the default profile's where none is given.
        self.flow = flow
        # Built once, whole before any thread of a document uses it.
        self._engine = shared.Once(self._make_engine, "the engine of a reading")

    @property
    def span_marks(self) -> dict:
        """What a value stated for a span of years marks its rows with
        (rule `span_marks`), as the step that runs reads it."""
        return dict(rules.get("span_marks") or {}
                    if self._span_marks is None else self._span_marks)

    @property
    def budget(self) -> int:
        """The chunks a search shows (`search_pieces`), as the step that
        runs reads it; every chunk where the rule `search_to_end` is on."""
        if rules.get("search_to_end"):
            from .runner import REST_TO_END
            return REST_TO_END
        own, value = rules.stepped_value("search_pieces")
        return max(1, int(value if own else self._budget
                          if self._budget is not None
                          else flow_map.number(self.numbers,
                                               "search_pieces")))

    @property
    def shares(self) -> dict:
        """{kind of passage: its share of a search's chunks}, as the step
        that runs reads them."""
        out = {}
        for kind, name in (("table", "search_tables"),
                           ("figure", "search_figures"),
                           ("section", "search_text")):
            own, value = rules.stepped_value(name)
            out[kind] = int(value) if own else (
                self._shares[kind] if self._shares is not None
                else flow_map.number(self.numbers, name))
        return out

    @property
    def per_request(self) -> int:
        """The chunks of a search one request shows (`search_per_request`),
        as the step that runs reads it."""
        own, value = rules.stepped_value("search_per_request")
        return max(1, int(value if own else self._per_request
                          if self._per_request is not None
                          else flow_map.number(self.numbers,
                                               "search_per_request")))

    @property
    def engine(self):
        """The engine that does what the drawing says with this reading."""
        return self._engine.get()

    def _make_engine(self):
        from .engine import Engine
        return Engine(self, self.flow)

    def follow_ups(self) -> int:
        """How often an answer that did not hold is asked again: the box
        asking's own number, else the flow's."""
        what = ASKING.get()
        if what is not None and what.follow_ups is not None:
            return what.follow_ups
        return flow_map.number(self.numbers, "follow_ups")

    def _traced(self, event: str, document_id: int, /,
                **values) -> None:
        if self.trace is not None:
            self.trace(event, document_id, **values)

    def _talk(self, kind: str, noted: dict, document_id: int):
        """The conversation of the value a coordinate request is about
        ([] when it has begun), None where the rule `conversation` has
        none or the request is no coordinate's."""
        if kind not in ("coord", "search") \
                or rules.get("conversation") != "per_value" \
                or not noted.get("value") or not noted.get("coordinate"):
            return None
        key = (document_id, noted.get("parameter"), noted["value"])
        kept = int(rules.get("conversation_kept_values"))
        with self._talks.changing() as talks:
            cleared = len(talks) if kept and len(talks) > kept else 0
            if cleared:
                talks.clear()
            talk = talks.setdefault(key, [])
        if cleared:
            # Every value in progress restarts with an empty conversation:
            # said in the log and counted in the run's statistics.
            log.warning("conversations of %d values cleared: more than %d "
                        "(rule conversation_kept_values) are kept",
                        cleared, kept)
            self._traced("conversations_cleared", document_id,
                         values=cleared)
        return talk

    @staticmethod
    def _ways(kind: str, noted: dict, talk) -> dict:
        """*noted* with the rules whose second way this request goes
        through (`second_ways`)."""
        ways = [w for w in (noted.get("second_way") or "").split(",") if w]
        if kind in ("find", "docfield", "coord", "search", "work") \
                and rules.get("answer_with") == "quote":
            ways.append("answer_with")
        if talk:
            ways.append("conversation")
        return {**noted, **second_ways(sorted(set(ways)))}

    def _ask(self, kind: str, payload: dict, document_id: int, shape: dict,
             example: dict, counts: Counts, /, **noted):
        counts.ask(kind)
        talk = self._talk(kind, noted, document_id)
        noted = self._ways(kind, noted, talk)
        if kind == "transcribe" and REPEAT.get():
            noted = {**noted, "repeat": REPEAT.get()}
        sent = payload
        if talk:
            # The questions about the value so far and what they were
            # answered go before this one, each a message of its own (the
            # runner's `make_asks`).
            with self._talks.changing():
                payload = {**payload, "conversation": list(talk)}
        prompt = own_prompt(kind)
        if prompt is not None:
            reply = self.asks.own(prompt, payload, document_id, shape=shape,
                                  example=shown_example(example),
                                  follow=False, kind=kind, **noted)
        else:
            reply = getattr(self.asks, kind)(
                payload, document_id, shape=shape,
                example=shown_example(example), **noted)
        if talk is not None and isinstance(reply, dict):
            with self._talks.changing():
                talk.append({"asked": noted["coordinate"], "sent": sent,
                             "answer": reply})
        return reply

    def _follow(self, kind: str, payload: dict, document_id: int,
                shape: dict, example: dict, answer, what: list,
                counts: Counts, /, **noted):
        """The request asked again, as a request of its own: what it
        showed, the answer that did not hold and why (owner decision
        2026-11-08: "Rückfragen sind eigene Anfragen"). Its callers ask it
        as often as the flow says (`flow.Numbers.follow_ups`), each time
        with the answer before it."""
        counts.ask("follow")
        talk = self._talk(kind, noted, document_id)
        noted = self._ways(kind, noted, talk)
        payload = {**payload, "answer": answer, "what": what}
        sent = payload
        if talk:
            # The follow-up hangs on the conversation of its value.
            with self._talks.changing():
                payload = {**payload, "conversation": list(talk)}
        prompt = own_prompt(kind)
        if prompt is not None:
            reply = self.asks.own(prompt, payload, document_id, shape=shape,
                                  example=shown_example(example),
                                  follow=True, kind=kind, **noted)
        else:
            reply = self.asks.follow(kind, payload, document_id, shape=shape,
                                     example=shown_example(example),
                                     **noted)
        if talk is not None and isinstance(reply, dict):
            with self._talks.changing():
                talk.append({"asked": noted["coordinate"], "follow_up": what,
                             "sent": sent, "answer": reply})
        return reply

    def lists_of(self, plan: Plan) -> None:
        """The lists of names a document builds while it is read: its
        scenarios (a field or coordinate the spec merges) and its works
        (where the profile keeps them), the publication itself the first
        work."""
        kinds = set()
        for parameter in self.spec.parameters:
            if getattr(parameter, "merged", None):
                kinds.add(parameter.merged)
            for axis in parameter.axes.values():
                if getattr(axis, "merged", None):
                    kinds.add(axis.merged)
        for kind in kinds:
            plan.names.setdefault(kind, Names(kind))
        if self.works_field is not None:
            plan.names.setdefault("work", Names("work", self.this_publication(
                plan.publication_title)
                if rules.get("this_publication_first") else None))

    @staticmethod
    def this_publication(title: Optional[str]) -> Entry:
        """The first entry of a list of works: this publication, described
        with its title where a step has said it (owner decision 2026-12-14),
        else as "this publication" alone; never with a line of its first
        page that may be none of its title."""
        title = (title or "").strip()
        plain = rules.get("publication_description") == "plain"
        return Entry("this publication", "this publication" + (
            f": {title}" if title and not plain else ""), 0, title)

    def titled(self, plan: Plan, title: Optional[str]) -> None:
        """The publication's *title*, said before its list of works is used:
        the first entry of the list describes it with it."""
        plan.publication_title = (title or "").strip() or None
        names = plan.names.get("work")
        if names is None or not names.entries \
                or names.entries[0].label != "this publication":
            return
        with names.lock:
            names.entries[0] = self.this_publication(plan.publication_title)

    # -- the document ------------------------------------------------------------

    def __call__(self, plan: Plan, parameters: list, chunks=None,
                 counts: Optional[Counts] = None,
                 order_of: Optional[dict] = None) -> list:
        """[Read] of *parameters* in *plan*, read as the drawing of the flow
        says (`engine.Engine.read`): one per field and passage it was read
        in. *chunks* are the pieces read: all where None, else a list, or
        {uri: list or None} per field; *order_of* {uri: [piece key]} the
        order each field reads them in."""
        return self.engine.read(plan, parameters, chunks, counts, order_of)

    # -- finding -----------------------------------------------------------------

    @staticmethod
    def halves(piece: list, depth: int) -> Optional[list]:
        """The two halves a request whose answer did not fit its room is
        asked in instead (owner decision 2026-09-12: a request is split,
        never its answer rescued), None where it stays a hole: the rules
        `split_cut_off` (on), `split_by` (first by passages, then by lines,
        or by lines only) and `split_most` (how often one request is
        split, 0 until a single line is left)."""
        if not rules.get("split_cut_off"):
            return None
        most = rules.get("split_most")
        if most and depth >= most:
            return None
        if len(piece) > 1 and rules.get("split_by") == "chunks_then_lines":
            half = len(piece) // 2
            return [piece[:half], piece[half:]]
        if not any(len(one.numbers) > 1 for one in piece):
            return None
        first, second = [], []
        for one in piece:
            half = len(one.numbers) // 2
            if len(one.numbers) > 1:
                first.append(Chunk(one.passage, one.index,
                                   one.numbers[:half], one.carried))
                second.append(Chunk(one.passage, one.index,
                                    one.numbers[half:], one.carried))
            else:
                first.append(one)
        return [first, second] if second else None

    def list_of(self, options, two_step: bool = True) -> tuple:
        """A list as every request of this reading shows it (`listing`):
        every entry with what it means. Every place that shows a list or
        reads a number of one goes through here, so that a number is read
        against the list it was given for."""
        return listing(options, two_step)

    def listed(self, parameter) -> Optional[tuple]:
        """The list a field's finds name their entry in (`list_of`), None
        for a field without one (owner decision 2026-11-09: a field with a
        list is asked with it, the answer the number of its entry)."""
        if not parameter.is_entry:
            return None
        options = fields.value_choice(parameter).options
        return self.list_of(options) if options else None

    @staticmethod
    def _finds(plan: Plan, shown: Shown, reply, listed=None,
               numeric: bool = False, passages: Optional[dict] = None
               ) -> tuple:
        """([Found] that hold, [(entry, why)] that do not) of a reply: a
        number's words name exactly one number, and a find of a field with
        a list names a number of it (`not_an_option`). *passages* are those
        an address may name, the plan's where None."""
        held, refused = [], []
        passages = plan.passages if passages is None else passages
        asked = trace.last_request(plan.document_id)
        notes: list = []
        for index, entry in enumerate(reply.get("found") or ()):
            if not isinstance(entry, dict):
                notes.append({"i": index, "held": False,
                              "why": "not_an_object"})
                continue
            got = resolve(shown, entry, passages)
            if got.why is None and numeric \
                    and rules.get("words_need_number") \
                    and number_of(got.words) is None:
                got.why = WORDS_NOT_IN_LINE
            if got.why is None and got.passage is None:
                got.why = NOT_AN_ADDRESS
            if got.why is None and listed is not None:
                got.entry = picked_entry(entry.get("entry"), len(listed[1]))
                if got.entry is None:
                    if rules.get("outside_list") == "keep":
                        got.entry, got.outside = 0, True
                    else:
                        got.why = NOT_AN_OPTION
            checked = own_check(got) if got.why is None else None
            if checked is not None:
                got.why = checked[0]
            note = found_note(index, entry, got)
            note["held"] = got.why is None
            if got.why is None:
                held.append(got)
                if got.entry is not None:
                    note["entry"] = got.entry
                if got.outside:
                    note["outside"] = True
            else:
                note["why"] = got.why
                given = {key: entry.get(key) for key in
                         ("entry", "at", "quote", "words") if key in entry}
                if checked is not None:
                    given["told"] = checked[1]
                refused.append((given, got.why))
            notes.append(note)
        if notes:
            trace.event("finds", plan.document_id, of=asked, stage="values",
                        entries=notes)
        return held, refused

    def claim(self, plan: Plan, parameter, got: Found,
              counts: Counts) -> Optional[dict]:
        """The claim of a value found: its number or words, the line as its
        quote, its address, the head of its column, and for a figure that a
        model read it off a picture (`drawn`, trust level C). A value of a
        list is the entry its find named, the entry of a group named asked
        among the group's (`list`); one found without its entry is asked
        it."""
        passage = got.passage
        if passage is None:
            return None
        numbers = [line.number for line, _ in got.lines]
        claim: dict = {"source": "Q1"}
        if parameter.is_numeric:
            try:
                value = float(number_of(got.words))
            except (TypeError, ValueError):
                return None
            claim["value"] = int(value) if value.is_integer() else value
            claim["value_raw"] = got.words
        elif parameter.is_entry:
            slot = fields.value_choice(parameter)
            entry = ""
            if slot.options and got.entry is not None:
                _lines, choices, _grouped = self.list_of(slot.options)
                if got.entry:
                    entry = choices[got.entry - 1]
            elif slot.options:
                entry = self.entry(plan, parameter.uri, "value", slot,
                                   got.words, got, counts)
            claim["value"] = entry or ""
            claim["value_raw"] = got.words
            if got.outside:
                # An entry outside the list, its wording kept (rule
                # `outside_list`): the wording is the note, as everywhere
                # an answer is none of a closed list's.
                claim[f"{slot.name}_seen"] = got.words
                self._traced("second_way", plan.document_id,
                             rule="outside_list", parameter=parameter.uri)
        else:
            claim["value"] = got.words
            if got.printed:
                # Beside a value that left something out of its line, the
                # line's own wording of it; a value that stands in its line
                # as it is has none, as ever.
                claim["value_raw"] = got.printed
        claim["quote"] = short_quote(passage, numbers, min_quote_chars())
        claim["at"] = {"owner": list(passage.owner), "line": numbers[0],
                       **({"cell": got.cell} if got.cell else {}),
                       **({"last": numbers[-1]} if len(numbers) > 1 else {})}
        if got.cell and passage.kind == "table":
            head = passage.head_of(got.cell)
            if head:
                claim["head"] = head
        if passage.drawn:
            claim["drawn"] = True
        return claim

    # -- what a document has once ------------------------------------------------

    def shown_order(self, plan: Plan, sentences: list, pieces: list,
                    budget: Optional[int] = None,
                    shares: Optional[dict] = None) -> list:
        """The pieces a search for *sentences* shows, in the order it shows
        them (owner decisions 2026-11-09): of the pieces of the passages
        the vector search finds best, the *budget* best by kind
        (`budgeted`), ordered once by the reranker with the same
        sentences."""
        sentences = [s for s in sentences if isinstance(s, str) and s.strip()]
        budget = budget or self.budget
        shares = self.shares if shares is None else shares
        with trace.searching(plan.document_id, sentences=sentences,
                             budget=budget, shares=dict(shares),
                             **searched_for()):
            ranked = self.search_order(plan.document_id, sentences, pieces)
            picked = budgeted(ranked, budget, shares)
            trace_pick(plan.document_id, ranked, picked)
            if not sentences or not rules.get("rerank") \
                    or len(picked) < rules.get("rerank_least_pieces"):
                return picked
            return self.rerank(plan.document_id, sentences, picked)

    def rerank_left(self, plan: Plan, sentences: list, pieces: list) -> list:
        """*pieces* ordered by the reranker with *sentences* again, for
        the rule `rerank_when` (each round), where the rule `rerank` is on
        and there are enough of them."""
        if not rules.get("rerank") \
                or len(pieces) < rules.get("rerank_least_pieces"):
            return pieces
        with trace.searching(plan.document_id, sentences=list(sentences),
                             reorder=len(pieces), **searched_for()):
            return self.rerank(plan.document_id, sentences, pieces)

    def settled(self, plan: Plan, counts: Counts) -> None:
        """What the plan settles for all its values and its own years, as
        the drawing of the flow asks them (`engine.Engine.prepare`)."""
        engine = self.engine
        from .engine import Doc, Scope
        scope = Scope(None, True, doc=Doc(plan, counts, []), plan=plan)
        for frame in engine.settled_frames:
            if not frame.get("off"):
                engine.run_node(frame, scope)

    # -- lists ---------------------------------------------------------------------

    def entry(self, plan: Plan, uri: str, name: str, slot, words: str,
              got: Optional[Found], counts: Counts, several: bool = False,
              group: Optional[str] = None, node: Optional[dict] = None):
        """The entry of *slot*'s list a wording means, asked once per
        document, field, coordinate, wording and group (`list`, owner
        decision 2026-11-08): its label, a list of labels where several may
        be meant, "" where none fits (0). With *group* (a find named it,
        owner decision 2026-11-09) the entries of that group are asked. It
        is asked as the step after the question says that chooses list
        entries, else the first of the flow (`general.nested`), or as
        *node*."""
        key = ("list", uri, name, flat(words).casefold(), group or "")
        if not rules.get("entry_once_per_wording"):
            # Once for every place the wording stands in (rule
            # `entry_once_per_wording`), not once for the wording.
            source = got.source if got is not None else None
            key += ((source.owner_kind, source.owner_id,
                     got.lines[0][0].number, got.cell) if source is not None
                    else len(plan.lists),)
        with plan.key_lock(key):
            if key not in plan.lists:
                plan.lists[key] = self._entry(plan, uri, name, slot, words,
                                              got, counts, several, group,
                                              node)
            return copy.copy(plan.lists[key])

    @staticmethod
    def earlier_entries(plan: Plan, uri: str, name: str,
                        group: Optional[str]) -> list:
        """[{"words", "entry"}] the document's list of this coordinate has
        already settled for other wordings, for the rule
        `list_shows_earlier`."""
        out = []
        for key, entry in list(plan.lists.items()):
            if key[:3] == ("list", uri, name) and key[4] == (group or "") \
                    and entry:
                out.append({"words": key[3], "entry": entry})
        return out

    def _entry(self, plan: Plan, uri: str, name: str, slot, words: str,
               got: Optional[Found], counts: Counts, several: bool,
               group: Optional[str] = None, node: Optional[dict] = None):
        """The list as it is: each entry by its name and what it means,
        never by how this document named it before (owner decision
        2026-11-09: what an earlier answer wrote beside an entry steered
        every later one)."""
        from types import SimpleNamespace
        options = list(slot.options)
        if not options:
            return [words] if several else words
        values = {"words": words, "find": got,
                  "dimension": SimpleNamespace(slot=slot, name=name)}
        noted = {"parameter": uri, "coordinate": name}
        chosen = options
        if group is not None:
            chosen = [o for o in options
                      if (getattr(o, "group", "") or "") == group]
            if not chosen:
                # The group the find named has no entry: the whole list, or
                # none (rule `group_without_entries`).
                if rules.get("group_without_entries") == "none":
                    return [] if several else ""
                chosen = options
        # What is chosen among now are entries, never the groups again.
        listed, labels, _grouped = self.list_of(chosen, two_step=False)
        ways = [] if rules.get("entry_once_per_wording") \
            else ["entry_once_per_wording"]
        earlier = []
        if rules.get("list_shows_earlier"):
            earlier = self.earlier_entries(plan, uri, name, group)
            if earlier:
                ways.append("list_shows_earlier")
        noted = {**noted, **second_ways(ways)}
        picks = self.entry_picks(plan, values, listed, len(labels), several,
                                 counts, noted, node, earlier)
        picked = [labels[i - 1] for i in picks or []]
        if several:
            return picked
        return picked[0] if picked else ""

    def entry_picks(self, plan: Plan, values: dict, listed: list,
                    size: int, several: bool, counts: Counts, noted: dict,
                    node: Optional[dict], earlier: list,
                    numbers: Optional[list] = None) -> list:
        """The numbers of the entries a list request names (owner decision
        2026-11-17: nothing is cut, a list is split instead). *listed* are
        the lines of the list, each with its number and what it means,
        *numbers* the entries asked about (all where None). A list whose
        request fits the window of the model is one request. One that does
        not is asked in parts, each part a request with a share of the
        entries and what they mean, each under its number in the whole list;
        no part names an entry: none; one names one: that one; several name
        some: one more request over the entries named, with what they
        mean."""
        from .. import window as windowing
        numbers = list(range(1, len(listed) + 1)) if numbers is None \
            else list(numbers)
        room = self.list_window(plan, values, node, earlier)

        def text(number: int, replaced: dict) -> str:
            whole = listed[number - 1]
            said = replaced.get(number, whole)
            if number in replaced:
                # A fragment of a split line that does not begin with the
                # entry's name (every one after the first) says whose it is.
                label = whole.removeprefix(f"{number} ").split(
                    " (means:", 1)[0]
                if not said.removeprefix(f"{number} ").startswith(label):
                    return f"{number} {label} (continued): {said}"
            return said if said.startswith(f"{number} ") \
                else f"{number} {said}"

        def render(shown: list, replaced: dict) -> str:
            return json.dumps([text(n, replaced) for n in shown],
                              ensure_ascii=False, indent=1)

        try:
            parts = windowing.split(
                numbers, render, lambda n: listed[n - 1], room.fits,
                sentences_of, name="a list")
        except windowing.TooLong as exc:
            # Never cut: the question of this wording ends as a request
            # that does not fit ends, and the run goes on.
            log.warning("list of %s entries (parameter %s, coordinate %s) "
                        "for the words %r: %s", len(listed),
                        noted.get("parameter"), noted.get("coordinate"),
                        values.get("words"), exc)
            counts.fail(TOO_LONG)
            return []
        named: list = []
        for part in parts:
            shown = [text(n, part.replaced) for n in part.numbers]
            for number in self._list_round(plan, values, shown, size,
                                           several, counts, noted, node,
                                           earlier):
                if number not in named:
                    named.append(number)
        if len(parts) == 1:
            return named
        named.sort()
        if len(named) < 2 or len(named) >= len(numbers):
            return named
        return self.entry_picks(plan, values, listed, size, several, counts,
                                noted, node, earlier, named)

    def _list_round(self, plan: Plan, values: dict, shown: list, size: int,
                    several: bool, counts: Counts, noted: dict,
                    node: Optional[dict], earlier: list) -> list:
        """The numbers one request over the lines *shown* of a list of
        *size* entries names, asked again where an answer names no number of
        the list."""
        from . import forms
        from .general import nested
        ask = nested(self, "entry", plan,
                     {**values, "options": shown,
                      "earlier": earlier or None}, node)
        req = ask.request()
        shape, example = forms.of(ask.reply, req, several=several)
        reply = ask.ask(req, shape, example, counts, **noted)
        picks = self._picks(reply, size, several)
        if picks is None:
            counts.fail(NOT_AN_OPTION)
        for _ in range(self.follow_ups()):
            if picks is not None:
                break
            given = reply.get("entry") if isinstance(reply, dict) else None
            reply = ask.follow(req, shape, example, reply,
                               [say(NOT_AN_OPTION, given=given)],
                               counts, **noted)
            picks = self._picks(reply, size, several)
        return picks or []

    def list_window(self, plan: Plan, values: dict, node: Optional[dict],
                    earlier: list):
        """The room a list request leaves for the lines of its list
        (`window.Window`): the window the server reported
        (`runner.model_window`) less the instruction of the request, what
        else it shows besides the list, the room for its answer and the
        margin; texts are counted as the run counts every request
        (`runner.prompt_tokens`)."""
        from .. import prompts
        from .. import window as windowing
        from . import runner
        from . import thread as thread_map
        from .general import nested
        ask = nested(self, "entry", plan, {**values, "options": [],
                                           "earlier": earlier or None}, node)
        with plan.measuring():
            payload = ask.request().payload
        shown = {key: value for key, value in payload.items()
                 if key not in ("conversation", PICTURE)}
        system = ""
        try:
            prompt = prompts.load(ask.prompt if isinstance(ask.prompt, str)
                                  else PROMPT_IDS["list"])
            system = thread_map.widest(prompt.text, prompt.id)
        except (FileNotFoundError, LookupError):
            pass
        frame = runner.prompt_tokens(system, [
            {"role": "user", "content": json.dumps(
                shown, ensure_ascii=False, indent=1, default=str)}]) \
            + runner.request_wanted(ask.kind) \
            + rules.get("answer_margin_tokens")
        return windowing.Window(
            runner.model_window(), frame,
            lambda text: runner.prompt_tokens(
                "", [{"role": "user", "content": text}]))

    @staticmethod
    def _picks(reply, size: int, several: bool) -> Optional[list]:
        """The numbers an answer names, 0 dropped; None where one is no
        number of the list (`not_an_option`)."""
        if not isinstance(reply, dict):
            return []
        given = reply.get("entry")
        picks = given if isinstance(given, list) else [given]
        out: list = []
        for pick in picks:
            if isinstance(pick, bool):
                return None
            try:
                pick = int(str(pick).strip())
            except (TypeError, ValueError):
                return None
            if pick < 0 or pick > size:
                return None
            if pick and pick not in out:
                out.append(pick)
        return out if several else out[:1]

    # -- names of the document --------------------------------------------------

    def list_holds(self, kind: str) -> Optional[dict]:
        """What the document's list of *kind* holds, as the request for the
        entry of a name shows it (owner decision 2026-11-14: "Asia", the
        region of a value, became a scenario where the request did not say
        what its list holds): the field whose values are names of that kind
        (`merged`), by its name and what it means, in short where the spec
        writes that; the works by the spec's own words for them. None where
        no field reads names of that kind."""
        if kind == "work":
            works = self.works_field or {}
            return {"name": works.get("name", ""),
                    "means": works.get("means", "")} \
                if works.get("means") else None
        for parameter in getattr(self.spec, "parameters", None) or ():
            if getattr(parameter, "merged", None) == kind:
                return field_shown(parameter, False)
        return None

    def name_of(self, plan: Plan, kind: str, words: str,
                got: Optional[Found], counts: Counts, work: int = 0,
                besides: tuple = (), group: bool = False,
                uri: str = "", work_read: Optional[dict] = None,
                node: Optional[dict] = None, new: bool = True):
        """The entries of the document's list of *kind* a name means
        (`names`): [(label, number)], a new entry where the name is not on
        the list yet, ("out", label) for an entry *besides* the names
        ((label, means)); with *group* the words may name several entries;
        [] where they name no such thing (owner decision 2026-11-09);
        None where no answer came. Each name is asked once per document and
        work. A new entry keeps *work_read*, how the value it is read for
        read its work.

        The request shows the list with two fixed entries after the names,
        each under its number with what it means (`NEW`, `NONE`, owner
        decision 2026-12-14), and the answer is the number of an entry.
        Without *new* the words become no new entry: the list shows no
        entry for one, and its entry for none says that the words name none
        of its entries. That entry is always shown then, and beside the
        entry of a new name where the rule `name_may_be_none` is on."""
        from . import forms
        from .general import nested
        names = plan.names[kind]
        works = plan.names.get("work") if kind != "work" else None
        key = (kind, flat(words).casefold(), work, group, new)
        # What the same words were answered where they could become a new
        # entry holds where they cannot: an entry, or none. Both wait for
        # one another, so that the second sees what the first was answered.
        open_key = key[:-1] + (True,)

        def asked(again: bool = False):
            """(picks, offset, numbers, how many entries the list showed)
            of one request against the list as it is now; [] where the
            profile asks no such request, None where no answer came."""
            meant = rules.get("names_meanings")
            listed = [f"{i} {label} (means: {means})" if meant
                      else f"{i} {label}"
                      for i, (label, means) in enumerate(besides, start=1)]
            offset = len(listed)
            numbers = {}
            for number, text in names.shown(
                    works, bool(rules.get("names_list_lines"))):
                numbers[offset + len(numbers) + 1] = number
                listed.append(f"{offset + len(numbers)} {text}")
            special = {}
            for which, label, means in fixed_entries(new):
                special[which] = len(listed) + 1
                listed.append(f"{len(listed) + 1} {label} (means: {means})"
                              if meant else f"{len(listed) + 1} {label}")
            ask = nested(self, "name", plan, {
                "words": words, "find": got,
                "work": works.entries[work - 1].label
                if works is not None and 0 < work <= len(works.entries)
                else None, "holds": self.list_holds(kind),
                "options": listed}, node)
            if not ask.asks():
                return []
            req = ask.request()
            shape, example = forms.of(ask.reply, req, several=group,
                                      more=ask.fetch)
            noted = {"kind": kind, "names": len(listed),
                     **({"parameter": uri} if uri else {}),
                     **({"repeat": 1} if again else {}),
                     # The second way of the rule `name_may_be_none`: the
                     # list without its entry of words that name none.
                     **(second_ways(["name_may_be_none"])
                        if new and not rules.get("name_may_be_none")
                        else {})}
            reply = ask.ask(req, shape, example, counts, **noted)
            # The place that says what the name means, where the reply asks
            # to see it (owner decision 2026-11-12).
            with ask.prompting():
                reply, req.payload, _shown = self.asked_with_fetched(
                    ask.kind, plan, req.payload, reply, shape, example,
                    counts, noted, self.anchor_of(plan, got))
            if not isinstance(reply, dict):
                return None
            picks = self._name_picks(reply, len(listed), special)
            if picks is None:
                counts.fail("name_not_listed")
            for _ in range(self.follow_ups()):
                if picks is not None:
                    break
                reply = ask.follow(req, shape, example, reply,
                                   [say("name_not_listed",
                                        given=reply.get("entry"))],
                                   counts, **noted)
                if not isinstance(reply, dict):
                    break
                picks = self._name_picks(reply, len(listed), special)
            if picks is None:
                return None
            return picks, offset, numbers, len(numbers)

        with plan.key_lock(("names",) + open_key):
            with names.lock:
                for known in (key, open_key):
                    if known in names.asked:
                        return list(names.asked[known])
            first = asked()
            if not isinstance(first, tuple):
                return first
            picks, offset, numbers, size = first
            # A name the request calls new is asked once more where the
            # list has grown since the request was built: two names asked
            # at the same moment both saw a list without the other, and
            # both became entries where they name one thing. The second
            # request shows the list as it is then, and no name becomes a
            # new entry of this list meanwhile (owner decision 2026-11-25).
            one_by_one = NEW in picks and rules.get("names_new_asked_again")
            with (plan.key_lock(("names", kind, NEW)) if one_by_one
                  else contextlib.nullcontext()):
                if one_by_one and len(names.entries) != size:
                    second = asked(True)
                    if not isinstance(second, tuple):
                        return second
                    picks, offset, numbers, size = second
                out = []
                for pick in picks:
                    if pick == NEW:
                        number = names.add(
                            words, work,
                            got.quote if got is not None else "", work_read)
                        out.append((names.entries[number - 1].label, number))
                    elif pick <= offset:
                        out.append(("out", besides[pick - 1][0]))
                    else:
                        number = numbers[pick]
                        out.append((names.entries[number - 1].label, number))
            if not group:
                out = out[:1]
            with names.lock:
                names.asked[key] = list(out)
            return out

    def asked_with_fetched(self, kind: str, plan: Plan, payload: dict, reply,
                           shape: dict, example: dict, counts: Counts,
                           noted: dict, anchor: list,
                           shown: Optional[Shown] = None) -> tuple:
        """(reply, payload, shown) of a request that is no round of a
        search (a name, a detail of a work) asked again with the pieces its
        reply asked to see under "passages", each under a letter of its own,
        as often as the rule `fetch_rounds` says (owner decision 2026-11-12:
        where the document says a missing detail at another place or points
        to it, the model may fetch that place itself). *anchor* is the piece
        the request stands at, which "next" and "previous" go from; the
        reply, payload and a copy of *shown* as they were where it asked for
        nothing that could be fetched."""
        shown = Shown(dict(shown.blocks)) if shown is not None else Shown()
        seen = {chunk.key for chunk in anchor}
        # Rule `fetch_rounds_keep` "last": each round shows the request's
        # own pieces and those of the round before only (owner decision
        # 2026-11-17, from the literature on VISOR).
        last = rules.get("fetch_rounds_keep") == "last"
        base_blocks = dict(shown.blocks)
        base_passages = dict(payload.get("passages") or {})
        for _ in range(int(rules.get("fetch_rounds"))):
            more = asked_more(reply)
            if not more or not anchor:
                break
            pieces = self.fetch(plan, more, anchor, seen, False, shown)
            if not pieces:
                break
            seen.update(chunk.key for chunk in pieces)
            if last:
                shown.blocks = dict(base_blocks)
            blocks = self.show_fetched(plan, shown, pieces)
            payload = {**payload, "passages": {
                **(base_passages if last
                   else (payload.get("passages") or {})), **blocks}}
            from .shows import blocks_of
            again = self._ask(kind, payload, plan.document_id, shape,
                              example, counts, **{
                                  **noted, "blocks": blocks_of(shown)},
                              fetched=len(pieces))
            if not isinstance(again, dict):
                break
            reply = again
        return reply, payload, shown

    @staticmethod
    def show_fetched(plan: Plan, shown: Shown, pieces: list) -> dict:
        """{letter: block} of *pieces* added to *shown*, each under a
        letter of its own, as a request shows them under "passages"."""
        letters: list = []
        for chunk in pieces:
            letter = shown.letter_for(chunk.owner)
            shown.add(letter, letter, own_lines(chunk))
            if letter not in letters:
                letters.append(letter)
        return {letter: block_payload(plan.passages.get(
            (shown.blocks[letter].entries[0][2].owner_kind,
             shown.blocks[letter].entries[0][2].owner_id)), shown, letter)
            for letter in letters}

    @staticmethod
    def anchor_of(plan: Plan, got: Optional[Found]) -> list:
        """[the piece] the first line of *got* stands in, [] where it stands
        in none (a heading, the title page)."""
        if got is None or not got.lines:
            return []
        line, source = got.lines[0]
        chunk = plan.chunk_of((source.owner_kind, source.owner_id),
                              line.number, False)
        return [chunk] if chunk is not None else []

    @staticmethod
    def _name_picks(reply, size: int,
                    special: Optional[dict] = None) -> Optional[list]:
        """The entries the answer of a names request names: their numbers
        in the list of *size* entries it showed, `NEW` for the entry of a
        name not on the list yet, nothing for the entry of words that name
        nothing of the list's kind (*special*: {`NEW`, `NONE`: number}); so
        [] where the answer names that entry alone, or no entry in a list
        of several. None where it names no entry of the list: no number, or
        one outside it, 0 among them."""
        if not isinstance(reply, dict):
            return []
        special = special or {}
        given = reply.get("entry")
        picks = given if isinstance(given, list) else [given]
        out: list = []
        for pick in picks:
            if isinstance(pick, bool):
                return None
            try:
                pick = int(str(pick).strip())
            except (TypeError, ValueError):
                return None
            if pick < 1 or pick > size:
                return None
            if pick == special.get(NONE):
                continue
            if pick == special.get(NEW):
                pick = NEW
            if pick not in out:
                out.append(pick)
        return out

    # -- coordinates ---------------------------------------------------------------

    def coordinate(self, plan: Plan, read: Read, row: Row, slot,
                   counts: Counts, clone: Callable) -> list:
        """One coordinate of one value as the drawing's frame of
        coordinates asks it (`engine.Engine.coordinate`): [the rows made
        beside it]."""
        return self.engine.coordinate(plan, read, row, slot, counts, clone)

    def pictures(self, shown: Shown, seen: set) -> dict:
        """{letter: picture} of the figures *shown* shows whose picture the
        run attaches and this coordinate has not seen yet ("" the value's
        own place), where the step allows a request to ask for it (rule
        `fetches`, `IMAGE`)."""
        if IMAGE not in fetches(True):
            return {}
        out = {}
        for letter, block in shown.blocks.items():
            if not block.entries:
                continue
            source = block.entries[0][2]
            if source.owner_kind != "figure":
                continue
            picture = self.image_of(source)
            if picture and picture not in seen:
                out[letter] = picture
        return out

    def with_picture(self, kind: str, payload: dict, document_id: int,
                     several: bool, example: dict, counts: Counts, reply,
                     pictures: dict, seen: set, noted: dict):
        """A coordinate request's reply, where it asked for the picture of a
        figure it shows (`IMAGE`, owner decision 2026-11-12: the picture as
        a tool) the reply of the same request asked again with that picture
        beside it, which may ask for no picture: one picture a request, each
        once a coordinate (*seen*). The answer is a shown line as always;
        the picture helps to read what the figure's lines do not say. The
        reply itself where it asked for none it may see."""
        if not isinstance(reply, dict) or not pictures:
            return reply
        for ask in reply.get("more") or ():
            if not isinstance(ask, dict) or ask.get("get") != IMAGE:
                continue
            letter = str(ask.get("id") or "").strip()
            if letter.casefold() == "passage":
                letter = ""
            picture = pictures.get(letter)
            if picture is None:
                continue
            seen.add(picture)
            # A region the ask names comes cut out of the picture (rule
            # `image_regions`, owner decision 2026-11-17).
            region = region_of(ask) if rules.get("image_regions") else None
            again = self._ask(kind, {**payload,
                                     "image": letter or "passage",
                                     **({REGION: region} if region else {}),
                                     PICTURE: picture},
                              document_id, coord_format(several, more=True),
                              example, counts, **noted, picture=letter
                              or "passage")
            return again if isinstance(again, dict) else reply
        return reply

    @staticmethod
    def several(slot) -> bool:
        return bool(getattr(slot, "several", False)
                    or getattr(slot, "merged", None))

    @staticmethod
    def coord_example(shown: Shown, several: bool) -> dict:
        at = point(shown, False)
        if several:
            return {"found": [{**at, "words": fields.said()}]}
        return {**at, "words": fields.said()}

    @staticmethod
    def coord_finds(reply) -> list:
        if not isinstance(reply, dict):
            return []
        if isinstance(reply.get("found"), list):
            return [e for e in reply["found"] if isinstance(e, dict)]
        if has_address(reply):
            return [{**({"at": reply["at"]} if "at" in reply else {}),
                     **({"quote": reply["quote"]} if "quote" in reply
                        else {}), "words": reply.get("words")}]
        return []

    def take(self, plan: Plan, read: Read, row: Row, slot, shown: Shown,
             reply: dict, payload: dict, kind: str, example: dict,
             counts: Counts, clone: Callable, window: tuple,
             noted: dict) -> tuple:
        """(rows made, held, what its replies ask to fetch) of a
        coordinate's answer: its finds each read onto the row, one row per
        entry where several are named, and checked (`merge_field`); what
        does not hold is asked again with its reason (`follow`, as often as
        the flow says), then stays `unbacked`. A follow-up may fetch as its
        request may (owner decision 2026-11-12)."""
        wanted = asked_more(reply)
        finds = self.coord_finds(reply)
        if not finds:
            return [], False, wanted
        made, held, failed = self.settle(plan, read, row, slot, shown, finds,
                                         counts, clone, window)
        if failed and not held:
            for _ in range(self.follow_ups()):
                reply = self._follow(kind, payload, plan.document_id,
                                     coord_format(self.several(slot),
                                                  more=kind in FETCHING),
                                     example, reply, failed, counts, **noted)
                wanted += asked_more(reply)
                finds = self.coord_finds(reply)
                if not finds:
                    break
                more, held, failed = self.settle(plan, read, row, slot,
                                                 shown, finds, counts, clone,
                                                 window)
                made += more
                if held or not failed:
                    break
            if not held and rules.get("after_follow_ups") == "unbacked":
                row.claim[f"{slot.name}_state"] = UNBACKED
        return made, held, wanted

    def settle(self, plan: Plan, read: Read, row: Row, slot, shown: Shown,
               finds: list, counts: Counts, clone: Callable,
               window: tuple) -> tuple:
        """(rows made, held, [what failed]) of a coordinate's finds read
        onto *row*: each entry they name is a row of its own."""
        parameter = read.batch.parameter
        evidence = shown.evidence()
        answers: list = []
        failed: list = []
        # What became of each find, for the trace (owner decision
        # 2026-11-14): the request whose answer it is, read before any
        # request a find asks itself (a name, a list entry, a year).
        asked = trace.last_request(plan.document_id)
        notes: list = []
        of_answer: list = []
        for index, entry in enumerate(finds):
            got = resolve(shown, entry, plan.passages)
            note = found_note(index, entry, got)
            notes.append(note)
            if got.why is not None:
                counts.fail(got.why)
                note.update(held=False, why=got.why)
                failed.append({"at": entry.get("at"),
                               "words": entry.get("words"),
                               "why": told(got.why, entry)})
                continue
            checked = own_check(got)
            if checked is not None:
                counts.fail(checked[0])
                note.update(held=False, why=checked[0])
                failed.append({"at": entry.get("at"),
                               "words": entry.get("words"),
                               "why": checked[1]})
                continue
            more = self.answers(plan, parameter, row, slot, got, counts)
            note["answers"] = [{"value": answer.get("value"),
                                **({"means": list(means)}
                                   if means is not None else {})}
                               for answer, means in more]
            answers += more
            of_answer += [note] * len(more)
        if not answers:
            self._noted_finds(plan, asked, read, slot, row, notes)
            return [], False, failed
        rows = [row] + [clone(row) for _ in answers[1:]]
        made = rows[1:]
        held = False
        for one, (answer, means), note in zip(rows, answers, of_answer):
            one.claim.pop(f"{slot.name}_state", None)
            got = merge_field([one], evidence, slot,
                              {"answers": {one.label: answer}},
                              window=window, bases=plan.bases,
                              document=plan.document())
            state = one.claim.get(f"{slot.name}_state")
            note.setdefault("states", []).append(state)
            note["held"] = note.get("held", False) or state == READ
            if state == READ:
                held = True
                if means is not None:
                    one.claim[f"{slot.name}_means"] = list(means)
                self.note_read(plan, read, one, slot)
                made += span_rows(one, slot, answer.get("until"),
                                  self.span_marks, clone)
            for failure in got["failed"]:
                counts.fail(failure.get("why") or UNBACKED)
                note.setdefault("failed", []).append(
                    failure.get("why") or failure.get("reason") or UNBACKED)
                failed.append({"words": failure.get("raw")
                               or failure.get("given"),
                               "why": failure.get("reason")})
        self._noted_finds(plan, asked, read, slot, row, notes)
        return made, held, failed

    @staticmethod
    def _noted_finds(plan: Plan, asked: Optional[int], read: Read, slot,
                     row: Row, notes: list) -> None:
        """What became of the finds of one answer about a dimension, in the
        trace (`finds`)."""
        if notes:
            trace.event("finds", plan.document_id, of=asked,
                        stage="coordinate",
                        parameter=read.batch.parameter.uri,
                        coordinate=slot.name, value=row.label,
                        entries=notes)

    def answers(self, plan: Plan, parameter, row: Row, slot, got: Found,
                counts: Counts) -> list:
        """[(answer for `merge_field`, names it means or None)] of one find
        of a coordinate: a year from its words, an entry of its list, a name
        of the document's list, or the words themselves."""
        quote, words = got.quote, got.words
        base = {"value_raw": words, "quote": quote}
        if slot.kind == NUMBER:
            years = [int(y) for y in years_in(words)]
            if not years:
                return [(self.plan_year(plan, parameter, slot, got, counts),
                         None)]
            answer = {"value": years[0], **base}
            if len(years) > 1 and rules.get("years_in_words") == "span_ends" \
                    and span().search(words) and years[-1] > years[0]:
                answer["until"] = years[-1]
            return [(answer, None)]
        merged = getattr(slot, "merged", None)
        if merged and merged in plan.names:
            besides = tuple((o.label, o.definition) for o in slot.options)
            group = group_taken(parameter)
            # The words of a value's dimension name an entry the list
            # holds or none: new entries come from the field that reads the
            # names (rule `names_new_from_coordinates`, owner decision
            # 2026-12-14).
            picked = self.name_of(plan, merged, words, got, counts,
                                  work=self.work_of(plan, row),
                                  besides=besides, group=group,
                                  uri=parameter.uri, new=bool(rules.get(
                                      "names_new_from_coordinates")))
            if picked is None:
                return [({"value": words, **base}, None)]
            if not picked:
                # The words name no entry: read as they stand, meaning no
                # entry (owner decision 2026-11-09).
                return [({"value": words, **base}, [])]
            outs = [label for kind, label in picked if kind == "out"]
            names = [label for label, _n in picked if label != "out"]
            several = next((o.label for o in slot.options
                            if o.uri == SEVERAL), None)
            if outs and not names:
                return [({"value": outs[0], **base}, [])]
            if len(names) == 1:
                return [({"value": words, **base}, names)]
            # The words of a group of scenarios: one row per member, each
            # holding the words under the entry of several (owner decision
            # 2026-11-08, i).
            if several is None:
                return [({"value": words, **base}, [name]) for name in names]
            return [({"value": several, **base}, [name]) for name in names]
        if slot.is_closed:
            many = bool(getattr(slot, "several", False))
            picked = self.entry(plan, parameter.uri, slot.name, slot, words,
                                got, counts, several=many)
            labels = [label for label in (picked if isinstance(picked, list)
                                          else [picked]) if label] or [""]
            return [({"value": label, **base}, None) for label in labels]
        return [({"value": words, "quote": quote}, None)]

    @staticmethod
    def work_of(plan: Plan, row: Row) -> int:
        """The number of the work a value was read for in the document's
        list of works, 0 where none."""
        means = row.claim.get("work_means")
        works = plan.names.get("work")
        if not means or works is None:
            return 0
        return next((i for i, e in enumerate(works.entries, start=1)
                     if e.label == means[0]), 0)

    def quantity(self, plan: Plan, parameter, row: Row, slot,
                 counts: Counts, node: Optional[dict] = None) -> None:
        """What a number is, by the words it was read with: its own
        designation, the head of its column and its unit go to the list
        (`list`), and the line that holds the designation, else the value's
        own, is its quote (owner decision 2026-11-08: "quantity geht mit den
        Worten von what, Kopf und Einheit direkt in die Listenfrage")."""
        claim = row.claim
        what = claim.get("what_raw") or claim.get("what") \
            if claim.get("what_state") == READ else None
        parts = {"what": what, "head": claim.get("head"),
                 "unit": claim.get("unit_raw") or claim.get("unit")}
        said = [parts[name] for name in rules.get("quantity_words")
                if name in parts]
        words = rules.get("quantity_joiner").join(str(s) for s in said if s) \
            or str(claim.get("value_raw") or claim.get("value"))
        shown, _payload = show_value(plan, claim, plain=True)
        own = shown.blocks.get("")
        if what:
            quote = claim.get("what_quote") or claim.get("quote")
            wording = what
            source = Source(*(claim.get("what_source") or ["section", 0]),
                            quote)
        else:
            quote = claim.get("quote")
            wording = claim.get("head") or claim.get("value_raw") \
                or str(claim.get("value"))
            source = own.entries[0][2] if own else Source("section", 0, quote)
        got = Found(lines=own.lines if own else [], words=words,
                    passage=plan.passages.get(tuple((claim.get("at") or {})
                                                    .get("owner") or ())))
        label = self.entry(plan, parameter.uri, slot.name, slot, words, got,
                           counts, node=node)
        answer = {"value": label or "", "value_raw": wording, "quote": quote}
        merge_field([row], shown.evidence() + [Source(
            source.owner_kind, source.owner_id, quote or "")], slot,
            {"answers": {row.label: answer}}, window=("own", 1),
            document=plan.document())

    def plan_year(self, plan: Plan, parameter, slot, got: Found,
                  counts: Counts) -> dict:
        """The year a find names by the plan's word for its state
        ("Basisjahr", "Zieljahr"), asked among the plan's base and target
        years (`list`, owner decision 2026-11-07): the answer for
        `merge_field`, which reads it where the words stand in the line and
        the year is one of the plan's (`pipeline.named_year`)."""
        from types import SimpleNamespace
        from . import forms
        from .general import nested
        listed = [b for b in plan.bases if b.get("axis") == slot.name]
        empty = {"value": "", "value_raw": got.words, "quote": got.quote}
        if not listed:
            return empty
        ask = nested(self, "plan_year", plan, {
            "words": got.words, "find": got,
            "dimension": SimpleNamespace(slot=slot, name=slot.name),
            "options": years_listed(listed)})
        req = ask.request()
        shape, example = forms.of(ask.reply, req)
        reply = ask.ask(req, shape, example, counts, parameter=parameter.uri,
                        coordinate=slot.name, step="plan_years")
        picks = self._picks(reply, len(listed), False) or []
        if not picks:
            return empty
        return {"value": listed[picks[0] - 1]["year"],
                "value_raw": got.words, "quote": got.quote}

    # -- search --------------------------------------------------------------------

    def field_sentence(self, plan: Plan, read: Read, slot) -> str:
        """What a search goes with where no sentence was written for it
        (rule `search_fallback`): the field's own search sentence, else its
        question or name; or its question, or its name, or none."""
        return self.fallback(plan, read.batch.parameter, slot)

    def fallback(self, plan: Plan, parameter, slot) -> str:
        how = rules.get("search_fallback")
        if how == "none":
            return ""
        if how == "name":
            return slot.name
        if how == "question":
            return slot.question or slot.name
        return next(iter(self.probes(parameter, plan.document_id) or ()),
                    "") or slot.question or slot.name

    def fetch(self, plan: Plan, more, batch: list, seen: set,
              numbers: bool = False, shown: Optional[Shown] = None) -> list:
        """The pieces a reply asks for itself (`more`), those not shown
        yet, of the pieces its field reads: the piece before or after a
        shown one, a table or figure by its placeholder, the pieces a
        pattern stands in, the pieces best for a sentence of its own, the
        section a line stands in (*shown*: what the request showed, by
        which a letter names its piece)."""
        pieces = plan.pieces(numbers)
        places = plan.places_of(numbers)
        out: list = []
        # What the model asked to see and what each ask gave, for the
        # trace (owner decision 2026-11-14), with the request it asked in.
        asked_in = trace.last_request(plan.document_id)
        noted: list = []
        for ask in more if isinstance(more, list) else ():
            if not isinstance(ask, dict) or not batch:
                continue
            get = ask.get("get")
            if get not in fetches():
                noted.append({"get": get, "refused": "not_fetched"})
                continue
            before = len(out)
            if get in ("next", "previous"):
                anchor = batch[-1] if get == "next" else batch[0]
                at = places.get(anchor.key)
                if at is not None:
                    i = at + (1 if get == "next" else -1)
                    if 0 <= i < len(pieces):
                        out.append(pieces[i])
            elif get == "item":
                found = lookup.item(plan.sources, ask.get("id") or "")
                if found is not None:
                    out += [c for c in pieces
                            if c.owner == (found.owner_kind,
                                           found.owner_id)][:1]
            elif get == "search":
                try:
                    wanted = regex.compile(ask.get("pattern") or "",
                                           regex.I)
                except (regex.error, TypeError, ValueError):
                    noted.append({**ask, "refused": "bad_pattern"})
                    continue
                if wanted.pattern:
                    out += self.matching(wanted, pieces, seen)
            elif get == "similar":
                text = ask.get("text") or ""
                if text.strip():
                    with trace.searching(plan.document_id, sentences=[text],
                                         fetch=True, **searched_for()) as sid:
                        out += [c for c in self.search_order(
                            plan.document_id, [text], pieces)
                            if c.key not in seen][:self.per_request]
                    ask = {**ask, "sid": sid}
            elif get == SECTION:
                out += self.section_pieces(plan, ask, batch, pieces, seen,
                                           shown)
            noted.append({**ask, "pieces": [
                list(c.key) for c in out[before:] if c.key not in seen]})
        given = [c for c in dict.fromkeys(out) if c.key not in seen]
        if noted:
            trace.event("fetch", plan.document_id, of=asked_in,
                        asks=noted, pieces=[list(c.key) for c in given])
        return given

    @staticmethod
    def note_read(plan: Plan, read: Read, row: Row, slot) -> None:
        """Where a dimension was read for a value (its source and quote),
        for the search of the same dimension of the other values of the
        value's table or section (`Plan.read_near`, rule
        `sibling_places`)."""
        owner = (row.claim.get("at") or {}).get("owner")
        source = row.claim.get(f"{slot.name}_source")
        if not owner or not source:
            return
        piece = plan.piece_of_quote(source, row.claim.get(f"{slot.name}_quote"),
                                    read.batch.parameter.is_numeric)
        if piece is not None:
            plan.note_read(slot.name, tuple(owner), piece.key)

    @staticmethod
    def section_pieces(plan: Plan, ask: dict, batch: list, pieces: list,
                       seen: set, shown: Optional[Shown] = None) -> list:
        """The pieces of the section a line stands in, from the section's
        start in the order of the plan, those not shown yet, as many as the
        rule `fetch_section_pieces` says: of the piece under the letter the
        ask's "id" names, else of the table or figure it names by its
        placeholder, else of the value's own place or the first piece
        shown. A table or a figure stands in the section its placeholder
        stands in."""
        name = str(ask.get("id") or "").strip()
        letter = "" if name.casefold() == "passage" else name
        source = None
        block = shown.blocks.get(letter) if shown is not None else None
        if block is not None and block.entries:
            source = block.entries[0][2]
        elif name:
            source = lookup.item(plan.sources, name)
        elif batch:
            source = batch[0].passage.source
        if source is None:
            return []
        owner = (source.owner_kind, source.owner_id)
        if source.owner_kind != "section":
            parent = (source.provenance or {}).get("parent_section")
            if parent is None:
                return []
            owner = ("section", parent)
        return [c for c in pieces if c.owner == owner
                and c.key not in seen][:int(rules.get("fetch_section_pieces"))]

    def matching(self, wanted, pieces: list, seen: set) -> list:
        """The pieces a pattern the model wrote stands in, not shown yet,
        as many as a request shows. The pattern runs for the rule
        `pattern_timeout_s` seconds at most over all the pieces; one that
        does not finish stands in none (it is a pattern of the model's,
        which can backtrack without end)."""
        limit = float(rules.get("pattern_timeout_s"))
        deadline = time.monotonic() + limit
        found: list = []
        try:
            for piece in pieces:
                if piece.key in seen:
                    continue
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError
                if wanted.search(piece.text(), timeout=left):
                    found.append(piece)
        except TimeoutError:
            log.warning("a pattern of the model did not finish within %s s: "
                        "%s", limit, wanted.pattern)
            return []
        return found[:self.per_request]

    # -- names -----------------------------------------------------------------------

    def named_value(self, plan: Plan, parameter, row: Row,
                    counts: Counts, node: Optional[dict] = None) -> None:
        """A value that is the name the document gives a thing (a
        scenario): the entry of the document's list it is, a new one where
        it is not on it yet, under `value_means` (owner decisions
        2026-11-08: the list is built piece by piece)."""
        claim = row.claim
        if not isinstance(claim.get("value"), str) or not claim["value"]:
            return
        at = claim.get("at") or {}
        passage = plan.passages.get(tuple(at.get("owner") or ()))
        number = int(at.get("line") or 1)
        lines = [(passage.line(number), passage.source)] \
            if passage is not None and passage.line(number) else []
        got = Found(lines=lines, passage=passage, words=claim["value"])
        picked = self.name_of(plan, parameter.merged, claim["value"], got,
                              counts, work=self.work_of(plan, row),
                              uri=parameter.uri, work_read=work_read(claim),
                              node=node)
        if picked is None or (picked and picked[0][0] == "out"):
            return
        # A name the request says names no such thing is no entry: the value
        # stays as read and the graph makes no scenario of it (owner
        # decision 2026-11-09: "Nichts falsches im Graphen aber wir wollen
        # auch viele Werte").
        claim["value_means"] = [label for label, _number in picked[:1]]
        if picked and claim.get("work_state") != READ:
            # The entry decides last: a name of an entry whose own work
            # stayed open takes the work the entry was read with (owner
            # decision 2026-11-09).
            entry = plan.names[parameter.merged].entries[picked[0][1] - 1]
            if entry.work_read:
                claim.update({**entry.work_read, "work_window": ["entry", 1]})

    @staticmethod
    def own_line(plan: Plan, shown: Shown, chunk: Chunk, raw) -> tuple:
        """(Found or None, why or None) of the line a piece's work request
        names as showing the rest of the piece is this publication's own:
        it counts where it stands among the piece's lines or headings, or
        on the title page in the piece itself; 0 names none."""
        if not has_address(raw):
            return None, None
        got = resolve(shown, raw, plan.passages)
        if got.why is not None:
            return None, got.why
        source = got.source
        if got.letter in ("", letter_headings()) or (
                got.letter == letter_title_page() and source is not None
                and (source.owner_kind, source.owner_id) == chunk.owner):
            return got, None
        return None, None

    @staticmethod
    def covered(chunk: Chunk, found: Found) -> Optional[set]:
        """The (passage, line) places a find of a piece's work request
        speaks for: the whole piece (None) where it stands in a heading or
        in what every piece of its passage shows (a table's title and head,
        a figure's caption), else its own lines."""
        if rules.get("work_find_covers_piece"):
            if found.letter == letter_headings():
                return None
            if found.letter == "" and found.lines and all(
                    line.number in chunk.passage.fixed
                    for line, _ in found.lines):
                return None
        return {((source.owner_kind, source.owner_id), line.number)
                for line, source in found.lines}

    def read_work(self, plan: Plan, row: Row, slot, shown: Shown,
                  reply: dict) -> list:
        """[what did not hold] of an answer to a value's work, [] where it
        read the work or said none (0, `unstated`)."""
        works = plan.names["work"]
        pick = picked_entry(reply.get("entry"), len(works.entries))
        if pick is None:
            return [say(NOT_AN_OPTION, given=reply.get("entry"))]
        if pick == 0 or not has_address(reply):
            row.claim[f"{slot.name}_state"] = SAID_UNSTATED
            return []
        # The answer names the line that shows the work, and no words: the
        # line is its wording (owner decision 2026-12-14).
        got = resolve(shown, reply, plan.passages, whole=True)
        if got.why is not None:
            return [{"at": reply.get("at"), "words": reply.get("words"),
                     "why": told(got.why, reply)}]
        return self.take_work(row, slot, pick, got, shown.evidence(),
                              ("own", 1), works, plan.document())

    @staticmethod
    def take_work(row: Row, slot, number: int, got: Found, evidence: list,
                  window: tuple, works: "Names",
                  document: Sequence = ()) -> list:
        """The work *number* of the document's list read onto a value with
        the line *got* names as its quote (`merge_field`): [] where it holds,
        [what did not hold] else."""
        first = number == 1 and rules.get("this_publication_first")
        uri = THIS_PUBLICATION if first else ANOTHER_WORK
        option = next((o.label for o in slot.options if o.uri == uri), uri)
        row.claim.pop(f"{slot.name}_state", None)
        result = merge_field([row], evidence, slot, {"answers": {row.label: {
            "value": option, "value_raw": got.words, "quote": got.quote}}},
            window=window, document=document)
        if row.claim.get(f"{slot.name}_state") == READ:
            row.claim[f"{slot.name}_means"] = [works.entries[number - 1].label]
            return []
        row.claim.pop(f"{slot.name}_state", None)
        return [{"words": failure.get("raw") or failure.get("given"),
                 "why": failure.get("reason")}
                for failure in result["failed"]] or [{"why": UNBACKED}]

    def inherit_work(self, plan: Plan, row: Row, slot) -> bool:
        """Does the value take the work of the line it stands in (owner
        decisions 2026-11-09: nothing without a line)? The work its piece's
        work request named for that line, read with that find as its
        quote: a find of the line itself before one of the whole piece,
        the line of this publication's own after both; a line two works
        are named for, or none, is the value's own to ask."""
        got = self.piece_work(plan, row.claim)
        if got is None:
            return bool(rules.get("work_without_line")
                        and self.work_by_piece(plan, row, slot))
        number, found, evidence = got
        works = plan.names["work"]
        if not 0 < number <= len(works.entries):
            return False
        return not self.take_work(row, slot, number, found, evidence,
                                  ("piece", 1), works, plan.document())

    def work_by_piece(self, plan: Plan, row: Row, slot) -> bool:
        """Does the value take the work its piece names, or this
        publication where it names none, with no line that names it (rule
        `work_without_line`)? The value's own line is its quote. A piece
        that names two works leaves the value to ask."""
        claim = row.claim
        at = claim.get("at") or {}
        owner = tuple(at.get("owner") or ())
        line = int(at.get("line") or 0)
        works = plan.names["work"]
        if len(owner) != 2 or line <= 0:
            return False
        chunk = plan.chunk_of(owner, line, False)
        info = plan.works_of.get(chunk.key) if chunk is not None else None
        named = {number for _, number, _ in info.finds} if info else set()
        if len(named) == 1:
            number = next(iter(named))
        elif not named and rules.get("this_publication_first"):
            number = 1
        else:
            return False
        if not 0 < number <= len(works.entries):
            return False
        shown, _payload = show_value(plan, claim)
        words = str(claim.get("value_raw") or claim.get("value") or "")
        place = f"{line}.{at['cell']}" if at.get("cell") else str(line)
        got = resolve(shown, {"at": place, "words": words}, plan.passages)
        if got.why is not None:
            return False
        if self.take_work(row, slot, number, got, shown.evidence(),
                          ("piece", 1), works, plan.document()):
            return False
        self._traced("second_way", plan.document_id,
                     rule="work_without_line", work=number)
        return True

    @staticmethod
    def piece_work(plan: Plan, claim: dict) -> Optional[tuple]:
        """(number of the work, the find, what its request showed) a
        value's piece names for the line it stands in, None where it names
        none or two."""
        at = claim.get("at") or {}
        owner = tuple(at.get("owner") or ())
        line = int(at.get("line") or 0)
        if len(owner) != 2 or line <= 0:
            return None
        chunk = plan.chunk_of(owner, line, False)
        info = plan.works_of.get(chunk.key) if chunk is not None else None
        if info is None:
            return None
        place = (owner, line)
        own_lines_ = [(number, found) for cover, number, found in info.finds
                      if cover is not None and place in cover]
        whole = [(number, found) for cover, number, found in info.finds
                 if cover is None]
        for named in (own_lines_, whole):
            numbers = {number for number, _ in named}
            if len(numbers) == 1:
                return named[0][0], named[0][1], info.evidence
            if numbers:
                return None
        if info.own is not None:
            return 1, info.own, info.evidence
        return None


def own_check(got: Found) -> Optional[tuple]:
    """(reason, sentence) of the own check of the box asking now that
    refuses *got*, None where none does (owner decision 2026-11-10: an own
    check only refuses; its reason is check:<name>)."""
    what = ASKING.get()
    if what is None or what.refused is None:
        return None
    return what.refused(got)


def years_listed(listed: list) -> list:
    """The plan's years as a request lists them, each with the state it is
    the year of and, where the rule `year_list_quote` says so, the line that
    says it."""
    quote = rules.get("year_list_quote")
    return [f"{i} {b['year']} ({b['state']}: {b['quote']})" if quote
            else f"{i} {b['year']} ({b['state']})"
            for i, b in enumerate(listed, start=1)]


def settings_of(plan: Plan) -> dict:
    """{"settings": lines} of what the plan settles for all its values,
    shown beside a list's entries, {} where it settles nothing: they hold
    for every value, also where the entry of a wording depends on them
    (emissions given in CO2 equivalents)."""
    if not plan.settings or not rules.get("show_settled"):
        return {}
    return {"settings": [line.text for line, _ in plan.settings]}


def field_shown_of(field_: dict) -> dict:
    """A field the profile asks of a plan as a request shows it."""
    return {"name": field_.get("name", ""), "means": field_.get("means", "")}


# -- the order of the pieces ---------------------------------------------------

@dataclass
class ChunkDoc:
    """A piece as the reranker reads it; *chunk* the piece itself, so that
    one over the reranker's window is split into parts that each carry its
    title, head and heading (`rerank.pieces_of`), nothing cut."""
    owner_kind: str
    owner_id: tuple
    text: str
    image_path: Optional[str] = None
    chunk: Optional[Chunk] = None


def make_order(reranker: Optional[Callable], rank: Optional[Callable]
               ) -> tuple:
    """(order, search_order, rerank), each (document_id, sentences, chunks)
    -> the pieces best first. *order* has the reranker score every piece
    with every sentence, keeping each piece's best (owner decisions
    2026-11-08: all pieces, best first); *search_order* takes the passages
    the vector search finds best (*rank*, with its reranker over passages,
    100 of each kind) and gives their pieces in that order, the rest of the
    plan after them; *rerank* orders the pieces a search shows with the
    same sentences (owner decisions 2026-11-09: "der Reranker ordnet diese
    höchstens 50 Stücke einmal mit demselben Satz"). Without a reranker the
    pieces keep their passages' order; without either, the plan's. A
    reranker or a search that fails raises: what is handed in asks again
    until it answers (`runner.persistently`, owner decision 2026-11-09:
    nothing is read in another order instead), and one the server refuses
    as often as the flow's `replies` says fails its document, which stays
    unfinished."""
    local = threading.local()

    def rerank(document_id: int, sentences: list, chunks: list) -> list:
        sentences = [s for s in sentences if isinstance(s, str) and s.strip()]
        if reranker is None or not sentences \
                or len(chunks) < rules.get("rerank_least_pieces"):
            return list(chunks)
        with trace.searching(document_id, sentences=sentences,
                             **searched_for()):
            return _rerank(document_id, sentences, chunks)

    def _rerank(document_id: int, sentences: list, chunks: list) -> list:
        if getattr(local, "reranker", None) is None:
            local.reranker = reranker()
        if local.reranker is None:
            return list(chunks)
        docs = [ChunkDoc(c.passage.kind, c.key, c.text(), chunk=c)
                for c in chunks]
        by = {doc.owner_id: c for doc, c in zip(docs, chunks)}
        return [by[doc.owner_id] for doc in local.reranker.order(
            document_id, sentences, docs)]

    def search_order(document_id: int, sentences: list,
                     chunks: list) -> list:
        sentences = [s for s in sentences if isinstance(s, str) and s.strip()]
        if rank is None or not sentences or not chunks:
            return list(chunks)
        with trace.searching(document_id, sentences=sentences,
                             **searched_for()):
            return _search_order(document_id, sentences, chunks)

    def _search_order(document_id: int, sentences: list,
                      chunks: list) -> list:
        by_owner: dict = collections.defaultdict(list)
        for chunk in chunks:
            by_owner[chunk.owner].append(chunk)
        out: list = []
        taken: set = set()
        for source in rank(document_id, sentences, set()):
            for chunk in by_owner.get((source.owner_kind,
                                       source.owner_id), ()):
                if chunk.key not in taken:
                    taken.add(chunk.key)
                    out.append(chunk)
        return out + [c for c in chunks if c.key not in taken]

    def order(document_id: int, sentences: list, chunks: list) -> list:
        sentences = [s for s in sentences if isinstance(s, str) and s.strip()]
        if not sentences or not chunks:
            return list(chunks)
        if reranker is not None:
            return rerank(document_id, sentences, chunks)
        return search_order(document_id, sentences, chunks)
    return order, search_order, rerank

def order_key(parameters: list, chunk_units: int, written: str = "") -> str:
    """The key an order of the pieces is kept under: the fields it ranked,
    each with the words its search sentences are written from, what writes
    them (*written*) and the size of the pieces."""
    raw = json.dumps([[p.uri, p.label, p.description] for p in parameters]
                     + [chunk_units, written], ensure_ascii=False,
                     sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class Orders:
    """(plan, parameters, chunk_units, scope, chunks) -> {field uri:
    [piece key]}: the pieces each field reads (`Plan.pieces`) best first
    for its sentences, kept under the harvest
    (`survey/<document>[.<scope>].json`) with the passages each field was
    read in, which the passes over a stored harvest read
    (`surveyed.surveyed_owners`)."""

    def __init__(self, order: Callable, probes: Callable,
                 store: Optional[Path], trace=None, written: str = ""):
        self.order = order
        self.probes = probes
        self.store = Path(store) if store else None
        self.trace = trace
        self.written = written
        # Two calls for one document and scope write its file one after
        # the other.
        self._locks = shared.Locks("orders of a document")

    def __call__(self, plan: Plan, parameters: list, chunk_units: int,
                 scope: str = "", chunks: Optional[list] = None) -> dict:
        with self._locks.held((plan.document_id, scope)):
            return self._ordered(plan, parameters, chunk_units, scope, chunks)

    def _ordered(self, plan: Plan, parameters: list, chunk_units: int,
                 scope: str = "", chunks: Optional[list] = None) -> dict:
        chunks = list(plan.chunks if chunks is None else chunks)
        read_by = {numbers: set(plan.pieces(numbers))
                   for numbers in (True, False)}
        pieces = {p.uri: [c for c in chunks if c in read_by[p.is_numeric]]
                  for p in parameters}
        key = order_key(parameters, chunk_units, self.written)
        path = None
        if self.store is not None:
            name = f"{plan.document_id}.{scope}" if scope \
                else str(plan.document_id)
            path = self.store / f"{name}.json"
            kept = None
            if path.is_file():
                try:
                    kept = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    kept = None
            if kept and kept.get("key") == key \
                    and rules.get("reuse_stored_order"):
                order = kept.get("order") or {}
                if set(order) == set(pieces) and all(
                        {tuple(k) for k in keys}
                        == {tuple(c.key) for c in pieces[uri]}
                        for uri, keys in order.items()):
                    return {uri: [tuple(k) for k in keys]
                            for uri, keys in order.items()}
        out: dict = {}
        for parameter in parameters:
            sentences = list(self.probes(parameter, plan.document_id) or ()) \
                or [parameter.label]
            out[parameter.uri] = [c.key for c in self.order(
                plan.document_id, sentences, pieces[parameter.uri])]
        if self.trace is not None:
            self.trace("order", plan.document_id, scope=scope or None,
                       passages=len({c.owner for c in chunks}),
                       parameters=len(parameters),
                       first={uri: [list(k) for k in keys[:5]]
                              for uri, keys in out.items()})
        if path is not None:
            owners = list(dict.fromkeys(c.owner for c in chunks))
            path.parent.mkdir(parents=True, exist_ok=True)
            archive.keep(path)
            write_whole(path, json.dumps(
                {"key": key, "complete": True,
                 "answers": [{"owner": list(o),
                              "parameters": [p.uri for p in parameters]}
                             for o in owners],
                 "order": {uri: [list(k) for k in keys]
                           for uri, keys in out.items()}},
                ensure_ascii=False, default=str))
        return out
