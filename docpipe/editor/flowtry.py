"""
flowtry.py: A drawing of the flow tried on one document with made-up
answers: what each box would ask, nothing sent (owner decisions 2026-11-10
evening, section 12 of the plan).

"Try" reads a document as a run reads it, by the drawing on the page
(`extraction.engine`), with every request built in full, as it would go out
(its prompt, the parts of it the payload carries, its message), and kept
instead of sent. The answer comes from here, in one of two ways:

- "nothing": a find, and the question of a field the document has once,
  names the first number its piece prints where the field is a number
  (nothing where the piece prints none), else the piece's first word, so
  that there are values; every other answer is the empty answer of its
  request's own form (0, an empty list, an empty text, "no"): each
  coordinate goes through its whole search. It shows how far rounds and searches go at
  most. (Were the finds empty too, there would be no value to search for.)
- "first_line": every answer names the first line the request showed (its
  first number where it prints one, else its first word). It shows the
  shortest way.

Every way the run asks stands here (`addressed.Asks`): a request with
the prompt of its kind, a follow-up, a request with a step's own prompt
(its {{key}} inputs written into it as the run writes them), the writing out
of a figure; and the sentence a field's chunks are ordered by is asked from
the inputs of the step that writes it, as the run asks it
(`runner.make_seek_probes`). No embedder and no reranker are asked either:
a search orders the pieces in the document's order, which a run never does
instead of a search (owner decision 2026-11-09); the page says so. A figure
is written out only where its picture can be read, as in a run. The
document is one of the corpus database (its passages, some pages of them
where asked) or, without one, a plan made up from the examples of the
profile's spec.

The steps the run does once a document is read (`flow.ENDS`: the
calculation, the catalogue, the choices) are tried too, on the rows the
reading just made up, with the same stand-in answers (`end_steps`): each is
built by the run's own function, with the model's client and the catalogue's
look-ups put in the stand-in's place, and what it could not try is named with
why. The writing is never tried.

What comes back: per box the requests it asked and the first one in full,
the states the coordinates of the values ended in, the pieces the document
was cut into, and per kind of request the fields a request carried that its
instruction does not name (`thread.unnamed`, owner request 2026-11-19), which
the profile check refuses.

Author: Felix Vossel
"""
from __future__ import annotations

import collections
import dataclasses
import inspect
import json
import re
import threading
from types import SimpleNamespace
from typing import Optional

from docpipe import prompts as prompt_files
from ..extraction import addressed
from ..extraction import blocks
from ..extraction import flow as flow_map
from ..extraction import general
from ..extraction import runner
from ..extraction import surveyed
from ..extraction import thread as thread_map
from ..extraction.pipeline import DocumentReport, Source

MODES = ("nothing", "first_line")
# A number as a line prints it: separators only between digits, so that
# the sentence's full stop or comma after it is not part of its words.
NUMBER = re.compile(r"-?\d+(?:[.,]\d+)*")
WORD = re.compile(r"[^\W\d_]{3,}")
ORDER_SAID = ("A dry run has no embedding model and no reranker. A search "
              "in it therefore shows the chunks in the order of the "
              "document, which a real run never does; a real run orders "
              "them by how well they fit the search sentence.")


class Refused(ValueError):
    """What cannot be tried, said."""


def example_sources(spec) -> list:
    """A plan made up from the examples of *spec*: a title page and one
    section per field's example."""
    meta = {"document_id": 0, "page": 1, "section_title": "Example"}
    out = [Source("section", 1, "Example plan, made up from the examples "
                                "of the spec.", dict(meta))]
    for i, parameter in enumerate(spec.parameters, start=2):
        example = getattr(parameter, "example", None) or {}
        text = example.get("source") if isinstance(example, dict) else None
        if not isinstance(text, str) or not text.strip():
            continue
        out.append(Source("section", i, text.replace("<<", "").replace(
            ">>", ""), {**meta, "page": 1 + i // 3,
                        "section_title": parameter.label}))
    return out


