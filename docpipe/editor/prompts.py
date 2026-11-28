"""
prompts.py: What the editor does with a profile's prompts.

It lists them with the profile each file belongs to, cuts a file into the
pieces a person edits (the settings on top, what every request is told, each
part only some requests are told), checks a text before it is written, and
makes the instruction of a recorded request from a text that is not written
yet, so that a changed sentence is seen in the requests that would carry it.

Nothing here knows how a prompt is read or put together: that is the
loader's (`docpipe.prompts.made`), the cut at the markers is the run's
(`extraction.thread.cut`), and the instruction of a request is made by the
two functions every request of the harvest passes (`runner.request_prompt`,
`runner.system_text`). The one thing a record does not carry is the example
reply the run wrote into the instruction; it is read back out of the
recorded instruction (`_places`).

A recorded request belongs to the prompt of the step that asked it
(`Owners`): the step the trace notes (`step` of a request the step's own
questions are asked with, `box` of every other), mapped through the steps of
the profile's drawings, so that every prompt a step names has its requests,
whatever the kind of the request. The kinds the run asks by their own prompt
(`CUT`, `WHOLE`) keep that prompt: a list entry asked from the step of a find
is a request of the prompt `list`, not of `find`.

A text is refused where a run would fail on it: a front matter the loader
cannot read, a parts file its template does not take, a part marked twice, a
follow-up part the file had and lost, and a `{{name}}` the file on disk does
not have or one it has that is gone, since the code fills exactly the names
that are there. And where a run would send what was not meant: a marker of a
part that the text adds and the run would take for text, because it does not
stand on a line of its own.

Author: Felix Vossel
"""
from __future__ import annotations

import dataclasses
import difflib
import hashlib
import importlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .. import prompts as prompt_files
from . import sentences as by_sentence
from . import specs

# What a changed prompt costs a harvest (rule of 2026-09-10).
NO_STALE = ("A changed prompt leaves the harvests that are already written "
            "valid. Only a change of the questions in the Spec tab makes a "
            "document be read again.")
# The requests whose instruction is the part of the prompt their message
# carries (`runner.request_prompt`), and those sent the prompt whole.
CUT = ("find", "docfield", "coord", "list", "names", "search", "check",
       "work", "phrase", "assign")
WHOLE = ("transcribe",)
# The request asked again goes under the prompt of the one it follows;
# the words after its payload are those of this prompt.
FOLLOW = "follow"
# The requests whose instruction is the prompt's text as the loader makes
# it, sent as it is (`runner.make_review_asker`, `make_node_check_asker`),
# and the one whose instruction is cut at the markers of the prompt with the
# words of its follow-ups (`runner.make_computer`). Any other request a step
# asks is a question of a general step (`runner.make_asks`: `general_ask`).
PLAIN = ("review", "node_check")
CUT_WITH_FOLLOWS = "compute"
# What is written as the marker of a part or of a way, wherever it stands.
# The run reads one only on a line of its own (`thread.MARK`, `thread.WAY`);
# any other is text, and what was meant as a part or a way goes to the
# model with the words before it.
_MARKER = re.compile(r"<!--[ \t]*(?:(?:with|follow-up|way)[ \t]*:[^\n]*?"
                     r"|/way[ \t]*)-->")


class Refused(ValueError):
    """Something the editor does not do, said in one sentence."""


# The stages before the harvest whose requests the editor reads from their
# logs, and the module that says which prompts each kind of their requests
# is made of (`REQUESTS`; owner request 2026-11-19, A3).
STAGE_REQUESTS = {"refinement": "docpipe.refinement.replies",
                  "visuals": "docpipe.visuals.replies"}


def stage_requests(stage: str) -> dict:
    """{kind: the prompt ids it is made of} of a stage before the harvest,
    {} for any other stage."""
    module = STAGE_REQUESTS.get(stage)
    return importlib.import_module(module).REQUESTS if module else {}


# -- which prompts there are -----------------------------------------------------

