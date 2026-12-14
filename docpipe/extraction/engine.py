"""
engine.py: The run does what the drawing of its flow says (owner decisions
2026-11-10 evening: "Freie Ablaufgrafik"; plan of 2026-11-10, sections 2,
9 and 10).

The flow (`flow.py`) is a tree of boxes and frames. This module walks it for
one document and does what each box says, in the order it stands; there is
no second order in the code. What a box does with an answer stays the
reading's (`addressed.Reader`): building a request, looking up an address,
the two checks, folding a value. The engine decides only which box runs
when, for what, how often and in which order:

- "each" iterates what the document settles, its fields, a field's pieces,
  the values read, a value's coordinates; side by side where it says so (one
  pool for a frame side by side whose only step is another side by side:
  each field and each of its pieces, as the reading always asked them), and
  only for the items its condition holds for.
- "round" runs its steps again, at most N times or until the supply its
  question shows is used up, and stops where its condition holds after a
  turn.
- "if" takes the first way whose condition holds, else the last.

Every request carries the id of the box that asked it (`box` in the trace,
owner decision 2026-11-10: the page counts requests per box); a request a
box asks while it reads an answer (the entry of a list, the name of a
scenario, a follow-up) is that box's.

Every step that runs is written to the trace when it is through (`step`,
owner decision 2026-11-14: "sodass eigentlich alles rekonstruierbar ist"):
its id and kind, where it ran (the field, the value, the dimension, the
piece, the round), when it began and how long it took, and what it came
to: a step passed by its condition, the way an "if" took, the turns of a
round and why it ended, the items of an "each".

A box that checks answers (`about`, an own check, `check`) stands right
after the question whose answers it checks and is applied while that
question reads them. An own check refuses an answer where its condition
holds; what it refuses is asked again with its sentence, as often as the
question's follow-ups, then stays unbacked, and is counted under
`check:<name>` (owner decision 2026-11-10: own checks are allowed in the
page; the flow the code brings has none).

Author: Felix Vossel
"""
from __future__ import annotations

import collections
import contextlib
import copy
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from PIL import Image

from .. import rules, shared
from . import addressed, blocks, conditions, fields, general, holes, trace
from . import flow as flow_map
from .addressed import (Asking, Counts, Found, Plan, Read,
                        field_shown_of, years_in)
from .fields import NUMBER, state_for
from .pipeline import (Batch, Row, Source, WorkItem, mark_unanswered,
                       row_label)
from .reading import in_order, link_ranges, slots_of
from .spec import PLAN_FIELDS, group_taken, plan_field_kind


class Stop(Exception):
    """The drawing holds something the run cannot do; the check of the flow
    (`flow.problems`) refuses it before a run."""


# -- what a frame holds -------------------------------------------------------

class Scope:
    """What the run knows at one place of the drawing: the document, the
    item of each frame around it, the round. An item's own values (its
    answer, its supply) live in the scope of its frame's turn."""

    def __init__(self, parent: Optional["Scope"] = None, item: bool = False,
                 **values):
        self.parent = parent
        self.item = item
        self.values = values

    def get(self, key, default=None):
        scope = self
        while scope is not None:
            if key in scope.values:
                return scope.values[key]
            scope = scope.parent
        return default

    def has(self, key) -> bool:
        scope = self
        while scope is not None:
            if key in scope.values:
                return True
            scope = scope.parent
        return False

    def owner(self) -> "Scope":
        """The scope of the innermost item: where a box keeps its answer."""
        scope = self
        while scope is not None and not scope.item:
            scope = scope.parent
        return scope or self

    def put(self, key, value) -> None:
        self.owner().values[key] = value

    def used_up(self) -> None:
        """The question of the innermost round has nothing left to show:
        that round ends."""
        scope = self
        while scope is not None and "used_up" not in scope.values:
            scope = scope.parent
        if scope is not None:
            scope.values["used_up"] = True

    def drew(self) -> None:
        """A question of the innermost round showed pieces of its supply."""
        scope = self
        while scope is not None and "drew" not in scope.values:
            scope = scope.parent
        if scope is not None:
            scope.values["drew"] = True

    def child(self, item: bool = False, **values) -> "Scope":
        return Scope(self, item, **values)



def combed(plan) -> str:
    """The case of `state_rules` a search that found nothing ends in: in a
    document in which an earlier stage left a table or figure without content
    that is no finding about the document (`holes`, owner request
    2026-11-19)."""
    return ("unstated_with_holes" if holes.of(getattr(plan, "document_id",
                                                      None))
            else "unstated_after_combing")

@dataclass
class Doc:
    """One reading of a document."""
    plan: Plan
    counts: Counts
    parameters: list
    chunks: object = None           # None, [pieces] or {uri: [...] or None}
    order_of: dict = field(default_factory=dict)
    order_fields: Optional[Callable] = None
    reads: list = field(default_factory=list)       # works, document fields
    field_reads: list = field(default_factory=list)  # document fields
    find_reads: list = field(default_factory=list)
    by_find: dict = field(default_factory=dict)     # (uri, owner) -> Read
    valued: dict = field(default_factory=dict)      # id(read) -> frame
    # coordinate -> seen; facts made once. Both are built by one thread
    # whole, before another sees them (the questions of a document run in
    # threads); they are no part of what makes two readings equal.
    seen_of: shared.PerKey = field(
        default_factory=lambda: shared.PerKey("pieces shown"),
        compare=False, repr=False)
    started: float = field(default_factory=time.monotonic)
    about: shared.PerKey = field(
        default_factory=lambda: shared.PerKey("facts of the document"),
        compare=False, repr=False)
    # The variables the page's steps made for the whole document
    # (`general.put`, owner decision 2026-11-12).
    made: dict = field(default_factory=dict)

    @property
    def whole(self) -> bool:
        """Is the whole document read (no pass over a part of it)?"""
        return self.chunks is None or (isinstance(self.chunks, dict) and any(
            got is None for got in self.chunks.values()))

    def pieces_of(self, uri: str) -> list:
        got = self.chunks.get(uri) if isinstance(self.chunks, dict) \
            else self.chunks
        return list(self.plan.chunks) if got is None else list(got)


@dataclass
class FieldItem:
    """A field of the document asked once, or a thing it settles."""
    key: str                        # the field's uri or the settled key
    shown: Optional[dict]           # as a request shows it; None for a
    #                                 parameter: built by the box that asks
    sentences: list
    numbers: bool = False
    listed: Optional[tuple] = None
    parameter: object = None
    settled: Optional[dict] = None
    found: list = field(default_factory=list)
    lost: Optional[str] = None
    asked_by: Optional[str] = None  # the id of the box that asked it
    reads: Optional[list] = None
    first_source: Optional[Source] = None   # of the first request's chunks


@dataclass
class ValueItem:
    read: Read
    row: Row
    rows: list
    clone: Callable


@dataclass
class CoordItem:
    read: Read
    row: Row
    slot: object
    # How the spec asks a value's coordinates (`spec.Coordinates`): which
    # are read only at the value's own passage or with the number itself.
    coordinates: object
    before: list
    clone: Callable
    made: list = field(default_factory=list)
    sentence: Optional[str] = None
    sentences: list = field(default_factory=list)
    seen: Optional[set] = None
    ordered: set = field(default_factory=set)
    chunk: object = None
    located: bool = False
    seen_of: Optional[shared.PerKey] = None
    # The rules whose second way the requests of this coordinate went
    # through (`second_ways`), noted on them.
    ways: list = field(default_factory=list)
    # The pieces the request at the value's own place asked to see, shown
    # first by the search that follows it, and the pictures of figures its
    # requests saw, each once (owner decision 2026-11-12).
    fetched: list = field(default_factory=list)
    pictures: set = field(default_factory=set)
    # A request about it got no answer in the expected form: it is not
    # "not stated" while that request's chunks were never answered (owner
    # decision 2026-11-13, point 1; the condition "unanswered").
    unanswered: bool = False
    # The pieces a request of it showed whole; `seen` also holds the piece
    # the rule `search_skips_own_piece` leaves out without showing it.
    whole: set = field(default_factory=set)


class ListSupply:
    """The pieces a field of the document is asked over: the title page with
    the first request, then the pieces in their order, a few a request. The
    pieces a reply asked to see (*fetched*) come first in the next request,
    beyond the pieces of the order and not counted in them; no piece is
    shown twice (*seen*, owner decision 2026-11-12)."""

    def __init__(self, pieces: list):
        self.pieces = list(pieces)
        self.at = 0
        self.started = False
        self.fetched: list = []
        self.seen: set = set()

    def take(self, size: int):
        """(first request?, pieces) of the next request, None where the
        supply is used up."""
        first = not self.started
        self.started = True
        fetched = [c for c in dict.fromkeys(self.fetched)
                   if c.key not in self.seen]
        self.fetched = []
        batch: list = []
        while self.at < len(self.pieces) and len(batch) < size:
            piece = self.pieces[self.at]
            self.at += 1
            if piece.key not in self.seen and piece not in fetched:
                batch.append(piece)
        if first and not fetched:
            # The first request takes its size of the order, as it always
            # did, whether or not a piece of it was shown.
            batch = self.pieces[:size]
            self.at = size
        batch = fetched + batch
        if not batch and not first:
            return None
        self.seen.update(c.key for c in batch)
        return first, batch

    def left(self) -> int:
        return max(0, len(self.pieces) - self.at) + len(self.fetched)