def _shown(payload: dict) -> list:
    """(address, text) of every line a payload shows, in order."""
    out = []

    def take(lines):
        for line in lines or ():
            if isinstance(line, str) and " " in line:
                address, _, text = line.partition(" ")
                out.append((address, text))
    if isinstance(payload.get("passage"), dict):
        take(payload["passage"].get("lines"))
    for block in (payload.get("passages") or {}).values():
        if isinstance(block, dict):
            take(block.get("lines"))
    for key in ("title_page", "headings", "settings"):
        if isinstance(payload.get(key), list):
            take(payload[key])
    return out


def _first(payload: dict, numbers: bool = False) -> tuple:
    """(address, words, text) of the first line a payload shows, its first
    word; where *numbers*, of the first line that prints a number, that
    number, and none where no line prints one."""
    lines = _shown(payload)
    if not lines:
        return None, None, None
    address, text = lines[0]
    if numbers:
        for one_address, one_text in lines:
            got = NUMBER.search(one_text)
            if got:
                return one_address, got.group(0), one_text
        return None, None, None
    got = WORD.search(text) or NUMBER.search(text)
    return address, got.group(0) if got else text.split()[0], text


def _schema(shape) -> dict:
    """The JSON schema of a request's answer form."""
    if not isinstance(shape, dict):
        return {}
    inner = shape.get("json_schema")
    if isinstance(inner, dict) and isinstance(inner.get("schema"), dict):
        return inner["schema"]
    return shape


def empty(schema: dict):
    """The answer of the form *schema* that names nothing: every key the
    form requires, each empty: an empty list, 0 for a number or an address,
    an empty text, the last of a choice of words (a check's "no"), the
    first of several forms."""
    if "anyOf" in schema:
        return empty(schema["anyOf"][0] if schema["anyOf"] else {})
    if "enum" in schema:
        return schema["enum"][-1] if schema["enum"] else None
    kinds = schema.get("type")
    kinds = kinds if isinstance(kinds, list) else [kinds]
    if "object" in kinds:
        properties = schema.get("properties") or {}
        return {key: empty(properties.get(key) or {})
                for key in schema.get("required") or ()}
    if "array" in kinds:
        return []
    if "integer" in kinds or "number" in kinds:
        return 0
    if "string" in kinds:
        return ""
    return None


def answer(kind: str, payload: dict, shape: dict, mode: str,
           numeric: bool = False):
    """The made-up answer of one request, in the request's own form; a find
    of a *numeric* field names a number."""
    schema = _schema(shape)
    text = json.dumps(schema)
    several = '"found"' in text and kind in ("coord", "search")
    finds = kind in ("find", "docfield")
    if kind == "names":
        # A name is an entry of the list its request shows: the fixed entry
        # of a name not on the list yet, or the one of words that name none
        # where the dry run finds nothing; whichever of them the list has.
        fixed = addressed.fixed_numbers(payload.get("list"))
        order = (addressed.NONE, addressed.NEW) if mode == "nothing" \
            else (addressed.NEW, addressed.NONE)
        number = fixed.get(order[0]) or fixed.get(order[1]) or 1
        return {"entry": [number] if '"array"' in text else number}
    if mode == "nothing" and not finds:
        return empty(schema)
    at, words, line = _first(payload, finds and numeric)
    if at is None:
        return empty(schema)
    one = {"at": at, "words": words}
    if kind in ("find", "docfield"):
        return {"found": [{"entry": 1, **one} if '"entry"' in text
                          else one]}
    if kind in ("coord", "search"):
        if '"entry"' in text:
            return {"entry": 1, **one}
        return {"found": [one]} if several else one
    if kind == "list":
        return {"entry": [1] if '"array"' in text else 1,
                **(one if '"at"' in text else {})}
    if kind == "check":
        return {"about": "yes"}
    if kind == "work":
        return {"found": [], "own": one}
    if kind == "phrase":
        return {"phrase": line}
    return filled(schema, one, line)


def filled(schema: dict, one: dict, line: str):
    """The answer of the form *schema* (a form of a step's own) that names
    the first shown line *one* (its address and words, the whole *line*):
    every key the form requires, the address and the words where it asks
    for them, the line where it asks for a sentence, each other text the
    words, each other key empty."""
    out = empty(schema)
    if not isinstance(out, dict):
        return out
    properties = schema.get("properties") or {}
    for key in out:
        kinds = (properties.get(key) or {}).get("type")
        if key in one:
            out[key] = one[key]
        elif key == "found":
            out[key] = [one]
        elif key == "phrase":
            out[key] = line
        elif kinds == "string":
            out[key] = one["words"]
    return out