def concerns(prompt_id: str, request: dict,
             owners: Optional["Owners"] = None) -> bool:
    """Whether the prompt has a say in a recorded request: it makes its
    instruction, or it is the follow-up prompt and the request is one
    asked again; for a request of a stage before the harvest, its messages
    are made of it (`made`). *owners* tell which prompt the step that asked
    a request asks with (`prompt_of`)."""
    from ..extraction import addressed
    made = request.get("made")
    if isinstance(made, dict):
        return prompt_id in prompt_files.prompts_of(made)
    if prompt_id == addressed.PROMPT_IDS[FOLLOW]:
        return request.get("kind") == FOLLOW
    return prompt_of(request, owners) == prompt_id


def kinds_of(prompt_id: str) -> list:
    """The kinds of recorded requests a prompt has a say in: the requests
    of its own kind, and for the follow-up prompt those asked again."""
    from ..extraction import addressed
    stage, _, name = prompt_id.partition("/")
    if stage in STAGE_REQUESTS:
        return sorted(kind for kind, ids in stage_requests(stage).items()
                      if prompt_id in ids)
    if stage != "extraction" or name not in addressed.KINDS:
        return []
    if name == FOLLOW or name in CUT or name in WHOLE:
        return [name]
    return []


def listing(profile) -> list:
    """Every prompt the profile runs with, its own and those of the
    profiles it extends, by stage and name."""
    found: dict = {}
    for owner in reversed(profile.lineage()):
        folder = owner.prompts_dir
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*/*.md")):
            found[f"{path.parent.name}/{path.stem}"] = owner
    out = []
    for prompt_id in sorted(found):
        owner = found[prompt_id]
        stage, _, name = prompt_id.partition("/")
        out.append({"id": prompt_id, "stage": stage, "name": name,
                    "owner": owner.name, "own": owner.name == profile.name,
                    "kinds": kinds_of(prompt_id)})
    return out


# -- where a prompt is asked ------------------------------------------------------

# The drawing of the Flow tab a step stands in: the main flow is "", the
# chat's is "#chat" (ui/src/flow/FlowTab.tsx CHAT), a follow-up pass by its
# name.
CHAT_FLOW = "#chat"


def _harvest_drawings(profile) -> list:
    """[(drawing name, its tree)] of the harvest: the main flow ("") and
    the flows of its follow-up passes; a drawing the page cannot read is
    left out."""
    from ..extraction import passflow
    from ..extraction import flow as flow_map
    out = []
    try:
        out.append(("", flow_map.load(profile).tree))
    except (flow_map.FlowError, OSError, ValueError):
        pass
    for name in passflow.names(profile):
        if name == passflow.MAIN:
            continue
        try:
            out.append((name, passflow.load(name, profile)))
        except (OSError, ValueError, LookupError):
            continue
    return out


def steps_asking(profile) -> dict:
    """{prompt id: [{"flow", "id", "label"}]} of every step of the
    profile's drawings that asks with a prompt the profile has, in the
    order the drawings stand (owner request 2026-11-19, A7: from a prompt
    to the steps that ask it, as the Flow tab names them). A step whose
    prompt no profile of the line writes is never taken and stands under
    none; a drawing the page cannot read names no step."""
    from ..extraction import blocks
    from ..extraction import flow as flow_map
    from ..inference import chatflow
    out: dict = {}

    def put(prompt_id: str, flow: str, node: dict, label: str) -> None:
        out.setdefault(prompt_id, []).append(
            {"flow": flow, "id": str(node.get("id") or ""), "label": label})
    for flow, tree in _harvest_drawings(profile):
        for node, _frames in flow_map.walk(tree):
            box = blocks.box_of(node) if "box" in node else None
            # the prompt the step asks with: its own, its preset's, or the
            # prompt of its kind of request
            named = (blocks.prompt_id_of(node, box)
                     if box is not None and box.asks else None)
            if named:
                put(named, flow, node, box.label)
    try:
        chat = chatflow.load(profile).tree
    except (OSError, ValueError):
        chat = []
    for node in chatflow.walk(chat):
        box = (chatflow.LIBRARY.get(node.get("box"))
               if isinstance(node, dict) else None)
        # the prompt its setting names, else that of its kind of request
        named = chatflow.prompt_id_of(node) if box is not None else None
        if named:
            put(named, CHAT_FLOW, node, box.label)
    have = {row["id"] for row in listing(profile)}
    return {prompt_id: steps for prompt_id, steps in out.items()
            if prompt_id in have}


def _kind_of(request: dict) -> Optional[str]:
    """The kind a request asks as: that of the request it follows for one
    asked again."""
    return (request.get("asked") if request.get("kind") == FOLLOW
            else request.get("kind"))


@dataclass(frozen=True)
class Owners:
    """Which step asks with which prompt, for the harvest drawings of one
    profile (`owners_of`): a recorded request belongs to the prompt of the
    step that asked it (owner decision 2026-11-27, "Bau alles wie
    vorgeschlagen").

    *by_step* {step id: prompt id} of the steps that ask with a prompt;
    *by_kind* {the request a step sends: (prompt id, step id)} of the first
    step of the drawings that sends it, for a request all its steps ask with
    one prompt; *labels* {step id: the name the Flow
    tab gives the step} of every step."""
    by_step: dict
    by_kind: dict
    labels: dict

    def step(self, request: dict) -> Optional[str]:
        """The step that asked *request*: the one its trace notes (`step`
        where the step's own question is asked, else `box`), else the first
        step that sends this kind of request; None where there is none."""
        for key in ("step", "box"):
            value = request.get(key)
            if isinstance(value, str) and value in self.labels:
                return value
        hit = self.by_kind.get(_kind_of(request))
        return hit[1] if hit else None

    def prompt(self, request: dict) -> Optional[str]:
        """The prompt of the step that asked *request*."""
        for key in ("step", "box"):
            value = request.get(key)
            if isinstance(value, str) and value in self.by_step:
                return self.by_step[value]
        hit = self.by_kind.get(_kind_of(request))
        return hit[0] if hit else None


def owners_of(profile) -> Owners:
    """The `Owners` of *profile*'s harvest drawings (the chat's drawing is
    no harvest: its requests are no recorded ones)."""
    from ..extraction import blocks
    from ..extraction import flow as flow_map
    by_step: dict = {}
    first: dict = {}
    prompts_of_kind: dict = {}
    labels: dict = {}
    for _flow, tree in _harvest_drawings(profile):
        for node, _frames in flow_map.walk(tree):
            if "box" not in node:
                continue
            ident = str(node.get("id") or "")
            box = blocks.box_of(node)
            labels.setdefault(ident, (box.label if box else None) or ident)
            named = (blocks.prompt_id_of(node, box)
                     if box is not None and box.asks else None)
            if named:
                by_step.setdefault(ident, named)
                first.setdefault(box.asks, (named, ident))
                prompts_of_kind.setdefault(box.asks, set()).add(named)
    # a kind several steps send with different prompts names none of them:
    # only the step a trace notes decides (the four steps that choose)
    by_kind = {kind: hit for kind, hit in first.items()
               if len(prompts_of_kind[kind]) == 1}
    return Owners(by_step, by_kind, labels)


# -- one file, cut for editing ----------------------------------------------------

def segments(raw: str) -> dict:
    """*raw* cut without loss: `front` (the settings between the two rules,
    "" where the file has none), `common` (what every request is told) and
    `parts`, each with the line that marks it (`mark`), its kind, the
    fields it is about and its text. `joined` puts them back character for
    character."""
    from ..extraction import thread
    match = prompt_files._FRONT_MATTER.match(raw)
    front = raw[:match.end()] if match else ""
    body = raw[len(front):]
    marks = list(thread.MARK.finditer(body))
    parts = []
    for index, mark in enumerate(marks):
        end = marks[index + 1].start() if index + 1 < len(marks) \
            else len(body)
        after = mark.end() + (body[mark.end():mark.end() + 1] == "\n")
        parts.append({"mark": body[mark.start():after],
                      "kind": mark.group(1), "keys": mark.group(2).split(),
                      "text": body[after:end]})
    return {"front": front,
            "common": body[:marks[0].start()] if marks else body,
            "parts": parts}


def joined(cut: dict) -> str:
    return cut["front"] + cut["common"] + "".join(
        part["mark"] + part["text"] for part in cut["parts"])


def on_disk(profile, prompt_id: str, read: Callable) -> dict:
    """The file a run loads for *prompt_id*: the profile that owns it, its
    path, its bytes (*read(path)*), its text with "\\n" line ends and the
    line ends it has. FileNotFoundError where no profile of the line has
    it."""
    owner, path = prompt_files._find(prompt_id, profile)
    if not path.is_file():
        raise FileNotFoundError(f"profile {profile.name!r} has no prompt "
                                f"{prompt_id!r} ({path})")
    data = read(path)
    return {"owner": owner, "path": path, "bytes": data,
            "newline": specs.newline_of(data),
            "raw": data.decode("utf-8").replace("\r\n", "\n")}


def target_of(profile, prompt_id: str) -> Path:
    """Where the profile's own file of *prompt_id* is, or would be."""
    stage, _, name = prompt_id.partition("/")
    return profile.prompts_dir / stage / f"{name}.md"


def detail(profile, prompt_id: str, read: Callable) -> dict:
    """What the page shows of one prompt."""
    disk = on_disk(profile, prompt_id, read)
    prompt = prompt_files.made(prompt_id, profile, disk["owner"],
                               disk["path"], disk["raw"])
    stage, _, name = prompt_id.partition("/")
    composed = prompt.composition is not None
    return {"id": prompt_id, "stage": stage, "name": name,
            "owner": disk["owner"].name,
            "own": disk["owner"].name == profile.name,
            "path": disk["path"], "target": target_of(profile, prompt_id),
            "sha256": hashlib.sha256(disk["bytes"]).hexdigest(),
            "raw": disk["raw"], "cut": segments(disk["raw"]),
            "meta": dict(prompt.meta),
            "placeholders": sorted(prompt.placeholders),
            "composed": composed, "sent": prompt.text if composed else None,
            "kinds": kinds_of(prompt_id)}


# -- the check before a save -------------------------------------------------------

def _numbers(prompt) -> None:
    """The two settings a request reads as numbers are numbers."""
    for key, kind in (("temperature", float), ("max_tokens", int)):
        if key not in prompt.meta:
            continue
        value = prompt.meta[key]
        try:
            if isinstance(value, bool):
                raise ValueError
            kind(value)
        except (TypeError, ValueError):
            raise Refused(f"{key}: {value!r} is not a number") from None
    if "max_tokens" in prompt.meta and int(prompt.meta["max_tokens"]) < 1:
        raise Refused("max_tokens: a reply needs at least one token")


def _loose(text: str) -> list:
    """What *text* writes as a marker and the run would not read as one."""
    from ..extraction import thread
    read = {mark.start() for marks in (thread.MARK, thread.WAY)
            for mark in marks.finditer(text)}
    return [hit.group(0) for hit in _MARKER.finditer(text)
            if hit.start() not in read]


def _made(profile, prompt_id: str, owner, path: Path, raw: str):
    """The prompt *raw* would be, with what the loader says where it
    refuses it."""
    import yaml
    try:
        return prompt_files.made(prompt_id, profile, owner, path, raw)
    except yaml.YAMLError as exc:
        raise Refused(f"the settings on top are not readable: {exc}") \
            from exc
    except (ValueError, LookupError, OSError) as exc:
        raise Refused(str(exc)) from exc


def problem(profile, prompt_id: str, raw: str, disk: dict) -> Optional[str]:
    """Why the text *raw* is not written as the profile's file of
    *prompt_id*: a run would fail on it, or send what was not meant. None
    where neither holds. *disk* is the file a run loads today
    (`on_disk`)."""
    from ..extraction import thread
    try:
        old = _made(profile, prompt_id, disk["owner"], disk["path"],
                    disk["raw"])
        new = _made(profile, prompt_id, profile,
                    target_of(profile, prompt_id), raw)
        _numbers(new)
        was = _loose(disk["raw"])
        loose = [mark for mark in _loose(raw) if mark not in was]
        if loose:
            raise Refused(
                f"{' '.join(loose[0].split())} opens no part: the run reads "
                f"a marker only on a line of its own, written as "
                f"<!-- with: name -->, <!-- follow-up: name -->, "
                f"<!-- way: rule=choice --> or <!-- /way -->; here its "
                f"text would go to the model with the words before it")
        try:
            cut = thread.cut(new)
        except LookupError as exc:
            raise Refused(str(exc)) from exc
        had = {key for part in thread.cut(old).of(thread.FOLLOW_UP)
               for key in part.keys}
        has = {key for part in cut.of(thread.FOLLOW_UP) for key in part.keys}
        if had - has:
            raise Refused(
                f"the follow-up part for {sorted(had - has)} is gone; the "
                f"code sends a follow-up with it and would have no words "
                f"for it")
        # Every field a request carries is named in its instruction (owner
        # request 2026-11-19): a part of a field may go where what every
        # request is told names the field instead.
        before = thread.cut(old)
        gone = sorted(key for part in before.of(thread.WITH)
                      for key in part.keys if not thread.named(cut, key))
        if gone:
            raise Refused(
                f"the part for {gone} is gone, and what every request is "
                f"told does not name {'it' if len(gone) == 1 else 'them'} "
                f"either: a request that carries "
                f"{'it' if len(gone) == 1 else 'them'} would get no word "
                f"on what {'it is' if len(gone) == 1 else 'they are'}")
        added = sorted(new.placeholders - old.placeholders)
        missing = sorted(old.placeholders - new.placeholders)
        if added or missing:
            said = []
            if added:
                said.append("{{" + "}}, {{".join(added) + "}} is not in "
                            "the file on disk, so no code fills it")
            if missing:
                said.append("{{" + "}}, {{".join(missing) + "}} is gone, "
                            "and the code that fills it would have no "
                            "place for it")
            raise Refused("; ".join(said))
    except Refused as exc:
        return str(exc)
    return None


def judge(profile, prompt_id: str, raw: str, disk: dict) -> dict:
    """Everything the page shows after "Check" for the text *raw*; nothing
    is written."""
    raw = raw.replace("\r\n", "\n")
    error = problem(profile, prompt_id, raw, disk)
    own = disk["owner"].name == profile.name
    changed = raw != disk["raw"]
    name = f"{prompt_id}.md"
    diff = list(difflib.unified_diff(
        disk["raw"].splitlines(), raw.splitlines(),
        f"a/{name}", f"b/{name}", lineterm="", n=2))
    body = [line for line in diff if not line.startswith(("+++", "---"))]
    report = {
        "ok": error is None, "error": error, "changed": changed,
        "creates": None if own or not changed
        else target_of(profile, prompt_id),
        "lines": {"added": sum(line.startswith("+") for line in body),
                  "removed": sum(line.startswith("-") for line in body)},
        "diff": "\n".join(diff), "sentences": "", "size": None,
        "meta": None, "note": NO_STALE,
        "text": raw.replace("\n", disk["newline"])}
    if error is None:
        old = prompt_files.made(prompt_id, profile, disk["owner"],
                                disk["path"], disk["raw"])
        new = prompt_files.made(prompt_id, profile, profile,
                                target_of(profile, prompt_id), raw)
        report["sentences"] = "\n".join(by_sentence.unified(
            by_sentence.units(old.text), by_sentence.units(new.text)))
        report["size"] = {"before": len(old.text), "after": len(new.text)}
        report["meta"] = {"before": dict(old.meta), "after": dict(new.meta)}
    return report


def save(profile, prompt_id: str, raw: str, disk: dict) -> tuple:
    """(the report of `judge`, the bytes to write or None, where to write
    them). Nothing to write where the check fails (`reason: "check"`) or
    the text is the file's (`reason: "same"`)."""
    report = judge(profile, prompt_id, raw, disk)
    target = target_of(profile, prompt_id)
    if not report["ok"]:
        return {**report, "saved": False, "reason": "check"}, None, target
    if not report["changed"]:
        return {**report, "saved": False, "reason": "same"}, None, target
    return ({**report, "saved": True, "reason": None},
            report["text"].encode("utf-8"), target)


# -- the instruction of a recorded request ------------------------------------------

def prompt_of(request: dict,
              owners: Optional["Owners"] = None) -> Optional[str]:
    """The prompt that makes the instruction of a recorded request (one of
    `requests.requests_of`): that of its kind for the kinds the run asks by
    their own prompt, for a request asked once more that of the request it
    follows; any other request belongs to the prompt of the step that asked
    it (*owners*). None for a request nobody's step asks with a prompt."""
    from ..extraction import addressed
    kind = _kind_of(request)
    if kind in CUT or kind in WHOLE:
        return addressed.PROMPT_IDS[kind]
    return owners.prompt(request) if owners is not None else None


def payload_of(sent: dict) -> tuple:
    """(the payload the first user message of *sent* shows, where it ends
    in that message's text, that text); (None, 0, "") where it shows
    none."""
    for message in sent.get("messages") or ():
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, list):
            content = next((part.get("text") for part in content
                            if isinstance(part, dict)
                            and part.get("type") == "text"), None)
        if not isinstance(content, str):
            break
        try:
            payload, end = json.JSONDecoder().raw_decode(content)
        except ValueError:
            break
        if isinstance(payload, dict):
            return payload, end, content
        break
    return None, 0, ""


def _compact(line: str) -> bool:
    """Whether *line* is one JSON object as the run writes an example."""
    if not (line.startswith("{") and line.endswith("}")):
        return False
    try:
        value = json.loads(line)
    except ValueError:
        return False
    return isinstance(value, dict) and json.dumps(
        value, ensure_ascii=False, separators=(",", ":")) == line


def _places(text: str, recorded: str, general: bool = False) -> tuple:
    """(how, {place: its text in *recorded*}) for the `{{places}}` of the
    prompt text *text*.

    "record": *recorded* is *text* with its places filled in, each of the
    example replies with one line, so what fills them is known exactly.
    "lines": it is not (the prompt was worded differently when the request was sent), and the
    record has as many lines that are one JSON object as *text* has places,
    which are taken in order. (None, {}) where neither holds.

    *general*: the prompt is that of a step's own question, whose places
    also hold inputs of the message (`general.in_prompt`), with any number
    of lines and a dotted name."""
    from ..extraction import general as general_map
    names: list = []
    groups: dict = {}
    pattern: list = []
    at = 0
    finder = general_map._PLACE if general else prompt_files._PLACEHOLDER
    for hit in finder.finditer(text):
        pattern.append(re.escape(text[at:hit.start()]))
        name = hit.group(1)
        if name in groups:
            pattern.append(f"(?P={groups[name]})")
        else:
            groups[name] = f"p{len(groups)}"
            names.append(name)
            wide = general and name not in general_map.EXAMPLES
            pattern.append(f"(?P<{groups[name]}>"
                           + ("(?s:.*?)" if wide else "[^\n]*?") + ")")
        at = hit.end()
    pattern.append(re.escape(text[at:]))
    match = re.fullmatch("".join(pattern), recorded)
    if match:
        return "record", {name: match.group(groups[name]) for name in names}
    lines = [line for line in recorded.split("\n") if _compact(line)]
    if names and len(lines) == len(names) and (
            not general or all(name in general_map.EXAMPLES
                               for name in names)):
        return "lines", dict(zip(names, lines))
    return None, {}


def _template(prompt, kind: str, payload: dict, shape=None):
    """The prompt of one request as the run makes it, before its example
    is written in: the parts its payload carries and its reply form
    *shape* offers (`runner.request_prompt`)."""
    from ..extraction import runner, thread
    if kind in WHOLE:
        return prompt
    return runner.request_prompt(thread.cut(prompt), payload, shape)


def _fill(template, filled: dict):
    """*template* with the places of a step's own question written in as the
    run wrote them (`general.in_prompt`): what the recorded instruction has
    there. Refused where the text names a place that request did not fill."""
    from ..extraction import general
    if not general.placed(template.text):
        return template

    def put(match):
        name = match.group(1)
        if name in general.EXAMPLES:
            return match.group(0)
        if name not in filled:
            raise Refused(f"the text names {{{{{name}}}}}, which this "
                          f"request did not fill: the record shows no "
                          f"words for it")
        return filled[name]
    return dataclasses.replace(
        template, text=general._PLACE.sub(put, template.text))


def _system(template, kind: str, filled: dict) -> str:
    """The instruction a request sends: *template* with the example
    replies *filled* written in by the run's own function."""
    from ..extraction import runner
    if kind == "phrase":
        return template.text            # the run sends it as it is cut
    examples = tuple(json.loads(filled[name])
                     for name in (runner.EXAMPLE_PLACE, runner.NOTHING_PLACE)
                     if name in filled)
    return runner.system_text(template, examples or None)


def _follow_words(prompt) -> str:
    from ..extraction import thread
    return thread.chosen(thread.cut(prompt).common, prompt.id).strip()


def marked(before: str, after: str) -> dict:
    """*after* by line and sentence, each sentence with whether *before*
    does not have it there (`lines`), and the sentences of *before* that
    *after* lost (`gone`). A sentence stands in `lines` with the blanks
    that follow it, so the pieces of a line are the line character for
    character."""
    def rows_of(text: str) -> list:
        return [by_sentence.sentences(line) if line.strip() else [line]
                for line in text.split("\n")]

    def pieces(line: str, row: list) -> list:
        out, at = [], 0
        for index, unit in enumerate(row):
            end = at + len(unit)
            if index + 1 == len(row):
                end = len(line)
            else:
                while end < len(line) and line[end].isspace():
                    end += 1            # the blanks the cut left out
            out.append(line[at:end])
            at = end
        return out
    old = [unit for row in rows_of(before) for unit in row]
    rows = rows_of(after)
    new = [unit for row in rows for unit in row]
    changed: set = set()
    gone: list = []
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "insert"):
            changed.update(range(j1, j2))
        if tag in ("replace", "delete"):
            gone += [unit for unit in old[i1:i2] if unit.strip()]
    lines, at = [], 0
    for line, row in zip(after.split("\n"), rows):
        lines.append([[piece, at + index in changed]
                      for index, piece in enumerate(pieces(line, row))])
        at += len(row)
    return {"lines": lines, "gone": gone}


def _prompt(profile, prompt_id: str, edits: dict, read: Callable) -> tuple:
    """(the prompt as the file on disk makes it, as the edit makes it):
    the same where *edits* holds no text for it."""
    disk = on_disk(profile, prompt_id, read)
    old = prompt_files.made(prompt_id, profile, disk["owner"], disk["path"],
                            disk["raw"])
    if prompt_id not in edits:
        return old, old
    raw = edits[prompt_id].replace("\r\n", "\n")
    return old, _made(profile, prompt_id, profile,
                      target_of(profile, prompt_id), raw)


def built_as(kind: Optional[str]) -> str:
    """How the run makes the instruction of a request of *kind*: "whole"
    (the prompt as it is), "cut" (cut at its markers by the fields the
    message carries, an example reply written in), "plain" (the text the
    loader makes), "follows" (cut, with the words of its follow-ups) or
    "own" (a step's own question: cut, with the inputs it holds written
    in)."""
    if kind in WHOLE:
        return "whole"
    if kind in CUT:
        return "cut"
    if kind in PLAIN:
        return "plain"
    if kind == CUT_WITH_FOLLOWS:
        return "follows"
    return "own"


def _instructions(profile, prompt_id: str, edits: dict, read: Callable,
                  request: dict, sent: dict, payload, recorded) -> tuple:
    """(the instruction the files on disk give, the one the edits give, how
    the example reply was found, the prompt of the edit) of a request."""
    kind = _kind_of(request)
    how = built_as(kind)
    old, new = _prompt(profile, prompt_id, edits, read)
    if how == "plain":
        return old.text, new.text, None, new
    if how == "follows":
        from ..extraction import compute, thread
        return (thread.cut(old, follows=compute.FOLLOWS).system(payload)
                .text, thread.cut(new, follows=compute.FOLLOWS)
                .system(payload).text, None, new)
    shape = sent.get("response_format")
    own = how == "own"
    before = _template(old, kind, payload, shape)
    found, filled = _places(before.text, recorded, general=own)
    from ..extraction import general
    if found is None and (
            before.placeholders or (own and general.placed(before.text))):
        raise Refused(
            "the example reply of this request cannot be read from its "
            "record: the prompt was worded differently when it was "
            "sent, and the record does not show as many example "
            "replies as the prompt has places for")
    file_system = _system(_fill(before, filled) if own else before, kind,
                          filled)
    after = _template(new, kind, payload, shape)
    edit_system = _system(_fill(after, filled) if own else after, kind,
                          filled)
    return file_system, edit_system, found, new


def preview(profile, request: dict, sent: dict, edits: dict,
            read: Callable, owners: Optional[Owners] = None) -> dict:
    """What a recorded request would be sent with: the instruction, and for
    a request asked again its message, as the files on disk make them
    (`file`) and as the texts in *edits* ({prompt id: text}) make them
    (`edit`). *owners* (`owners_of`) say which prompt the step that asked
    the request asks with; they are read from *profile* where not given.

    `same_as_recorded` says whether the files on disk give the record
    character for character, `changed` whether the edit changes this
    request at all, `lines` the edit's instruction by line and sentence
    with the changed ones marked. Where the request cannot be put together
    again, `why` says so and the rest is None."""
    from ..extraction import addressed
    if owners is None and prompt_of(request) is None:
        owners = owners_of(profile)
    out = {"prompt": prompt_of(request, owners), "why": None, "file": None,
           "edit": None, "changed": False, "lines": None, "gone": [],
           "example": None, "same_as_recorded": None, "meta": None}
    if out["prompt"] is None:
        out["why"] = (f"the instruction of a {request.get('kind')!r} "
                      f"request is not put together from one prompt file, "
                      f"so it is shown as it was sent")
        return out
    kind = _kind_of(request)
    payload, end, content = payload_of(sent)
    recorded = next((message.get("content") for message
                     in sent.get("messages") or ()
                     if message.get("role") == "system"), None)
    if not isinstance(recorded, str) or (
            payload is None and built_as(kind) not in ("plain",)):
        out["why"] = "the record of this request holds no payload to read"
        return out
    try:
        file_system, edit_system, how, new = _instructions(
            profile, out["prompt"], edits, read, request, sent, payload,
            recorded)
        file_user = edit_user = content
        if request["kind"] == FOLLOW:
            follow = addressed.PROMPT_IDS[FOLLOW]
            was, now = _prompt(profile, follow, edits, read)
            file_user = f"{content[:end]}\n\n{_follow_words(was)}"
            edit_user = f"{content[:end]}\n\n{_follow_words(now)}"
    except (Refused, FileNotFoundError, LookupError, KeyError,
            ValueError) as exc:
        out["why"] = str(exc)
        return out
    cut = marked(file_system, edit_system)
    out.update({
        "file": {"system": file_system, "user": file_user},
        "edit": {"system": edit_system, "user": edit_user},
        "changed": (file_system, file_user) != (edit_system, edit_user),
        "lines": cut["lines"], "gone": cut["gone"], "example": how,
        "same_as_recorded": (file_system, file_user) == (recorded, content),
        "meta": dict(new.meta)})
    return out