class SearchSupply:
    """The pieces a coordinate's search shows: the pieces it was given
    (*first*, shown together in the first request), then the pieces of its
    order a few at a time (*ranked*, made the first time it is needed), the
    pieces a reply fetched itself first in the next request; no piece twice
    (`seen`, the coordinate's) unless the rule `show_twice` says it may be
    shown a second time. *limit* is the most pieces the search shows (the
    flow's number of chunks), *reorder* puts the pieces left in order again
    with the sentence of the round: before every request where the rule
    `rerank_when` says so, and where the round's sentence (*current()*) is
    no longer the one the order was made with (*sentence*), so that a new
    sentence from round 2 on (rule `phrase_anew`) searches with it (owner
    decision 2026-11-13, point 7)."""

    def __init__(self, first: list, ranked: Optional[Callable], label: str,
                 limit: Optional[int] = None,
                 reorder: Optional[Callable] = None,
                 sentence: Optional[str] = None,
                 current: Optional[Callable] = None):
        self.first = list(first)
        self.ranked = ranked
        self.order: Optional[list] = None
        self.label = label
        self.fetched: list = []
        self.started = False
        self.limit = limit
        self.reorder = reorder
        self.sentence = sentence
        self.current = current
        # How often each piece was shown by this supply, the pieces of its
        # order taken, the pieces a reply fetched that were shown, and the
        # rules whose second way a request went through.
        self.shown: dict = {}
        self.walked: set = set()
        self.fetched_shown = 0
        self.ways: set = set()
        # The search that put the pieces left in their order (its number in
        # the trace), each piece's place in that order, and of the pieces
        # the last request took, (search, place) by piece (owner decision
        # 2026-11-14: a request names the search its pieces come from).
        self.sid: Optional[int] = None
        self.places: dict = {}
        self.taken: dict = {}

    def _ranked(self) -> list:
        if self.ranked is None:
            return []
        if self.order is None:
            self.order = list(self.ranked() or [None])
            self._ordered([c for c in self.order if c is not None])
        return [c for c in self.order if c is not None]

    def _ordered(self, pieces: list) -> None:
        """The search just made put *pieces* in their order."""
        self.sid = trace.last_search()
        self.places = {c.key: at for at, c in enumerate(pieces, 1)}

    def _open(self, piece, seen: set, twice: bool) -> bool:
        """May *piece* be shown now? Not if it was shown, or twice where
        the rule `show_twice` allows a second time."""
        if not twice:
            return piece.key not in seen
        times = self.shown.get(piece.key, 0) or (
            1 if piece.key in seen else 0)
        return times < 2

    def take(self, size: int, seen: set) -> tuple:
        """(pieces, what they are: the supply's label or "fetched") of the
        next request; ([], None) where nothing is left. The kinds of pieces
        come in the order of the rule `supply_order`: those before the
        ranked ones are shown together, the ranked ones only where none of
        them is left."""
        first = not self.started
        self.started = True
        twice = rules.get("show_twice")
        counted = rules.get("fetched_count")
        batch: list = []
        label = "fetched"
        used = False
        for kind in rules.get("supply_order"):
            if kind == "fetched":
                batch += self.fetched
                used = True
            elif kind == "beside" and first:
                batch += self.first
                label = self.label
            elif kind == "ranked":
                batch = [c for c in dict.fromkeys(batch)
                         if self._open(c, seen, twice)]
                if batch:
                    break
                left = [c for c in self._ranked()
                        if self._open(c, seen, twice)
                        and not (twice and c.key in self.walked)]
                now = self.current() if self.current is not None else None
                if left and rules.get("rerank_when") == "each_round" \
                        and self.reorder is not None:
                    left = self.reorder(left)
                    self._ordered(left)
                    self.ways.add("rerank_when")
                    self.sentence = now
                elif left and self.reorder is not None and now \
                        and self.sentence is not None \
                        and now != self.sentence:
                    # A new sentence of the round: the pieces left in its
                    # order, once, and again only for the next new one.
                    left = self.reorder(left)
                    self._ordered(left)
                    self.ways.add("phrase_anew")
                    self.sentence = now
                if left and counted and self.limit is not None:
                    left = left[:max(0, self.limit - len(self.walked)
                                     - self.fetched_shown)]
                    self.ways.add("fetched_count")
                if left:
                    if used:
                        self.fetched = []
                    left = left[:size]
                    self.walked.update(c.key for c in left)
                    if twice and any(self.shown.get(c.key) or c.key in seen
                                     for c in left):
                        self.ways.add("show_twice")
                    for c in left:
                        self.shown[c.key] = self.shown.get(c.key, 0) + 1
                    self.taken = {c.key: (self.sid, self.places.get(c.key))
                                  for c in left}
                    return left, self.label
        fetched = {c.key for c in self.fetched}
        if used:
            self.fetched = []
        batch = [c for c in dict.fromkeys(batch)
                 if self._open(c, seen, twice)]
        if not batch:
            return [], None
        if twice and any(self.shown.get(c.key) or c.key in seen
                         for c in batch):
            self.ways.add("show_twice")
        if counted:
            self.fetched_shown += len([c for c in batch
                                       if c.key in fetched])
        for c in batch:
            self.shown[c.key] = self.shown.get(c.key, 0) + 1
        self.taken = {}
        return batch, label

    def left(self, seen: set) -> int:
        twice = rules.get("show_twice")
        return len([c for c in self._ranked()
                    if self._open(c, seen, twice)]) \
            + len([c for c in self.first if self._open(c, seen, twice)])


@dataclass
class Answer:
    """What the last question of an item came to."""
    answered: bool = False
    finds: int = 0
    zero: bool = True
    other_passage: bool = False
    words: str = ""
    quote: str = ""
    follow_ups: int = 0             # follow-up questions it took
    refusal: str = "none"           # why a find of it was refused


def language_of(texts) -> str:
    """The short name of the language the *texts* are written in, or
    "other": the language of the rule `language_words` whose words they
    have most of; "other" where two languages have as many, or none has
    any."""
    table = rules.get("language_words")
    words = re.findall(r"[^\W\d_]+", " ".join(texts).casefold())
    counts = {language: 0 for language in table}
    for language, listed in table.items():
        own = {word.casefold() for word in listed}
        counts[language] = sum(1 for word in words if word in own)
    best = max(counts.values(), default=0)
    leaders = [language for language, n in counts.items() if n == best]
    return leaders[0] if best > 0 and len(leaders) == 1 else conditions.OTHER


def refusal_of(failed) -> str:
    """The reason most of the refusals of a question came to, as a
    condition names it (`conditions.REFUSALS`)."""
    if not failed:
        return "none"
    why = max(failed, key=lambda one: failed[one])
    if str(why).startswith("check:"):
        return "own_check"
    return why if why in conditions.REFUSALS else "other"


# -- the engine ---------------------------------------------------------------

# The top boxes the runner does once a document is read, each in its own
# step (`Engine.step_of`).
AFTER = ("write",) + flow_map.ENDS