class Recorder:
    """The requests of a try: each built in full, kept by the box that
    asked it, answered from here."""

    def __init__(self, profile, mode: str, numeric=frozenset()):
        self.profile = profile
        self.mode = mode
        # the names of the fields whose values are numbers (the spec's)
        self.numeric = frozenset(numeric)
        self.parts: dict = {}
        self.own_parts: dict = {}
        self.by_box: dict = collections.OrderedDict()
        self.kinds: collections.Counter = collections.Counter()
        # {kind: Counter(field: requests)}: the fields a request carried
        # that its instruction does not name (`thread.unnamed`).
        self.unnamed: dict = collections.defaultdict(collections.Counter)
        # a request of the calculation is made on threads of its own
        self._lock = threading.Lock()

    def _entry(self, box: str) -> dict:
        return self.by_box.setdefault(box, {
            "requests": 0, "kinds": collections.Counter(), "first": None,
            "unnamed": collections.Counter()})

    def touch(self, box: str) -> None:
        """*box* is tried, whether it asks anything or not: it shows its
        count of none."""
        with self._lock:
            self._entry(box)

    def keep_text(self, kind: str, system: str, message: str,
                  box: Optional[str] = None) -> None:
        """One request of a step that sends its text itself (the
        calculation, the catalogue's look-up), kept as it is: no prompt of
        its kind to build it from."""
        box = addressed.asking_box() or box or "(no box)"
        with self._lock:
            entry = self._entry(box)
            entry["requests"] += 1
            entry["kinds"][kind] += 1
            self.kinds[kind] += 1
            if entry["first"] is None:
                entry["first"] = {"kind": kind, "system": system,
                                  "message": message}

    def _parts(self, kind: str):
        if kind not in self.parts:
            try:
                self.parts[kind] = thread_map.cut(prompt_files.load(
                    addressed.PROMPT_IDS[kind], self.profile))
            except (FileNotFoundError, LookupError):
                self.parts[kind] = None
        return self.parts[kind]

    def _parts_of(self, prompt):
        """The parts of a step's own prompt (a prompt file of the profile,
        or a text of the step's own), as the run cuts it
        (`runner.own_prompt`)."""
        key = json.dumps(prompt, sort_keys=True, ensure_ascii=False)
        if key not in self.own_parts:
            try:
                self.own_parts[key] = thread_map.cut(
                    runner.own_prompt(prompt, self.profile))
            except (FileNotFoundError, LookupError):
                self.own_parts[key] = None
        return self.own_parts[key]

    def keep(self, kind: str, payload: dict, shape, example,
             follows: Optional[str] = None, prompt=None,
             box: Optional[str] = None) -> None:
        """One request kept by the step that asks it; the first of a step
        kept in full, as it goes out: its prompt told what its message
        carries, a step's own prompt (*prompt*) with its {{key}} inputs
        written into it, the message without what goes beside it (a
        figure's picture, the questions asked before)."""
        box = addressed.asking_box() or box or "(no box)"
        entry = self._entry(box)
        entry["requests"] += 1
        entry["kinds"][follows and "follow" or kind] += 1
        self.kinds[kind] += 1
        parts = self._parts_of(prompt) if prompt is not None \
            else self._parts(follows or kind)
        if parts is not None and not follows:
            # Every request, not only the first: what it carries that its
            # instruction does not name (a follow-up without the words for
            # a field it carries fails on its own, `thread.Parts.words`).
            for key in self.unnamed_of(parts, payload, shape, prompt):
                entry["unnamed"][key] += 1
                self.unnamed[kind][key] += 1
        if entry["first"] is not None:
            return
        sent = {key: value for key, value in payload.items()
                if key not in runner.NOT_FIELDS}
        system = ""
        if parts is not None:
            built = runner.request_prompt(parts, sent, shape)
            if prompt is not None:
                text, sent = general.in_prompt(built.text, sent)
                built = dataclasses.replace(built, text=text)
            # A request without an example reply (a field's sentence) goes
            # out as its prompt is written (`runner.document_anchor`).
            system = built.text if example is None \
                else runner.system_text(built, example)
        if parts is not None:
            # Where the rule `example_place` says "message" the example
            # stands in the message, as the run sends it.
            sent = {**sent, **runner.example_keys(built, example)}
        entry["first"] = {
            "kind": kind if not follows else f"follow of {follows}",
            "system": system,
            "message": json.dumps(runner.first_shown(sent),
                                  ensure_ascii=False, indent=1)}

    @staticmethod
    def unnamed_of(parts, payload: dict, shape, prompt=None) -> list:
        """The fields a request of *payload* and reply form *shape* carries
        that its instruction does not name (`thread.unnamed`); a field a
        step's own prompt (*prompt*) holds in a place of its own
        ({{key}}, {{key.field}}) is named there."""
        sent = {key: value for key, value in payload.items()
                if key not in runner.NOT_FIELDS}
        if prompt is not None:
            _text, sent = general.in_prompt(parts.common, sent)
        raw = parts.common + "".join(part.text for part in parts.parts)
        return [key for key in thread_map.unnamed(
                    parts, runner.carried_fields(sent, shape))
                if "{{" + key not in raw]

    def asker(self, kind: str):
        def ask(payload, document_id, /, *, shape, example, **noted):
            self.keep(kind, payload, shape, example)
            return answer(kind, payload, shape, self.mode,
                          self.numeric_field(payload))
        return ask

    def numeric_field(self, payload) -> bool:
        field = payload.get("field") if isinstance(payload, dict) else None
        return isinstance(field, dict) and field.get("name") in self.numeric

    def follow(self, kind, payload, document_id, /, *, shape, example,
               **noted):
        self.keep("follow", payload, shape, example, follows=kind)
        return answer(kind, payload, shape, self.mode,
                      self.numeric_field(payload))

    def own(self, prompt, payload, document_id, /, *, shape, example,
            follow=False, kind=None, **noted):
        """A request with a step's own prompt (*prompt*: a prompt file of
        the profile or a text of the step's own), under the name of its
        kind (`own` for a step of the page's own), as the run asks it
        (`runner.make_asks`: general_ask)."""
        kind = kind or "own"
        # a step that asks apart from the reading (a choice) names itself
        box = noted.get("step")
        if follow:
            self.keep("follow", payload, shape, example, follows=kind,
                      prompt=prompt, box=box)
        else:
            self.keep(kind, payload, shape, example, prompt=prompt, box=box)
        return answer(kind, payload, shape, self.mode,
                      self.numeric_field(payload))

    def asks(self) -> addressed.Asks:
        """Every way the run asks (`addressed.Asks`), taken from the list
        of them, so that none is left out: a follow-up, a request with a
        step's own prompt, and each request of a kind, None where the
        profile writes no prompt for one it may leave out, as in the run
        (`runner.make_asks`)."""
        ways = {}
        for way in dataclasses.fields(addressed.Asks):
            if way.name == "follow":
                ways[way.name] = self.follow
            elif way.name == "own":
                ways[way.name] = self.own
            elif way.default is dataclasses.MISSING \
                    or self._parts(way.name) is not None:
                ways[way.name] = self.asker(way.name)
            else:
                ways[way.name] = None
        return addressed.Asks(**ways)


def in_order(document_id, sentences, chunks) -> list:
    return list(chunks)


def sentence_writer(tree: list, recorder: Recorder):
    """write(parameter, context) for `runner.make_seek_probes`: the request
    of a field's sentence built from the inputs of the step of *tree* that
    orders the chunks by it (its preset where the drawing has none,
    `runner.sentence_step`) and asked with its prompt, kept, and no
    sentence written: a dry run orders the chunks as the document has
    them."""
    step = next((node for node, _frames in flow_map.walk(tree)
                 if blocks.target_of(node) == "chunk_order"), None) \
        or {"id": "sentences", "box": "ask", "preset": "sentences"}
    prompt = general.parts_of(step)["prompt"]
    own = None if prompt == runner.PHRASE_PROMPT_ID else prompt

    def write(parameter, context):
        recorder.keep("phrase", runner.phrase_payload(parameter, context,
                                                      step),
                      None, None, prompt=own)
        return []
    return write


# Why a step after the reading was not tried, for the page to word.
NOTHING_TO_DO = "profile"       # the profile has nothing of this kind to do
LOOKS_UP = "lookup"             # its look-up cannot be held back
WRITES = "writes"               # it writes files, which a dry run never does
FAILED = "failed"               # it stopped on an error of its own
LOOKUP_HOOKS = ("fetch", "fetch_doi")