class Engine:
    """The drawing *tree* of a flow done for documents with the reading
    *reader* (`addressed.Reader`)."""

    def __init__(self, reader, tree: Optional[list] = None):
        self.reader = reader
        self.tree = tree if tree is not None else flow_map.tree_of(None)
        # Both are built at first use, by one thread, whole before another
        # thread sees them: the questions of a document run in threads.
        self._first_of = shared.PerKey("steps of nested questions")
        self._after_of = shared.Once(self._make_after,
                                     "the steps after each step")
        # the boxes were held to their profile when the drawing was loaded
        said = flow_map.problems(self.tree, profile=flow_map.ANY_PROFILE)
        if said:
            raise Stop("; ".join((f"{p['id']}: " if p["id"] else "")
                                 + p["message"] for p in said[:3]))
        top = [node for node in self.tree if isinstance(node, dict)]
        # What prepares the document is done once, where it stands and is
        # on (owner decision 2026-11-12: no step but writing is fixed); a
        # step that is not there is not done, the chunks are then cut as
        # the rules say.
        prepares = [n for n in top if "box" in n
                    and rules.step_kind(n) in flow_map.PREPARES
                    and not n.get("off")]
        self.prepares = {rules.step_kind(n): n for n in prepares}
        self.split_node = self.prepares.get("split")
        self.settled_frames = [n for n in top if n.get("each") == "settled"]
        self.reading = [n for n in top if not (
            "box" in n and rules.step_kind(n) in flow_map.PREPARES + AFTER)
                        and n.get("each") != "settled"]
        values = [n for n in top if n.get("each") == "value"]
        self.sweep_frame = next(
            (child for frame in values for child in frame.get("steps") or []
             if child.get("each") == "coordinate"), None)
        if self.sweep_frame is None:
            self.sweep_frame = next((n for n, _ in flow_map.walk(self.tree)
                                     if n.get("each") == "coordinate"), None)
        # The frame of values the frame of coordinates stands in: a pass
        # over a stored harvest asks its rows as that frame asks the values
        # of a harvest (`sweeps_together`).
        self.sweep_values = next(
            (next((f for f in reversed(frames) if f.get("each") == "value"),
                  None)
             for n, frames in flow_map.walk(self.tree)
             if n is self.sweep_frame), None)

    def sweeps_together(self) -> bool:
        """Does a pass over a stored harvest ask the rows of a coordinate
        side by side? Where the frame of values its frame of coordinates
        stands in asks the values of a harvest side by side ("together"),
        as the harvest asks them (owner decision 2026-12-08, "Nicht immer
        messen, einfach schneller machen")."""
        return bool(self.sweep_values is not None
                    and self.sweep_values.get("together"))

    # -- the values a step sets for itself ------------------------------------

    @staticmethod
    def own_values(node: dict) -> dict:
        """What *node* sets for itself while it runs: its "rules", and a
        box's own numbers ("own") under the names of the flow's numbers."""
        values = dict(node.get("rules") or {})
        if "box" in node:
            by_key = {s.key: s for s in blocks.settings_of(node)}
            for key, value in (node.get("own") or {}).items():
                setting = by_key.get(key)
                if setting is not None and setting.number:
                    values[setting.number] = value
        return values

    def step(self, node: Optional[dict], **extra):
        """Read with *node*'s own values laid over those of the frames it
        stands in, while it runs (`rules.STEP`); work it hands to other
        threads takes them along (`runner.run_each` copies the context).
        *extra* are values of the run's rules laid over them, as the pass of
        a field's find step sets them (`find_again`). No node (a step of the
        preparation that is not drawn): the run's values."""
        if node is None:
            return contextlib.nullcontext()
        return rules.in_step(rules.stepped(
            node, {**self.own_values(node), **extra}))

    # -- numbers and settings of a box ----------------------------------------

    def number(self, node: dict, key: str) -> int:
        """A number setting of a box: its own value, else that of a frame
        around it, else the named number of the flow as the run reads it (a
        setting of the run won over the file already, `flow.in_effect`)."""
        own = node.get("own") or {}
        settings = blocks.settings_of(node)
        if key in own:
            rules.noted(next(s for s in settings if s.key == key).number)
            return int(own[key])
        setting = next(s for s in settings if s.key == key)
        reader = self.reader
        name = setting.number
        stepped, value = rules.stepped_value(name)
        if stepped:
            return int(value)
        if name == "search_pieces":
            return reader.budget
        if name in ("search_tables", "search_figures", "search_text"):
            return reader.shares[{"search_tables": "table",
                                  "search_figures": "figure",
                                  "search_text": "section"}[name]]
        if name == "search_per_request":
            return reader.per_request
        return int(getattr(reader.numbers, name))

    @staticmethod
    def setting(node: Optional[dict], key: str, kind: str = ""):
        """A setting of a box: its own value, else its rule's, else its
        default. A box of *kind* that is not drawn (*node* None) has the
        rule's or the default."""
        sets = (node or {}).get("set") or {}
        if key in sets:
            return sets[key]
        found = blocks.preset_of(node)
        if found is not None and found.values and key in found.values:
            return found.values[key]
        setting = next(s for s in (
            blocks.settings_of(node) if node is not None
            else blocks.LIBRARY[kind].settings) if s.key == key)
        if setting.rule:
            return rules.get(setting.rule)
        return setting.default

    @contextlib.contextmanager
    def counted(self, doc):
        """The counts of one question, apart from the counts of the other
        questions asked side by side, so that what it came to (the
        follow-ups it took, why its finds were refused) is its own; they
        are added to the document's when it is through."""
        part = Counts()
        try:
            yield part
        finally:
            with doc.counts.lock:
                doc.counts.asked.update(part.asked)
                doc.counts.failed.update(part.failed)
                doc.counts.questions += part.questions
                doc.counts.assigned.update(part.assigned)

    @staticmethod
    def came_to(part: Counts) -> dict:
        """What a question's own counts say of its answer (`Answer`)."""
        return {"follow_ups": part.asked.get("follow", 0),
                "refusal": refusal_of(part.failed)}

    def shares_of(self, node: dict) -> dict:
        return {"table": self.number(node, "tables"),
                "figure": self.number(node, "figures"),
                "section": self.number(node, "text")}

    # -- facts for conditions -------------------------------------------------

    def facts(self, scope: Scope, got: Optional[Found] = None
              ) -> conditions.Facts:
        """What a condition can know at *scope*; *got* is the find an own
        check is looking at."""
        reader = self.reader

        def get(subject: str, prop: str):
            doc: Doc = scope.get("doc")
            plan = doc.plan if doc is not None else scope.get("plan")
            coord: Optional[CoordItem] = scope.get("coord")
            value: Optional[ValueItem] = scope.get("value")
            parameter = scope.get("parameter")
            if subject == "document":
                if prop == "works":
                    return "work" in plan.names
                if prop == "plan_years":
                    return bool(plan.bases)
                if prop == "pieces":
                    return len(plan.chunks)
                if prop in ("language", "pages", "title"):
                    return self.about_document(doc, plan)[prop]
                if prop == "requests":
                    return sum(doc.counts.asked.values()) \
                        if doc is not None else 0
                if prop == "seconds":
                    return time.monotonic() - doc.started \
                        if doc is not None else 0
            if subject == conditions.VAR:
                return general.get(scope, prop)
            if subject == "run":
                return doc.whole if doc is not None else True
            if subject == "round":
                return scope.get("round", 0)
            if subject == "field":
                if parameter is None:
                    raise LookupError("no field here")
                return {"has_list": reader.listed(parameter) is not None,
                        "numbers": parameter.is_numeric,
                        "once": bool(getattr(parameter, "once_per_document",
                                             False)),
                        "takes_group": group_taken(parameter),
                        "unit": parameter.unit_target or "",
                        "kind": parameter.value_type,
                        "rows": self.rows_read(doc, parameter)
                        if prop == "rows" else 0,
                        "name": parameter.uri}[prop]
            if subject == "value":
                row = coord.row if coord is not None else (
                    value.row if value is not None else None)
                if row is None:
                    raise LookupError("no value here")
                claim = row.claim
                words = str(claim.get("value_raw") or claim.get("value")
                            or "")
                read = coord.read if coord is not None else value.read
                at = claim.get("at") or {}
                owner = tuple(at.get("owner") or ())
                number = claim.get("value")
                return {"field": read.batch.parameter.uri, "words": words,
                        "length": len(words),
                        "scenario_name": bool(getattr(
                            read.batch.parameter, "merged", None)),
                        "passage": owner[0] if owner else "",
                        "in_table": bool(owner) and owner[0] == "table",
                        "in_text": bool(owner) and owner[0] == "section",
                        "number": number if isinstance(number, (int, float))
                        and not isinstance(number, bool) else 0,
                        "quote": str(claim.get("quote") or "")}[prop]
            if subject == "chunk":
                chunk = scope.get("chunk")
                if isinstance(chunk, list):
                    chunk = chunk[0] if chunk else None
                if chunk is None and coord is not None:
                    at = coord.row.claim.get("at") or {}
                    chunk = plan.chunk_of(
                        tuple(at.get("owner") or ()),
                        int(at.get("line") or 1),
                        coord.read.batch.parameter.is_numeric)
                if chunk is None:
                    raise LookupError("no chunk here")
                return chunk.passage.kind
            if subject == "coordinate":
                if coord is None:
                    raise LookupError("no coordinate here")
                slot, claim = coord.slot, coord.row.claim
                if prop == "name":
                    return slot.name
                if prop == "state":
                    return claim.get(f"{slot.name}_state") or ""
                if prop == "kind":
                    if slot.name == "quantity" and slot.is_closed:
                        return "quantity"
                    if slot.name == "work":
                        return "work"
                    if getattr(slot, "merged", None):
                        return "name"
                    if slot.kind == NUMBER:
                        return "number"
                    return "list" if slot.is_closed else "text"
                if prop == "own_only":
                    asked = coord.coordinates
                    own = slot.name in tuple(
                        getattr(asked, "own_passage", ()) or ()) + tuple(
                        getattr(asked, "own_value", ()) or ())
                    # An open unit is searched like an open dimension where
                    # the rule `unit_searched` is on.
                    return own and not (slot.name == fields.UNIT
                                        and rules.get("unit_searched"))
                if prop == "own_value":
                    # Printed with the number itself ("ca.", "bis zu"):
                    # read once with the value, never asked again (owner
                    # decision 2026-11-06).
                    return slot.name in tuple(
                        getattr(coord.coordinates, "own_value", ()) or ())
                if prop == "unanswered":
                    return coord.unanswered
                if prop == "required":
                    return bool(getattr(slot, "keep", False))
                if prop == "year":
                    return slot.kind == NUMBER
                if prop == "closed_before":
                    return fields.closed(coord.before, claim)
                if prop == "plan_years":
                    return any(b.get("axis") == slot.name
                               for b in plan.bases)
            if subject == "pieces":
                supply = scope.get("supply")
                seen = coord.seen if coord is not None and coord.seen \
                    is not None else set()
                if prop == "shown":
                    return len(seen)
                if prop == "left":
                    if isinstance(supply, SearchSupply):
                        return supply.left(seen)
                    if isinstance(supply, ListSupply):
                        return supply.left()
                    return 0
                if prop == "never_shown":
                    numbers = coord.read.batch.parameter.is_numeric \
                        if coord is not None else False
                    return len([c for c in plan.pieces(numbers)
                                if c.key not in seen])
            if subject in ("answer", "quote"):
                answer = None
                if got is not None:
                    answer = Answer(True, 1, False, False, got.words or "",
                                    got.quote)
                    if coord is not None and got.source is not None:
                        own = tuple((coord.row.claim.get("at") or {})
                                    .get("owner") or ())
                        answer.other_passage = \
                            (got.source.owner_kind,
                             got.source.owner_id) != own
                else:
                    # The answer of the condition's own item, never one of
                    # an item around it: where no box of it asked (off, or
                    # passed by its condition), nothing came back.
                    answer = scope.owner().values.get("answer") \
                        or Answer(False)
                if subject == "answer":
                    return {"answered": answer.answered,
                            "zero": answer.zero, "finds": answer.finds,
                            "other_passage": answer.other_passage,
                            "words_empty": not answer.words.strip(),
                            "follow_ups_used": answer.follow_ups,
                            "refusal": answer.refusal}[prop]
                quote = answer.quote or ""
                return {"length": len(quote),
                        "lines": len([q for q in quote.split("\n")
                                      if q.strip()]),
                        "number": any(ch.isdigit() for ch in quote),
                        "year": bool(years_in(quote))}[prop]
            raise LookupError(f"{subject} {prop} is not known here")
        return conditions.Facts(get)

    def rows_read(self, doc, parameter) -> int:
        """How many values of the field the document's reads hold so far."""
        if doc is None:
            return 0
        return sum(len(read.claims) for read in doc.field_reads
                   + doc.find_reads
                   if read.batch.parameter.uri == parameter.uri)

    def about_document(self, doc, plan: Plan) -> dict:
        """What the document says of itself, made once per reading: its
        language, its pages and its title."""
        def make() -> dict:
            texts = [source.text or "" for source in plan.sources][
                :int(rules.get("language_sample_texts"))]
            pages = [(source.provenance or {}).get("page")
                     for source in plan.sources]
            context = self.reader.context(plan.document_id) or {}
            return dict(
                language=language_of(texts),
                pages=max([p for p in pages if isinstance(p, int)] or [0]),
                title=str(context.get("name") or ""))

        return make() if doc is None else doc.about.get("facts", make)

    def holds(self, condition, scope: Scope) -> bool:
        if condition is None:
            return True
        return conditions.holds(condition, self.facts(scope))

    @staticmethod
    def figure_facts(source: Source) -> conditions.Facts:
        """What a condition of the step that writes out the figures
        knows of a figure."""
        def size() -> tuple:
            try:
                with Image.open(source.image_path) as image:
                    return image.size
            except Exception:
                return (0, 0)

        def get(subject: str, prop: str):
            if subject != "figure":
                raise LookupError(f"{subject} {prop} is not known here")
            if prop == "description":
                return source.text or ""
            if prop == "has_image":
                return bool(source.image_path)
            if prop == "page":
                page = (source.provenance or {}).get("page")
                return page if isinstance(page, int) else 0
            return size()[0 if prop == "image_width" else 1]
        return conditions.Facts(get)

    def writes_figures(self, node: dict, document_id: int) -> dict:
        """How the step *node* writes out a figure for the kept lines
        (`addressed.Transcripts`): its request, as its parts say ("ask":
        None where it has no prompt to ask with), and its prompt, inputs
        and answer form where they are not its preset's ("told"), which a
        kept transcription is named by besides the model."""
        from . import targets
        ask = general.Ask(self, node, Scope(None, True),
                          document_id=document_id)
        preset = general.preset_of(node)
        told: dict = {}
        if not ask.standard:
            told["prompt"] = ask.prompt
        if preset is None or ask.inputs != list(preset.inputs):
            told["inputs"] = ask.inputs
        if preset is None or ask.reply != preset.reply:
            told["reply"] = ask.reply
        target = targets.TARGETS.get(ask.into.get("to"))
        if target is None or target.run is None or not ask.asks():
            return {"ask": None, "told": told or None}

        def one(source, _document_id):
            # Counted as the figures asked, by the plan.
            return target.run(ask.with_values({"figure": source}), Counts())
        return {"ask": one, "told": told or None}

    def included(self, sources: list) -> list:
        """The sources the document step reads: the kinds of passages of
        the rule `include_kinds`, on the pages of the rule `pages`."""
        kinds = set(rules.get("include_kinds"))
        pages = rules.get("pages")
        if len(kinds) == 3 and pages is None:
            return sources
        out = []
        for source in sources:
            if source.owner_kind not in kinds:
                continue
            if pages is not None:
                page = (source.provenance or {}).get("page")
                if not isinstance(page, int) \
                        or not pages[0] <= page <= pages[1]:
                    continue
            out.append(source)
        return out

    # -- the document ---------------------------------------------------------

    def cut(self) -> addressed.Cut:
        """How the drawing cuts a document into pieces (its split box)."""
        node = self.split_node
        return addressed.Cut(
            lines=self.number_of_split("lines"),
            new_piece=self.setting(node, "new_piece", "split"),
            across=bool(self.setting(node, "across", "split")),
            table_head=bool(self.setting(node, "table_head", "split")),
            caption=bool(self.setting(node, "caption", "split")),
            figure_numbers=bool(self.setting(node, "figure_numbers",
                                             "split")))

    def number_of_split(self, key: str) -> int:
        node = self.split_node
        own = (node or {}).get("own") or {}
        name = {"lines": "piece_lines"}[key]
        if key in own:
            rules.noted(name)
            return int(own[key])
        return flow_map.number(self.reader.numbers, name)

    def plan(self, document_id: int, sources: list, transcripts=None,
             each=None, numbers=None) -> tuple:
        """(Plan, Counts) of a document: its figures transcribed
        (*transcripts*), its pieces cut as the split box says, then the
        lists and what it settles (`prepare`)."""
        counts = Counts()
        with self.step(self.prepares.get("document")):
            sources = self.included(sources)
        node = self.prepares.get("transcribe")
        figures = [] if node is None else \
            [s for s in sources if s.owner_kind == "figure"]
        if figures and "when" in node:
            figures = [s for s in figures if conditions.holds(
                node["when"], self.figure_facts(s))]
        lines, asked = {}, 0
        if transcripts is not None and figures:
            with self.step(node), addressed.asking(
                    Asking(node["id"], follow_ups=self.follow_ups_of(node))):
                lines, asked = transcripts(
                    document_id, figures, each,
                    **self.writes_figures(node, document_id))
        with self.step(self.split_node):
            cut = self.cut()
        with self.step(self.prepares.get("document")):
            plan = Plan(document_id, sources, lines,
                        numbers=numbers or self.reader.numbers, cut=cut,
                        cutting=lambda: self.step(self.split_node))
        if asked:
            counts.ask("transcribe", asked)
        self.prepare(plan, counts)
        return plan, counts

    def prepare(self, plan: Plan, counts: Counts) -> None:
        """The lists of the document and what it settles, as the drawing
        says."""
        if "lists" in self.prepares:
            with self.step(self.prepares["lists"]):
                self.reader.lists_of(plan)
        doc = Doc(plan, counts, [])
        scope = Scope(None, True, doc=doc, plan=plan)
        for frame in self.settled_frames:
            if not frame.get("off"):
                self.run_node(frame, scope)

    def read(self, plan: Plan, parameters: list, chunks=None,
             counts: Optional[Counts] = None,
             order_of: Optional[dict] = None,
             order_fields: Optional[Callable] = None) -> list:
        """[Read] of *parameters* in *plan*: one per field and passage it
        was read in. *chunks* are the pieces read: all where None, else a
        list, or {uri: list or None} per field; *order_of* {uri: [piece
        key]} the order each field reads them in, or *order_fields(located
        fields)* makes it where the drawing orders them (`sentences`)."""
        counts = counts or Counts()
        if "lists" in self.prepares:
            with self.step(self.prepares["lists"]):
                self.reader.lists_of(plan)
        doc = Doc(plan, counts, list(parameters), chunks,
                  dict(order_of or {}), order_fields)
        scope = Scope(None, True, doc=doc, plan=plan)
        # A step at the top that is off is not done, as in every frame.
        self.run_steps(self.reading, scope)
        reader = self.reader
        for read in doc.find_reads:
            if not read.claims and read.lost:
                read.unread = True
                read.why = read.lost[0]
                read.lost = []
            reader._traced("read", plan.document_id,
                           parameter=read.batch.parameter.uri,
                           kind=read.batch.items[0].source.owner_kind,
                           owner=read.batch.items[0].source.owner_id,
                           values=len(read.claims), asked=read.asked,
                           failed=dict(read.failed),
                           unanswered=read.unanswered,
                           **({"unread": True, "why": read.why}
                              if read.unread else {}))
        return doc.reads + doc.find_reads

    def coordinate(self, plan: Plan, read: Read, row: Row, slot,
                   counts: Counts, clone: Callable) -> list:
        """One coordinate of one value asked as the drawing's frame of
        coordinates asks it (a pass over a stored harvest,
        `surveyed.SurveyedHarvest.sweep`): [the rows made beside it]."""
        if self.sweep_frame is None:
            return []
        doc = Doc(plan, counts, [read.batch.parameter])
        scope = Scope(None, True, doc=doc, plan=plan)
        value = ValueItem(read, row, [row], clone)
        vscope = scope.child(True, value=value,
                             parameter=read.batch.parameter)
        # The coordinates asked before it, as in the run (owner decision
        # 2026-11-13, point 11): "closed before" holds in a pass as well.
        before = []
        for one in self.slot_sequence(read.batch.parameter):
            if one.name == slot.name:
                break
            before.append(one)
        item = CoordItem(read, row, slot, self.reader.spec.coordinates,
                         before, clone)
        cscope = vscope.child(True, coord=item)
        if self.holds(self.sweep_frame.get("when"), cscope):
            self.run_steps(self.sweep_frame.get("steps") or [], cscope)
        return item.made

    # -- running the drawing --------------------------------------------------

    def run_steps(self, steps: list, scope: Scope) -> None:
        for node in steps:
            if isinstance(node, dict) and not node.get("off"):
                self.run_node(node, scope)

    def run_node(self, node: dict, scope: Scope) -> None:
        if not trace.enabled() or blocks.is_attached(node) \
                and flow_map.kind_of(node) == "box":
            self._run_node(node, scope, {})
            return
        started = time.time()
        came: dict = {}
        try:
            self._run_node(node, scope, came)
        except Exception as exc:
            came["failed"] = type(exc).__name__
            raise
        finally:
            self.traced_step(node, scope, came, started)

    def traced_step(self, node: dict, scope: Scope, came: dict,
                    started: float) -> None:
        """A step that ran, in the trace of its document (`step`)."""
        doc = scope.get("doc")
        plan = doc.plan if doc is not None else scope.get("plan")
        document_id = getattr(plan, "document_id", None)
        if document_id is None:
            return
        kind = flow_map.kind_of(node)
        trace.event("step", document_id, node=node.get("id"), kind=kind,
                    **({"box": node.get("box")} if kind == "box" else {}),
                    **self.where(scope), **came,
                    started_at=round(started, 3),
                    ms=trace.ms_since(started))

    @staticmethod
    def where(scope: Scope) -> dict:
        """Where a step runs, as its trace notes it: the field, the value
        and its passage, the dimension, the piece and the round."""
        out: dict = {}
        coord = scope.get("coord")
        value = scope.get("value")
        parameter = scope.get("parameter")
        item = scope.get("field_item")
        try:
            if coord is not None:
                claim = coord.row.claim
                out.update(parameter=coord.read.batch.parameter.uri,
                           coordinate=coord.slot.name, value=coord.row.label,
                           owner=((claim.get("at") or {}).get("owner")
                                  or [None, None])[1])
            elif value is not None:
                out.update(parameter=value.read.batch.parameter.uri,
                           value=value.row.label)
            elif parameter is not None:
                out["parameter"] = getattr(parameter, "uri", None)
            elif item is not None:
                out["parameter"] = item.key
            chunk = scope.get("chunk")
            if isinstance(chunk, (list, tuple)) and chunk:
                chunk = chunk[0]
            if chunk is not None and hasattr(chunk, "key"):
                out["chunk"] = list(chunk.key)
        except AttributeError:
            pass
        number = scope.get("round")
        if number:
            out["round"] = number
        return out

    def _run_node(self, node: dict, scope: Scope, came: dict) -> None:
        kind = flow_map.kind_of(node)
        if kind == "box":
            kind = blocks.LIBRARY[node["box"]]
            if blocks.is_attached(node):
                return          # applied by the question before it
            with self.step(node):
                if "when" in node and not self.holds(node["when"], scope):
                    came["passed"] = True
                    return
                # A box of a profile runs the code its profile gives it
                # (`blocks.Box.run`), one of the core the engine's own.
                if kind.run is not None:
                    kind.run(self, node, scope)
                else:
                    getattr(self, f"box_{node['box']}")(node, scope)
        elif kind == "each":
            with self.step(node):
                items = self.each(node, scope)
                if items is not None:
                    came["items"] = items
        elif kind == "round":
            with self.step(node):
                came["turns"], came["ended"] = self.round(node, scope)
        elif kind == "if":
            with self.step(node):
                for at, way in enumerate(node.get("if") or []):
                    if self.holds(way.get("when"), scope):
                        came["way"] = at
                        self.run_steps(way.get("steps") or [], scope)
                        return
                came["way"] = "else"
                self.run_steps(node.get("else") or [], scope)

    def round(self, node: dict, scope: Scope) -> tuple:
        """(turns, why the round ended: "used_up" its supply, "stop" its
        condition held, "no_draw" a turn showed nothing of its supply, "most"
        its most turns)."""
        spec = node.get("round") or {}
        most = spec.get("most")
        # Where a round that has a most of its own may go on after a turn
        # that reached no question; one without a most always ends there,
        # so that it cannot run for ever.
        goes_on = rules.get("round_ends") == "supply_used_up" \
            and most is not None
        number = 0
        while most is None or number < most:
            number += 1
            turn = scope.child(False, round=number, used_up=False,
                               drew=False)
            self.run_steps(node.get("steps") or [], turn)
            if turn.values.get("used_up"):
                return number, "used_up"
            if "stop" in node and self.holds(node["stop"], turn):
                return number, "stop"
            # A turn that showed nothing of the supply (its question was
            # passed by its condition) cannot use it up: the round ends.
            if spec.get("supply") and not turn.values.get("drew") \
                    and not goes_on:
                return number, "no_draw"
        return number, "most"

    # -- each -----------------------------------------------------------------

    def items(self, node: dict, scope: Scope) -> list:
        """[(child scope values)] of the items *node* iterates at *scope*."""
        what = node["each"]
        if what == "list":
            return general.list_items(node, scope)
        doc: Doc = scope.get("doc")
        plan = doc.plan
        reader = self.reader
        if what == "settled":
            out = []
            year = next((slot for slot in reader.frame_slots
                         if slot.kind == NUMBER), None)
            named = list(rules.get("settled_fields"))
            # A field of the whole document under a key of the spec's own
            # (owner request 2026-11-14, wish 4b) is asked after those the
            # rule names.
            named += [key for key in reader.plan_fields
                      if key not in named and key not in PLAN_FIELDS]
            for name in named:
                field_ = reader.plan_fields.get(name)
                kind, state = plan_field_kind(name, field_)
                if field_ is None and name in PLAN_FIELDS:
                    continue
                if kind == "settings":
                    out.append(FieldItem(
                        name, field_shown_of(field_),
                        [field_.get("sentence") or field_["name"]],
                        settled={**field_, "_kind": "settings"}))
                elif kind == "year":
                    if year is not None:
                        out.append(FieldItem(
                            name, field_shown_of(field_),
                            [field_.get("sentence") or field_["name"]],
                            settled={**field_, "_year": year,
                                     "_state": state}))
                else:
                    parameter = next((p for p in reader.spec.parameters
                                      if p.uri == name), None)
                    if parameter is None:
                        raise Stop(f"settled_fields names {name!r}, which "
                                   f"is neither a field of the whole "
                                   f"document nor a field of the spec")
                    out.append(FieldItem(
                        parameter.uri, None,
                        None, parameter.is_numeric,
                        reader.listed(parameter), parameter,
                        settled={"_field": True}))
            return [{"field_item": item} for item in out]
        if what == "field":
            which = node.get("which", "all")
            out = []
            for parameter in doc.parameters:
                once = bool(getattr(parameter, "once_per_document", False))
                if which == "once" and not once \
                        or which == "pieces" and once:
                    continue
                # A field a step before has given for the document is not
                # asked again (owner decision 2026-12-14: the title).
                if parameter.uri in plan.given:
                    continue
                values = {"parameter": parameter}
                if once:
                    listed = reader.listed(parameter)
                    values["field_item"] = FieldItem(
                        parameter.uri, None,
                        None, parameter.is_numeric, listed, parameter)
                out.append(values)
            return out
        if what == "piece":
            parameter = scope.get("parameter")
            view = set(plan.pieces(parameter.is_numeric))
            chosen = [c for c in doc.pieces_of(parameter.uri) if c in view]
            pieces = chosen
            if node.get("order", "best_first") == "best_first":
                held = set(chosen)
                ranked = doc.order_of.get(parameter.uri) or []
                pieces = [plan.by_key[tuple(key)] for key in ranked
                          if tuple(key) in plan.by_key
                          and plan.by_key[tuple(key)] in held]
                taken = set(pieces)
                pieces += [c for c in chosen if c not in taken]
            if not plan.groups:
                return [{"chunk": chunk} for chunk in pieces]
            # A piece of several passages is asked once, where its first
            # chunk the field reads stands in the order.
            out, asked = [], set()
            for chunk in pieces:
                group = plan.group_of.get(chunk.key)
                if group is None:
                    out.append({"chunk": chunk})
                    continue
                if id(group) in asked:
                    continue
                asked.add(id(group))
                members = [c for c in group if c in view]
                out.append({"chunk": members if len(members) > 1
                            else members[0]})
            return out
        raise Stop(f"each {what} is iterated where it stands")

    def each(self, node: dict, scope: Scope) -> Optional[int]:
        """The items of *node* through its steps: how many its condition
        let through, None where the frame counts its own (values,
        dimensions)."""
        what = node["each"]
        if what == "value":
            return self.each_value(node, scope)
        if what == "coordinate":
            return self.each_coordinate(node, scope)
        jobs = []
        for values in self.items(node, scope):
            child = scope.child(True, **values)
            if self.holds(node.get("when"), child):
                jobs.append((node, child))
        steps = node.get("steps") or []
        inner = steps[0] if len(steps) == 1 and isinstance(steps[0], dict) \
            else None
        if node.get("together") and inner is not None \
                and inner.get("each") and inner.get("together") \
                and not inner.get("off"):
            # One pool: each item of this frame with each of its own; or,
            # where the rule says so, the items of this frame side by side
            # and each one's own items one after the other.
            by_child, pooled = [], []
            with self.step(inner):
                for _node, child in jobs:
                    own = []
                    for values in self.items(inner, child):
                        grand = child.child(True, **values)
                        if self.holds(inner.get("when"), grand):
                            own.append(grand)
                    by_child.append(own)
                    pooled += own

            piece_frame = inner["each"] == "piece"

            def run_inner(grand, **extra) -> None:
                with self.step(inner, **extra):
                    self.run_steps(inner.get("steps") or [], grand)
            # The first pass of a field's pieces reads the find prompt in
            # its standard way, whatever way a second pass asks in.
            first = {"find_again_way": "same"} if piece_frame else {}
            if rules.get("together_pooled"):
                self.reader.each(pooled, lambda g: run_inner(g, **first))
            else:
                self.reader.each(
                    by_child,
                    lambda own: [run_inner(g, **first) for g in own])
            if piece_frame:
                for (_node, child), own in zip(jobs, by_child):
                    pooled += self.find_again(inner, child, own, run_inner)
            self.after_items(inner, pooled, scope)
            self.after_items(node, [child for _n, child in jobs], scope)
            return len(jobs)
        piece_frame = what == "piece"
        first = {"find_again_way": "same"} if piece_frame else {}

        def run_one(child, **extra) -> None:
            with (self.step(node, **first, **extra) if piece_frame
                  else contextlib.nullcontext()):
                self.run_steps(steps, child)
        if node.get("together"):
            self.reader.each([child for _n, child in jobs], run_one)
        else:
            for _node, child in jobs:
                run_one(child)
        done = [child for _n, child in jobs]
        if piece_frame:
            # The pieces of one field: a second pass over them where they
            # found little.
            done += self.find_again(
                node, scope, done,
                lambda grand, **extra: run_one(grand, **extra))
        self.after_items(node, done, scope)
        return len(jobs)

    @staticmethod
    def find_key(claim: dict) -> tuple:
        """Where and what a find is: its passage, line and cell, and its
        words. A value found twice at one place has one key."""
        at = claim.get("at") or {}
        return (tuple(at.get("owner") or ()), at.get("line"), at.get("cell"),
                at.get("last"), str(claim.get("value_raw")
                                    or claim.get("value") or ""))

    def find_again(self, node: dict, scope: Scope, done: list,
                   run: Callable) -> list:
        """A second pass of a field's find step over the same pieces where
        the first found at least one value and fewer than the rule
        `find_again_below` says (owner decision 2026-11-17, from the
        literature on reading a place several times, LangExtract 2025): the
        same requests are asked again, each find holds its own quote, and
        what the second pass finds joins the first's; a value found at the
        same place in both passes is one value. A field that found nothing
        is not asked again, and 0 for the rule asks no second pass.
        *done* are the scopes of the pieces' first pass, *scope* the field's;
        what comes back are the scopes of the second pass, whose finds
        `after_items` keeps with those of the first."""
        with self.step(node):
            below = int(rules.get("find_again_below"))
            way = rules.get("find_again_way")
        found = {self.find_key(claim)
                 for grand in done
                 for got in grand.values.get("finds") or ()
                 for claim in got["claims"]}
        if below <= 0 or not found or len(found) >= below or not done:
            return []
        again = []
        for values in self.items(node, scope):
            grand = scope.child(True, find_pass=2, **values)
            if self.holds(node.get("when"), grand):
                again.append(grand)
        extra = {"find_again_way": way, "same_request_once": False}
        if node.get("together"):
            self.reader.each(again, lambda grand: run(grand, **extra))
        else:
            for grand in again:
                run(grand, **extra)
        added = 0
        for grand in again:
            for got in grand.values.get("finds") or ():
                kept = []
                for claim in got["claims"]:
                    key = self.find_key(claim)
                    if key not in found:
                        found.add(key)
                        kept.append(claim)
                dropped = ({id(c) for c in got["claims"]}
                           - {id(c) for c in kept})
                got["claims"] = kept
                got["elsewhere"] = [c for c in got.get("elsewhere") or ()
                                    if id(c) not in dropped]
                added += len(kept)
        parameter = scope.get("parameter")
        self.reader._traced("second_way", scope.get("doc").plan.document_id,
                            rule="find_again_below",
                            parameter=getattr(parameter, "uri", None),
                            finds=len(found) - added, added=added,
                            requests=len(again), way=way)
        return again

    def after_items(self, node: dict, done: list, scope: Scope) -> None:
        """What a frame does once its items are through: the finds of each
        piece become the reads of their field and passage, a field of the
        document its reads, what the document settles its trace."""
        what = node["each"]
        doc: Doc = scope.get("doc")
        plan = doc.plan
        for child in done:
            if child.values.get("finds"):
                self.reads_of_finds(doc, child.values["finds"])
        if what == "field":
            for child in done:
                item: Optional[FieldItem] = child.values.get("field_item")
                if item is None or item.parameter is None \
                        or item.asked_by is None:
                    continue
                out = self.field_reads(item, child)
                lost = None if item.found else item.lost
                supply = child.values.get("supply")
                if not out and not lost and isinstance(supply, ListSupply) \
                        and any(c.key not in supply.seen
                                for c in plan.pieces(item.numbers)):
                    out.append(Read(Batch(plan.document_id, item.parameter,
                                          [WorkItem(plan.document_id,
                                                    item.parameter,
                                                    self.hole_source(
                                                        plan, item))],
                                          spec=self.reader.spec), [],
                                    uncombed=True))
                if not out and lost:
                    source = self.hole_source(plan, item)
                    out.append(Read(Batch(plan.document_id, item.parameter,
                                          [WorkItem(plan.document_id,
                                                    item.parameter, source)],
                                          spec=self.reader.spec), [],
                                    unread=True, why=lost))
                self.reader._traced(
                    "docfield", plan.document_id, parameter=item.key,
                    values=sum(len(r.claims) for r in out),
                    **({"why": lost} if lost else {}))
                doc.reads.extend(out)
                doc.field_reads.extend(out)
        elif what == "settled":
            self.reader._traced(
                "settled", plan.document_id, settings=len(plan.settings),
                base=[b["year"] for b in plan.bases if b["state"] == "base"],
                target=[b["year"] for b in plan.bases
                        if b["state"] == "target"])

    @staticmethod
    def hole_source(plan: Plan, item: FieldItem) -> Source:
        """The passage the hole of a field read nothing of names (rule
        `hole_passage`)."""
        sources = plan.sources
        where = rules.get("hole_passage")
        if where == "first_asked" and item.first_source is not None:
            return item.first_source
        if where == "last_passage" and sources:
            return sources[-1]
        return sources[0] if sources else Source("section", 0, "")

    def field_reads(self, item: FieldItem, scope: Scope) -> list:
        """The reads of a field of the document: one per passage a value of
        it was found in, made once from what its questions found."""
        if item.reads is not None:
            return item.reads
        doc: Doc = scope.get("doc")
        plan = doc.plan
        reads: dict = {}
        with addressed.asking(Asking(item.asked_by)):
            for got in item.found:
                source = got.source
                owner = (source.owner_kind, source.owner_id)
                got.passage = got.passage or plan.passages.get(owner)
                claim = self.reader.claim(plan, item.parameter, got,
                                          doc.counts)
                if claim is None:
                    continue
                read = reads.get(owner)
                if read is None:
                    read = reads[owner] = Read(Batch(
                        plan.document_id, item.parameter,
                        [WorkItem(plan.document_id, item.parameter,
                                  got.passage.source)],
                        spec=self.reader.spec), [])
                read.claims.append(claim)
        item.reads = list(reads.values())
        return item.reads

    def each_value(self, node: dict, scope: Scope) -> None:
        """Every value of the reads at *scope* (a field's, else the finds of
        the document) through the frame's steps; each read's claims become
        the rows its values came to."""
        doc: Doc = scope.get("doc")
        item: Optional[FieldItem] = scope.get("field_item")
        if item is not None and item.parameter is not None:
            reads = self.field_reads(item, scope)
        elif scope.get("parameter") is not None:
            uri = scope.get("parameter").uri
            reads = [r for r in doc.find_reads
                     if r.batch.parameter.uri == uri]
        else:
            # At the top: every value of the finds, and of the fields of the
            # document no frame inside their field went through; a second
            # frame of values, or a round around one, is a second pass.
            reads = [r for r in doc.field_reads
                     if doc.valued.get(id(r)) != "field"] + doc.find_reads
        inside_field = scope.get("field_item") is not None
        order = node.get("order")
        if (order == "names_first") if order is not None \
                else rules.get("names_first"):
            parts = [[r for r in reads
                      if bool(getattr(r.batch.parameter, "merged", None))
                      == first] for first in (True, False)]
        else:
            parts = [reads]
        steps = node.get("steps") or []
        for part in parts:
            values = []
            for read in part:
                for i, claim in enumerate(read.claims):
                    row = Row(row_label(i), 0, claim)
                    values.append(self.value_scope(scope, read, row))
            values = [v for v in values if self.holds(node.get("when"), v)]
            if node.get("together"):
                self.reader.each(values, lambda v: self.run_steps(steps, v))
            else:
                for v in values:
                    self.run_steps(steps, v)
            per_read: dict = collections.defaultdict(list)
            for v in values:
                per_read[id(v.values["value"].read)].extend(
                    v.values["value"].rows)
            for read in part:
                rows = per_read.get(id(read), [])
                slots = slots_of(self.reader.spec, read.batch.parameter)
                link_ranges(rows, slots)
                read.unanswered = mark_unanswered(rows, slots)
                read.claims = [row.claim for row in rows]
                if inside_field:
                    doc.valued[id(read)] = "field"

    def value_scope(self, scope: Scope, read: Read, row: Row) -> Scope:
        made = {"n": 0}

        def clone(one: Row) -> Row:
            made["n"] += 1
            return Row(f"{one.label}.{made['n']}", one.item_index,
                       copy.deepcopy(one.claim))
        return scope.child(True, value=ValueItem(read, row, [row], clone),
                           parameter=read.batch.parameter)

    def slot_sequence(self, parameter) -> list:
        """A field's coordinates in the order they are asked: the rule
        `coordinate_order` first, then the order of the spec."""
        sequence = in_order(self.reader.spec,
                            slots_of(self.reader.spec, parameter))
        named = {name: i for i, name in
                 enumerate(rules.get("coordinate_order"))}
        if named:
            sequence = sorted(
                (one for one in sequence if one.name in named),
                key=lambda one: named[one.name]) + [
                one for one in sequence if one.name not in named]
        return sequence

    def each_coordinate(self, node: dict, scope: Scope) -> None:
        """Each coordinate of the value, in the order of the spec, for the
        value's row and every row made beside it."""
        value: ValueItem = scope.get("value")
        parameter = value.read.batch.parameter
        before: list = []
        steps = node.get("steps") or []
        for slot in self.slot_sequence(parameter):
            for one in list(value.rows):
                item = CoordItem(value.read, one, slot,
                                 self.reader.spec.coordinates,
                                 list(before), value.clone,
                                 seen_of=scope.get("doc").seen_of)
                child = scope.child(True, coord=item)
                if self.holds(node.get("when"), child):
                    self.run_steps(steps, child)
                value.rows += item.made
            before.append(slot)

    # -- the boxes ------------------------------------------------------------

    def box_settle(self, node: dict, scope: Scope) -> None:
        """What a thing the document settles came to, kept for every
        request after it."""
        item: FieldItem = scope.get("field_item")
        plan = scope.get("doc").plan
        # Threads that settle at once change the plan's lists one after the
        # other, so that none loses the update of another.
        with plan.lock:
            if item.settled.get("_kind") == "settings" \
                    or item.settled.get("_field"):
                lines: list = list(plan.settings)
                for got in item.found:
                    for line, source in got.lines:
                        if all(line is not one for one, _ in lines):
                            lines.append((line, source))
                plan.settings = lines
                return
            year, state = item.settled["_year"], item.settled["_state"]
            for got in item.found:
                numbers = years_in(got.words)
                if rules.get("settled_years_taken") == "first":
                    numbers = numbers[:1]
                for number in numbers:
                    value = int(number)
                    if any(b["state"] == state and b["year"] == value
                           for b in plan.bases):
                        continue
                    plan.bases.append({
                        "state": state, "axis": year.name, "year": value,
                        "quote": got.quote,
                        "source": [got.source.owner_kind,
                                   got.source.owner_id],
                        "index": len(plan.bases)})

    def box_order(self, node: dict, scope: Scope) -> None:
        """The supply of the item: its pieces best first for its sentence,
        the budget of them by kind, those already shown left out."""
        with addressed.asking(Asking(node["id"])):
            self._order(node, scope)

    def _order(self, node: dict, scope: Scope) -> None:
        reader = self.reader
        doc: Doc = scope.get("doc")
        plan = doc.plan
        coord: Optional[CoordItem] = scope.get("coord")
        shares = self.shares_of(node)
        budget = self.number(node, "pieces")
        if coord is not None:
            numbers = coord.read.batch.parameter.is_numeric
            self.locate(coord, plan)
            sentence = coord.sentence if coord.sentence is not None \
                else reader.field_sentence(plan, coord.read, coord.slot)
            # The pieces an earlier order of this coordinate showed stay out
            # of its budget; those beside it and its own stay in, as they
            # always have, and are left out where they are shown.
            pieces = [c for c in plan.pieces(numbers)
                      if c.key not in coord.ordered]

            def ranked() -> list:
                return reader.shown_order(plan, [sentence], pieces, budget,
                                          shares)
            def reordered(left: list) -> list:
                again = coord.sentence if coord.sentence is not None \
                    else sentence
                return reader.rerank_left(plan, [again], left)
            supply = SearchSupply([], ranked, "found", budget, reordered,
                                  sentence, lambda: coord.sentence)
            supply.fetched, coord.fetched = coord.fetched, []
            scope.put("supply", supply)
            return
        item: FieldItem = scope.get("field_item")
        if item.sentences is None:
            item.sentences = list(reader.probes(
                item.parameter, plan.document_id) or ()) \
                or [item.parameter.label]
        pieces = plan.pieces(item.numbers)
        factor = self.number(node, "factor") \
            if item.listed and self.setting(node, "list_factor") else 1
        order = reader.shown_order(plan, list(item.sentences), pieces,
                                   budget * factor, shares)
        if self.setting(node, "rest_after"):
            taken = set(order)
            order += [c for c in reader.search_order(
                plan.document_id, list(item.sentences), pieces)
                if c not in taken]
        scope.put("supply", ListSupply(order))

    def box_beside(self, node: dict, scope: Scope) -> None:
        """The pieces beside the value's own (as many on each side as the
        rule `beside_pieces` says, 0 for none) and, where the box says so
        (`own_piece`), its own piece whole between them: the request at the
        value's place shows only its line and the lines around it (owner
        decision 2026-11-13, point 4). An own piece the rule
        `search_skips_own_piece` left out without showing it is shown here;
        one a request showed whole is not shown again."""
        coord: CoordItem = scope.get("coord")
        plan = scope.get("doc").plan
        self.locate(coord, plan)
        numbers = coord.read.batch.parameter.is_numeric
        own = bool(self.setting(node, "own_piece", "beside")) \
            and coord.chunk is not None \
            and coord.chunk.key not in coord.whole
        first = plan.beside(coord.chunk, numbers, own=own) \
            if coord.chunk is not None else []
        if own:
            coord.seen.discard(coord.chunk.key)
        siblings = self.read_near(coord, plan, first)
        mentioning = self.mention_pieces(coord, plan, first + siblings)
        supply = SearchSupply(first + siblings + mentioning, None, "near")
        if siblings:
            supply.ways.add("sibling_places")
        if mentioning:
            supply.ways.add("mentioning_pieces")
        # What the answer at the value's own place asked to see comes first,
        # before the pieces beside it (owner decision 2026-11-12).
        supply.fetched, coord.fetched = coord.fetched, []
        scope.put("supply", supply)

    @staticmethod
    def read_near(coord: CoordItem, plan: Plan, first: list) -> list:
        """The pieces where the same dimension was read for another value
        of the value's table or section (`Plan.read_near`, owner decision
        2026-11-17: the place that holds the scenario or the year of one
        value of a table is the best first guess for the others), the one
        most of them read it in first, as many as the rule
        `sibling_places` says, those beside it and those shown left out.
        Each value is still asked for itself, with an address of its own."""
        most = int(rules.get("sibling_places"))
        owner = (coord.row.claim.get("at") or {}).get("owner")
        if most <= 0 or not owner:
            return []
        have = {chunk.key for chunk in first} | set(coord.seen or ())
        out: list = []
        for key in plan.read_near(coord.slot.name, tuple(owner)):
            piece = plan.by_key.get(key)
            if piece is None or key in have:
                continue
            have.add(key)
            out.append(piece)
            if len(out) >= most:
                break
        return out

    @staticmethod
    def mention_pieces(coord: CoordItem, plan: Plan, shown: list) -> list:
        """The text pieces that name the value's table or figure by its
        label and number (`Plan.mentioning`, owner decision 2026-11-17, from
        the literature on DocFS), as many as the rule `mentioning_pieces`
        says, those beside the value, among its siblings or seen left out."""
        most = int(rules.get("mentioning_pieces"))
        owner = (coord.row.claim.get("at") or {}).get("owner")
        if most <= 0 or not owner:
            return []
        have = {chunk.key for chunk in shown} | set(coord.seen or ())
        out: list = []
        for key in plan.mentioning(tuple(owner)):
            piece = plan.by_key.get(key)
            if piece is None or key in have:
                continue
            have.add(key)
            out.append(piece)
            if len(out) >= most:
                break
        return out

    @staticmethod
    def locate(coord: CoordItem, plan: Plan) -> None:
        """The piece the value stands in, shown first so that no search
        shows it again."""
        if coord.located:
            return
        coord.located = True
        numbers = coord.read.batch.parameter.is_numeric
        at = coord.row.claim.get("at") or {}
        coord.chunk = plan.chunk_of(tuple(at.get("owner") or ()),
                                    int(at.get("line") or 1), numbers)
        coord.seen = {coord.chunk.key} if coord.chunk is not None \
            and rules.get("search_skips_own_piece") else set()
        if coord.seen_of is not None:
            # The pieces shown for this coordinate in an earlier pass of a
            # round around it are not shown again.
            key = (id(coord.read), coord.row.label, coord.slot.name)
            coord.seen, coord.ordered, coord.whole = coord.seen_of.get(
                key, lambda: (coord.seen, coord.ordered, coord.whole))

    def asking_of(self, node: dict, scope: Scope, steps_after: list
                  ) -> Asking:
        """What a question asks with: its box, the steps after it that
        check its answers (the place of a find, own checks) or are asked
        inside them (a list entry, a name), and where it stands."""
        checks: list = []
        nested: dict = {}
        for after in self.attached_after(steps_after):
            if after.get("off"):
                continue
            target = blocks.target_of(after)
            if target == "keep_find":
                # The question asks it itself (`targets.keep_find`).
                continue
            if target is not None:
                nested.setdefault(target, after)
            elif after.get("box") == "check":
                checks.append((self.setting(after, "name"),
                               self.setting(after, "refuse"),
                               self.setting(after, "sentence"), after["id"]))
        # The checks of the field whose values the question finds, after
        # the flow's (spec: "checks", owner request 2026-11-14, wish 4b);
        # a question about a dimension is not checked by them.
        if rules.step_kind(node) in ("find", "docfield"):
            item = scope.get("field_item")
            parameter = scope.get("parameter")                 or getattr(item, "parameter", None)
            checks += [(check["name"], check["refuse"], check["sentence"],
                        None) for check in getattr(parameter, "checks", ())]
        engine = self

        def refused(got: Found) -> Optional[tuple]:
            for name, condition, sentence, _ident in checks:
                if conditions.holds(condition, engine.facts(scope, got)):
                    return f"check:{name}", sentence
            return None
        return Asking(node["id"], refused if checks else None,
                      self.follow_ups_of(node), scope=scope, nested=nested)

    @staticmethod
    def attached_after(steps_after: list) -> list:
        """The steps right after a question that are applied to its
        answers (`blocks.is_attached`), up to the first that is not."""
        out = []
        for after in steps_after:
            if flow_map.kind_of(after) != "box" \
                    or not blocks.is_attached(after):
                break
            out.append(after)
        return out

    def attached_of(self, node: dict, target: str) -> Optional[dict]:
        """The step after *node*, applied to its answers, that has
        *target* and is on; None where none stands there."""
        return next((after for after in self.attached_after(self.after(node))
                     if not after.get("off")
                     and blocks.target_of(after) == target), None)

    def nested_node(self, target: str) -> dict:
        """The step a question inside an answer is asked as (owner decision
        2026-11-12 evening, plan "modell_fragen", point 7): the one after
        the asking question that has its target, else the first of the
        flow, else its preset."""
        what = addressed.ASKING.get()
        if what is not None and what.nested and target in what.nested:
            return what.nested[target]

        def build() -> dict:
            found = next((n for n, _f in flow_map.on(self.tree)
                          if blocks.target_of(n) == target), None)
            return found or {
                "box": "ask", "preset": blocks.NESTED_PRESETS[target]}

        return self._first_of.get(target, build)

    def own_checks(self, node: dict) -> list:
        """[(name, condition, sentence, id)] of the own checks that stand
        right after *node* and are on."""
        out = []
        for after in self.attached_after(self.after(node)):
            if after.get("off") or after.get("box") != "check":
                continue
            out.append((self.setting(after, "name"),
                        self.setting(after, "refuse"),
                        self.setting(after, "sentence"), after["id"]))
        return out

    def keep_finds(self, scope: Scope, parameter, got: dict) -> None:
        """What a question found in its chunks (*got*: claims, asked,
        failed, lost, the chunks it showed) for the frame of its item,
        which makes the reads of their passages once its items are through
        (`after_items`); at the top of the drawing at once."""
        owner = scope.owner()
        got = {**got, "parameter": parameter}
        if owner.parent is None:
            self.reads_of_finds(scope.get("doc"), [got])
            return
        owner.values.setdefault("finds", []).append(got)

    def reads_of_finds(self, doc, finds: list) -> None:
        """The finds of a question (`keep_finds`) as the reads of their
        field and passage: each value in the read of the passage it stands
        in, the requests and the holes counted at the first chunk."""
        plan = doc.plan
        for got in finds:
            parameter = got["parameter"]
            members = [m for m in got.get("members") or () if m is not None]

            def read_at(owner, source) -> Read:
                key = (parameter.uri, owner)
                with doc.counts.lock:
                    read = doc.by_find.get(key)
                    if read is None:
                        read = doc.by_find[key] = Read(Batch(
                            plan.document_id, parameter,
                            [WorkItem(plan.document_id, parameter,
                                      source)],
                            spec=self.reader.spec), [])
                        doc.find_reads.append(read)
                return read
            by_owner = {member.owner: member for member in members}
            first = read_at(members[0].owner, members[0].passage.source) \
                if members else None
            if first is not None:
                first.asked += got.get("asked", 0)
            # Found in another passage of the document, which is its place
            # (`addressed.Found.elsewhere`, owner decision 2026-11-12).
            elsewhere = {id(claim) for claim in got.get("elsewhere", ())}
            for claim in got["claims"]:
                owner = tuple((claim.get("at") or {}).get("owner") or ())
                passage = plan.passages.get(owner)
                if (id(claim) in elsewhere or first is None) \
                        and passage is not None and owner not in by_owner:
                    read_at(owner, passage.source).claims.append(claim)
                    continue
                if first is None:
                    continue
                member = by_owner.get(owner, members[0])
                read_at(member.owner, member.passage.source).claims \
                    .append(claim)
            if first is not None:
                first.lost.extend(got.get("lost") or ())
                for why, n in (got.get("failed") or {}).items():
                    first.failed[why] = first.failed.get(why, 0) + n

    def follow_ups_of(self, node: dict) -> Optional[int]:
        """The box's own number of follow-ups, None for the flow's."""
        kind = blocks.LIBRARY[node["box"]]
        if any(s.key == "follow_ups" for s in kind.settings):
            return self.number(node, "follow_ups")
        return None

    def after(self, node: dict) -> list:
        """The steps after *node* in its list of steps."""
        return self._after.get(node["id"], [])

    @property
    def _after(self) -> dict:
        return self._after_of.get()

    def _make_after(self) -> dict:
        cached: dict = {}
        for parent, _frames in flow_map.walk(self.tree):
            for _label, steps in flow_map.children(parent):
                for i, one in enumerate(steps):
                    if isinstance(one, dict):
                        cached[one.get("id")] = steps[i + 1:]
        for i, one in enumerate(self.tree):
            if isinstance(one, dict):
                cached[one.get("id")] = self.tree[i + 1:]
        return cached

    # -- the boxes of a coordinate --------------------------------------------

    # -- the check of a value once read --------------------------------------

    def box_check_value(self, node: dict, scope: Scope) -> None:
        """Each row of the value, once its dimensions are decided, held
        against the text around its quotes (`reader.checking.check`). A
        dimension that does not hold is asked again at once with the reason,
        through the steps of the value's coordinate frame, and checked once
        more; where it does not hold again it is unbacked. A value that does
        not hold is read a second time over its passage and section, and is
        refused as unbacked where that reading does not agree. Without a
        checking the run gave its reader, nothing is asked."""
        checking = getattr(self.reader, "checking", None)
        value: ValueItem = scope.get("value")
        parameter = value.read.batch.parameter
        if checking is None or parameter is None:
            return
        coordinate = self.sibling_frame(node, "coordinate")
        for row in list(value.rows):
            if row.claim.get("_why"):
                continue
            self.check_row(checking, scope, value, row, parameter,
                           coordinate)

    def sibling_frame(self, node: dict, each: str) -> Optional[dict]:
        """The frame of kind *each* beside *node* in the frame it stands in."""
        for frame, _frames in flow_map.walk(self.tree):
            for _label, steps in flow_map.children(frame):
                if any(step is node for step in steps):
                    return next((step for step in steps
                                 if isinstance(step, dict)
                                 and step.get("each") == each), None)
        return None

    def check_row(self, checking, scope: Scope, value: ValueItem, row: Row,
                  parameter, coordinate: Optional[dict]) -> None:
        from . import passboxes
        from .trust import REVIEW_AGREE
        claim = row.claim
        source = value.read.batch.items[row.item_index].source
        own = (source.owner_kind, source.owner_id)

        def seen() -> dict:
            # The row as the check and the second reading read a stored one:
            # its own passage is where the harvest found it.
            return {**claim, "provenance": {
                "document_id": value.read.batch.document_id,
                "owner_kind": own[0], "owner_id": own[1]}}

        def verdicts_of(slots: list) -> Optional[dict]:
            view = seen()
            pairs = [own] + [tuple(claim[f"{s.name}_source"]) for s in slots
                             if isinstance(claim.get(f"{s.name}_source"),
                                           (list, tuple))]
            shown = checking.owner_sources(
                [p for p in dict.fromkeys(pairs) if p != own])
            shown[own] = source
            return checking.check(view, parameter, slots, shown)

        def read_slots() -> list:
            return [slot for slot in fields.asked_slots(parameter)
                    if claim.get(f"{slot.name}_state") == fields.READ]

        # The conditions of the ontology the value breaks among the values
        # read so far (owner decision 2026-11-17): it is read a second time
        # and marked, and nothing is taken away for it.
        plan = getattr(scope.get("doc"), "plan", None)
        broken = Engine.conditions(plan, parameter, claim) \
            if plan is not None else []
        if broken:
            flags = claim.setdefault("flags", [])
            for name in broken:
                if f"condition:{name}" not in flags:
                    flags.append(f"condition:{name}")
            view = seen()
            reread = checking.review_sources(view) or []
            if reread:
                checking.review(view, parameter, reread)
                for flag in view.get("flags") or ():
                    if flag not in flags:
                        flags.append(flag)
        verdicts = verdicts_of(read_slots())
        if verdicts is None:
            return
        failing = [slot for slot in read_slots()
                   if not verdicts[slot.name][0]]
        keys = []
        for slot in failing:
            key = passboxes.not_held_key(claim, slot.name)
            passboxes.NOT_HELD[key] = {
                "answer": claim.get(slot.name),
                "quote": claim.get(f"{slot.name}_quote"),
                "why": verdicts[slot.name][1]}
            keys.append(key)
            claim[f"{slot.name}_state"] = fields.UNBACKED
            flags = claim.setdefault("flags", [])
            if f"node_check:{slot.name}" not in flags:
                flags.append(f"node_check:{slot.name}")
        try:
            if failing and coordinate is not None:
                names = {slot.name for slot in failing}
                for slot in self.slot_sequence(parameter):
                    if slot.name not in names:
                        continue
                    item = CoordItem(value.read, row, slot,
                                     self.reader.spec.coordinates, [],
                                     value.clone,
                                     seen_of=scope.get("doc").seen_of)
                    self.run_steps(coordinate.get("steps") or [],
                                   scope.child(True, coord=item))
                    value.rows += item.made
                again = [slot for slot in failing
                         if claim.get(f"{slot.name}_state") == fields.READ]
                second = verdicts_of(again) if again else {}
                for slot in again:
                    if second is not None and not second[slot.name][0]:
                        claim[f"{slot.name}_state"] = fields.UNBACKED
        finally:
            for key in keys:
                passboxes.NOT_HELD.pop(key, None)
        if verdicts["value"][0]:
            return
        view = seen()
        reread = checking.review_sources(view) or []
        flag = (checking.review(view, parameter, reread) if reread else "")
        if flag and flag != REVIEW_AGREE:
            claim["_why"] = fields.UNBACKED

    @staticmethod
    def conditions(plan: Plan, parameter, claim: dict) -> list:
        """The conditions of the ontology a value read breaks (owner
        decision 2026-11-17, from the literature on correcting extracted
        facts: what breaks a condition of the ontology is read again):
        "over_bound", above the most the rule `value_bounds` gives its
        field, such as a share above 100 %; "part_over_whole", a part
        greater than its whole among the values of the document read so
        far, the whole being the value with the same entries but the one
        the rule `part_of_whole` names on one axis, such as a carrier's
        number above the total of all carriers. Compared in the field's own
        unit (`value_target`) and on the closed lists and numbers of the
        field alone, not on its free words. The value is noted for the
        values read after it."""
        target = claim.get("value_target")
        broken: list = []
        if not isinstance(target, (int, float)) or isinstance(target, bool):
            return broken
        uri = getattr(parameter, "uri", None)
        for bound in rules.get("value_bounds") or ():
            if bound.get("parameter") == uri \
                    and target > float(bound.get("at_most")):
                broken.append("over_bound")
                break
        wholes = rules.get("part_of_whole") or {}
        slots = [slot for slot in fields.axis_slots(parameter)
                 if slot.kind != fields.TEXT]
        mine = {slot.name: claim.get(slot.name) for slot in slots}
        with plan.lock:
            earlier = list(plan.values_read.get(uri, ()))
            plan.values_read.setdefault(uri, []).append(
                (mine, float(target)))
        for axis, whole in wholes.items():
            if axis not in mine or mine[axis] is None:
                continue
            rest = {name: value for name, value in mine.items()
                    if name != axis}
            for other, other_target in earlier:
                if other.get(axis) is None or other.get(axis) == mine[axis] \
                        or {name: value for name, value in other.items()
                            if name != axis} != rest:
                    continue
                if (mine[axis] != whole and other[axis] == whole
                        and target > other_target) \
                        or (mine[axis] == whole and other[axis] != whole
                            and other_target > target):
                    broken.append("part_over_whole")
                    break
            if "part_over_whole" in broken:
                break
        return broken

    def box_state(self, node: dict, scope: Scope) -> None:
        coord: CoordItem = scope.get("coord")
        plan = scope.get("doc").plan
        key = f"{coord.slot.name}_state"
        mode = self.setting(node, "mode")
        if mode == "out_of_slice":
            coord.row.claim.setdefault(key, state_for("out_of_slice"))
        elif mode == "unstated":
            coord.row.claim[key] = state_for(combed(plan))
        elif mode == "unanswered":
            # A request about it got no answer in the expected form (owner
            # decision 2026-11-13, point 1).
            coord.row.claim[key] = state_for("no_answer")
        else:
            self.locate(coord, plan)
            numbers = coord.read.batch.parameter.is_numeric
            rest = any(c.key not in coord.seen
                       for c in plan.pieces(numbers))
            coord.row.claim[key] = state_for(
                "exhausted" if rest else combed(plan))

    # -- the general steps (`general`, owner decision 2026-11-12) ------------

    def box_ask(self, node: dict, scope: Scope) -> None:
        general.ask_step(self, node, scope)

    def box_retrieve(self, node: dict, scope: Scope) -> None:
        general.retrieve_step(self, node, scope)

    def box_rerank(self, node: dict, scope: Scope) -> None:
        general.rerank_step(self, node, scope)

    def box_set(self, node: dict, scope: Scope) -> None:
        general.set_step(self, node, scope)

    def box_filter(self, node: dict, scope: Scope) -> None:
        general.filter_step(self, node, scope)

    def box_merge(self, node: dict, scope: Scope) -> None:
        general.merge_step(self, node, scope)

    def box_python(self, node: dict, scope: Scope) -> None:
        general.python_step(self, node, scope)

    def step_of(self, kind: str):
        """The values of the top box of *kind* (one of `AFTER`), for
        the run that does it outside the engine (`runner`); no values where
        the drawing has none."""
        node = next((n for n in self.tree if isinstance(n, dict)
                     and "box" in n and rules.step_kind(n) == kind), None)
        return self.step(node) if node is not None \
            else contextlib.nullcontext()

    # Boxes the run does elsewhere: the preparation (`plan`, `prepare`) and
    # writing and computing (`runner`).
    def box_document(self, node, scope):
        return None

    box_split = box_lists = box_write = box_compute = box_catalogue = \
        box_document


def compute_on(profile=None) -> bool:
    """Is the calculation after the reading on in the drawing of
    *profile*?"""
    return flow_map.compute_on(flow_map.tree_of(profile))