class StandIn:
    """The model's client of the calculation in a dry run: it keeps each
    request it is given as it would go out and answers that the number is
    none, so that the question ends there. It is the client alone that is
    put in the place of the server's; the request is built as the run
    builds it."""

    def __init__(self, recorder: "Recorder"):
        self.recorder = recorder
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        messages = kwargs.get("messages") or []
        system = str(messages[0].get("content", "")) if messages else ""
        first = next((str(one.get("content", "")) for one in messages[1:]
                      if one.get("role") == "user"), "")
        self.recorder.keep_text("compute", system, first)
        said = SimpleNamespace(content=json.dumps({"value": None}))
        return SimpleNamespace(
            choices=[SimpleNamespace(message=said, finish_reason="stop")],
            usage=None)


def end_steps(profile, spec, tree: list, reader, recorder: Recorder,
              sources: list, reads: list, document_id: int,
              db_path=None) -> dict:
    """The steps the run does once a document is read (`flow.ENDS`: the
    calculation, the catalogue, the choices), tried on the rows *reads*
    made up, with the same stand-in answers and nothing sent: each as the
    run builds it (`runner.make_computer`, `make_completer`,
    `make_chooser`), only that the model's client is the stand-in's and the
    catalogue's look-ups are kept and find nothing. {"tried": [step ids],
    "not_tried": [{"id", "why"}], "rows": the rows they were tried on}.
    A step the run does something at and that could not be tried is named
    with the reason."""
    from .. import rules
    taken = surveyed.taken_of(document_id, spec, reads)
    report = DocumentReport(document_id=document_id)
    runner.fold_answers(taken.answered, report, locate=None, spec=spec)
    top = [node for node in tree if isinstance(node, dict)
           and "box" in node and not node.get("off")]

    def ids_of(kind: str) -> list:
        return [str(node.get("id")) for node in top
                if rules.step_kind(node) == kind]
    tried: list = []
    not_tried: list = []

    def cannot(ids: list, why: str, detail: Optional[str] = None) -> None:
        not_tried.extend({"id": ident, "why": why,
                          **({"detail": detail} if detail else {})}
                         for ident in ids)

    def attempt(ids: list, go) -> None:
        """*go()* with each of *ids* counted as tried, or named as not
        tried where it stops on an error."""
        for ident in ids:
            recorder.touch(ident)
        try:
            go()
        except Exception as exc:             # the try goes on to the rest
            cannot(ids, FAILED, f"{type(exc).__name__}: {str(exc)[:200]}")
        else:
            tried.extend(ids)

    ids = ids_of("compute")
    if ids:
        computer = runner.make_computer(
            profile, lambda _document_id: list(sources), None, None,
            client=StandIn(recorder), sandbox=True, tree=tree)
        if computer is None:
            cannot(ids, NOTHING_TO_DO)
        else:
            def compute() -> None:
                with reader.engine.step_of("compute"):
                    computer(taken.answered, report, locate=None, spec=spec,
                             stop=None)
            attempt(ids, compute)

    ids = ids_of("catalogue")
    if ids:
        complete = profile.component("completion", "complete")
        if complete is None:
            cannot(ids, NOTHING_TO_DO)
        elif not set(LOOKUP_HOOKS) <= set(
                inspect.signature(complete).parameters):
            # a look-up this cannot hold back is not made
            cannot(ids, LOOKS_UP)
        else:
            def look(how: str):
                def found(key, *_more, **_how):
                    recorder.keep_text("catalogue", "", json.dumps(
                        {"look_up_by": how, "key": key},
                        ensure_ascii=False), box=ids[0])
                    return None
                return found
            completer = runner.make_completer(
                profile, db_path, {"fetch": look("title"),
                                   "fetch_doi": look("doi")}, tree)
            if completer is None:
                cannot(ids, NOTHING_TO_DO)
            else:
                def complete_it() -> None:
                    with reader.engine.step_of("catalogue"):
                        with addressed.asking(addressed.Asking(ids[0])):
                            completer(report, spec)
                attempt(ids, complete_it)

    ids = ids_of("choose")
    if ids:
        chooser = runner.make_chooser(profile, tree)
        asking = ([str(node.get("id")) for node, _questions
                   in runner.choose_steps(profile, tree)]
                  if chooser is not None else [])
        cannot([ident for ident in ids if ident not in asking],
               NOTHING_TO_DO)
        if asking:
            attempt(asking, lambda: chooser(report, spec, reader))

    cannot(ids_of("write"), WRITES)
    return {"tried": tried, "not_tried": not_tried,
            "rows": len(report.tuples)}


def run(profile, spec, tree: list, numbers, sources: list,
        mode: str = "nothing", context: Optional[dict] = None,
        db_path=None) -> dict:
    """What the drawing *tree* asks of the document *sources* with the
    made-up answers of *mode*, nothing sent (see the module's head);
    *context* is what the document says of itself (the profile's
    `document_context`), which a field's sentence request shows; *db_path*
    the corpus database the document is of, which the catalogue's step
    looks its index up in."""
    if mode not in MODES:
        raise Refused(f"mode is one of {', '.join(MODES)}, not {mode!r}")
    from .. import rules
    said = flow_map.problems(tree, flow_map.known_rules(profile), profile)
    if said:
        raise Refused("the drawing cannot run: " + "; ".join(
            (f"{p['id']}: " if p["id"] else "") + p["message"]
            for p in said[:3]))
    if not sources:
        raise Refused("the document has no passages to read")
    recorder = Recorder(profile, mode, (
        parameter.label for parameter in spec.parameters
        if getattr(parameter, "is_numeric", False)))

    seek = runner.make_seek_probes(
        lambda document_id: dict(context or {}),
        write=sentence_writer(tree, recorder))
    def looked_up(doi):
        # A look-up of a step that reads before the catalogue's, kept at
        # that step and never made: it finds nothing.
        recorder.keep_text("catalogue", "", json.dumps(
            {"look_up_by": "doi", "key": doi}, ensure_ascii=False))
        return None
    reader = addressed.Reader(
        spec, recorder.asks(), in_order, probes=seek,
        known=runner.row_context,
        plan_fields=spec.plan_fields, works=spec.works,
        frame_slots=runner.frame_slots_of(spec), numbers=numbers,
        flow=tree, catalogue=looked_up)
    engine = reader.engine
    document_id = sources[0].provenance.get("document_id", 0) \
        if sources[0].provenance else 0

    def transcripts(document_id, figures, each, ask=None, **_how):
        # Each figure written out by the step that does it, its request
        # kept; the plan reads the figures as the document gives them.
        asked = 0
        for figure in figures if ask is not None else ():
            if ask(figure, document_id) is not None:
                asked += 1
        return {}, asked
    plan, counts = engine.plan(document_id, sources, transcripts, None,
                               numbers)
    orders = addressed.Orders(in_order, seek, None)
    reads = engine.read(plan, list(spec.parameters), None, counts, None,
                        lambda located: orders(plan, located,
                                               plan.cut.key()))
    states: dict = collections.defaultdict(collections.Counter)
    values = 0
    for read in reads:
        for claim in read.claims:
            values += 1
            for key, value in claim.items():
                if key.endswith("_state"):
                    states[key[:-6]][value] += 1
    # what the run does once the document is read, on the rows just made up
    ended = end_steps(profile, spec, tree, reader, recorder, sources, reads,
                      document_id, db_path)
    return {"mode": mode, "said": ORDER_SAID, "ends": ended,
            "requests": sum(e["requests"] for e in recorder.by_box.values()),
            "boxes": {box: {"requests": e["requests"],
                            "kinds": dict(e["kinds"]), "first": e["first"],
                            "unnamed": dict(e["unnamed"])}
                      for box, e in recorder.by_box.items()},
            "pieces": len(plan.chunks), "groups": len(plan.groups),
            "values": values,
            "unnamed": {kind: dict(found) for kind, found
                        in sorted(recorder.unnamed.items()) if found},
            "states": {name: dict(c) for name, c in sorted(states.items())},
            "refused": dict(counts.failed)}


PAGES_NOT_UNDERSTOOD = (
    "the pages are not understood: write one page like 12, a range like "
    "3-9, or several of them separated by commas like 3-5, 8")
DASHES = "-" + chr(0x2013) + chr(0x2014)
PAGES = re.compile(r"([0-9]+)(?:\s*[" + DASHES + r"]\s*([0-9]+))?", re.ASCII)


def _is_pair(one) -> bool:
    return len(one) == 2 and all(isinstance(x, int)
                                 and not isinstance(x, bool) for x in one)


def pages_of(given) -> Optional[list]:
    """[(first, last)] of the pages *given*, None where none are (every page
    of the document). *given* is the text of the page's field ("12", "3-9",
    "3-5, 8"), or what the page sent before it wrote it as text: a pair
    [first, last], or a list of such pairs. Anything else, a range that runs
    backwards and page 0 are refused with `PAGES_NOT_UNDERSTOOD`, never
    read as every page."""
    if given is None:
        return None
    if isinstance(given, str):
        if not given.strip():
            return None
        out = []
        for part in re.split(r"[,;]", given):
            got = PAGES.fullmatch(part.strip())
            if got is None:
                raise Refused(PAGES_NOT_UNDERSTOOD)
            first = int(got.group(1))
            out.append((first, int(got.group(2) or first)))
    elif isinstance(given, (list, tuple)) and _is_pair(given):
        out = [(given[0], given[1])]
    elif isinstance(given, (list, tuple)) and given and all(
            isinstance(one, (list, tuple)) and _is_pair(one)
            for one in given):
        out = [(one[0], one[1]) for one in given]
    else:
        raise Refused(PAGES_NOT_UNDERSTOOD)
    if any(first < 1 or last < first for first, last in out):
        raise Refused(PAGES_NOT_UNDERSTOOD)
    return out


def sources_of(db_path, document_id: int, pages=None) -> list:
    """The passages of a document of the corpus database, those on the
    pages *pages* where given (`pages_of`)."""
    wanted = pages_of(pages)        # refused before anything is read
    every = runner.make_rest_of_document(db_path)
    got = list(every(int(document_id), set()) or ())
    if wanted:
        got = [s for s in got
               if any(first <= int((s.provenance or {}).get("page") or 0)
                      <= last for first, last in wanted)]
    return got


def _rows(db_path) -> list:
    """[(id, title, file name)] of every document of the corpus database."""
    import sqlite3
    try:
        with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as db:
            return db.execute("SELECT id, COALESCE(title, ''), "
                              "COALESCE(filename, '') FROM documents "
                              "ORDER BY id").fetchall()
    except sqlite3.Error:
        return []


def documents(db_path, query: str = "", limit: Optional[int] = None) -> list:
    """[{"id", "title"}] of the documents of the corpus database for the
    page's choice: every one of them, or those *query* finds: a number that
    starts their id, or words that all stand in their title or file name
    (case does not matter). The exact id comes first. *limit* is for a
    caller that wants fewer; the page asks for none."""
    words = str(query or "").casefold().split()
    out = []
    for ident, title, filename in _rows(db_path):
        text = f"{title} {filename}".casefold()
        if words and not all(
                word in text or (word.isdigit()
                                 and str(ident).startswith(word))
                for word in words):
            continue
        out.append({"id": ident, "title": str(title or filename)[:120]})
    exact = str(query or "").strip()
    out.sort(key=lambda one: str(one["id"]) != exact)
    return out if limit is None else out[:int(limit)]


def title_of(db_path, document_id: int) -> str:
    """The title of one document of the corpus database, its number where
    it has none or is not there."""
    for ident, title, filename in _rows(db_path):
        if ident == int(document_id):
            return str(title or filename or document_id)
    return str(document_id)


__all__ = ["run", "example_sources", "sources_of", "documents", "title_of",
           "pages_of", "end_steps", "MODES", "Refused", "answer", "empty"]
