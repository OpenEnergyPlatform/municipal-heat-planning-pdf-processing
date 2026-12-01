"""
trying.py: A recorded request sent once more with a changed prompt, and what
the new answer is worth.

"Try" takes requests of a trace, makes each one's instruction from the text
being edited (`prompts.preview`) and sends it as it was recorded otherwise:
the same message, reply form and settings, to the model the installation
names for it. One request is one call, never repeated, and a click sends at
most what the rule `try_requests_most` allows (3; owner decision
2026-11-10: "nicht mit 20, max 3", a rule since 2026-11-27). The requests
are the ones the person chose, and a running try is stopped between two of
them (`begin`, `stop`). Nothing is sent by anything else in the editor.

The new answer is read as the run reads one (`runner._loads_object`,
`runner._lacking`), and each address it names is held against the lines the
request showed with the run's own check (`addressed.resolve`). The lines
are those of the recorded message, so a line's cells are taken from its
text: a row of a table as the run cuts one, any other line where "|"
divides it in two or more.

Where the model is: EDIT_TRY_BASE_URL, EDIT_TRY_API_KEY and EDIT_TRY_MODEL;
without the first, the text model of the run (LLM_BASE_URL, LLM_API_KEY,
LLM_MODEL) where the environment names one. With neither, nothing is sent
and the reason is said.

A request of the request log of stage 4 or 5 is put together and sent by
`staged` (owner request 2026-11-19, A3): a request of the refinement goes to
the text model as above, one of the visuals to the vision model the stage
asks (VLM_BASE_URL, VLM_API_KEY, VLM_MODEL), with its picture read again
from the document's folder. Its reply is read as the stage reads it; it
names no address.

Author: Felix Vossel
"""
from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Optional
from urllib.parse import urlsplit

from .. import rules, shared
from . import prompts

# What one click sends at most where the rule cannot be read: the default
# of the rule (rules.json of the default profile).
LIMIT = 3
RULE = "try_requests_most"
STOPPED = "The try was stopped before this request was sent."
TIMEOUT = int(os.environ.get("LLM_TIMEOUT", "180"))
NO_MODEL = ("No model is set up for Try, so no request can be sent. To "
            "set one up, set EDIT_TRY_BASE_URL together with "
            "EDIT_TRY_API_KEY and EDIT_TRY_MODEL, or set LLM_BASE_URL for "
            "the text model of the run.")
NO_VISION = ("No vision model is set up for Try, so no request of the "
             "visuals can be sent. To set one up, set VLM_BASE_URL together "
             "with VLM_API_KEY and VLM_MODEL, which the stage reads too.")
# A line as a request shows it: a block's letter, its number, its text.
_SHOWN = re.compile(r"^([A-Z]?)(\d+) (.*)$", re.S)
# The key of a message under which the entries of a list stand, each under
# its number: numbered like lines, and no lines.
OPTIONS = "list"


class Refused(ValueError):
    """A try that is not sent, said in one sentence."""


def limit_of(profile=None) -> int:
    """How many requests one click on Try sends at most: the rule
    `try_requests_most` of *profile* (owner decision 2026-11-10: "nicht mit
    20, max 3", a rule since 2026-11-27)."""
    try:
        return int(rules.load(profile)[RULE])
    except (rules.RuleError, LookupError, TypeError, ValueError):
        return LIMIT


def settings(role: str = "llm", profile=None) -> dict:
    """Where a try goes: `configured`, and then `base_url`, `api_key`,
    `model` and the `host` to show; else `why` not. *role* "vlm" is the
    vision model of the visuals (stage 5), else the text model. `limit` is
    what a click sends at most (`limit_of`, for *profile*)."""
    env = os.environ
    most = limit_of(profile)
    if role == "vlm":
        if not env.get("VLM_BASE_URL"):
            return {"configured": False, "why": NO_VISION, "limit": most,
                    "role": role}
        base = env["VLM_BASE_URL"]
        model = env.get("VLM_MODEL")
        if not model:
            from ..visuals.config import VLM_MODEL as model
        return {"configured": True, "why": None, "limit": most,
                "role": role, "base_url": base,
                "api_key": env.get("VLM_API_KEY") or "EMPTY",
                "model": model, "host": urlsplit(base).hostname or base}
    if env.get("EDIT_TRY_BASE_URL"):
        base, key = env["EDIT_TRY_BASE_URL"], env.get("EDIT_TRY_API_KEY")
        model = env.get("EDIT_TRY_MODEL") or env.get("LLM_MODEL")
    elif env.get("LLM_BASE_URL"):
        base, key = env["LLM_BASE_URL"], env.get("LLM_API_KEY")
        model = env.get("LLM_MODEL")
    else:
        return {"configured": False, "why": NO_MODEL, "limit": most,
                "role": "llm"}
    if not model:
        from ..extraction import runner
        model = runner.llm_model()
    return {"configured": True, "why": None, "limit": most, "role": "llm",
            "base_url": base, "api_key": key or "EMPTY", "model": model,
            "host": urlsplit(base).hostname or base}


def client_of(config: dict):
    """The run's client for the model of *config* (its `role`, the text
    model where it names none), at its address. It repeats nothing."""
    from .. import providers
    return providers.client(config.get("role") or "llm",
                            base_url=config["base_url"],
                            api_key=config["api_key"], timeout=TIMEOUT,
                            max_retries=0)


# -- what a request showed, and whether an answer's addresses hold ------------------

def shown_of(payload) -> object:
    """The lines a message shows, as the run keeps them (`units.Shown`):
    every text in *payload* that starts with an address, under the letter
    of its block."""
    from ..extraction import units
    blocks: dict = {}

    def walk(node) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key != OPTIONS:
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                if isinstance(value, str):
                    hit = _SHOWN.match(value)
                    if hit:
                        blocks.setdefault(hit.group(1), {})[
                            int(hit.group(2))] = hit.group(3)
                else:
                    walk(value)

    walk(payload)
    shown = units.Shown()
    for letter, lines in blocks.items():
        source = SimpleNamespace(owner_kind="shown", owner_id=letter)
        shown.add(letter, letter, [
            (units.Line(number, text,
                        units.cells_of(text) if units._ROW.match(text)
                        else units.line_cells(text)), source)
            for number, text in sorted(lines.items())])
    return shown


def _named(answer) -> list:
    """Every part of an answer that names an address."""
    out: list = []

    def walk(node) -> None:
        if isinstance(node, dict):
            if "at" in node:
                out.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(answer)
    return out


def addresses(answer, payload) -> list:
    """Each address *answer* names, with whether it holds against what
    *payload* showed: `holds` None for the answer that nothing shown says
    it (0), else whether the run's check takes it, with its reason
    (`why`) where it does not."""
    from ..extraction import addressed, units
    shown = shown_of(payload)
    out = []
    for entry in _named(answer):
        at = entry.get("at")
        row = {"at": at, "words": entry.get("words"), "holds": None,
               "why": None}
        if units.address_of(at) is not None or at not in (0, "0", None, ""):
            found = addressed.resolve(shown, entry, {})
            row["holds"] = found.why is None
            row["why"] = found.why
        out.append(row)
    return out


# -- sending --------------------------------------------------------------------------

def values_of(profile, request: dict, kind: Optional[str]) -> dict:
    """The `max_tokens` and `temperature` a request of *kind* is sent with:
    the values of the step that asked it where it is a step's own question
    (`prompts.built_as`: such a request is asked as its step says, whatever
    its kind), else those of the home of its kind
    (`runner.asked_values`)."""
    from ..extraction import runner
    if prompts.built_as(kind) == "own":
        from .. import rules as rule_map
        from ..extraction import flow as flow_map
        from ..extraction.engine import Engine
        for key in ("step", "box"):
            ident = request.get(key)
            for _flow, tree in prompts._harvest_drawings(profile):
                for node, _frames in flow_map.walk(tree):
                    if ident and node.get("id") == ident:
                        with rule_map.in_step(rule_map.stepped(
                                node, Engine.own_values(node))):
                            return {"max_tokens":
                                    int(rule_map.get("max_tokens")),
                                    "temperature":
                                    float(rule_map.get("temperature"))}
    return runner.asked_values(kind)


def once(client, model: str, request: dict, sent: dict, view: dict,
         values: Optional[dict] = None) -> dict:
    """One call: the recorded request *sent* with the instruction (and,
    for a request asked again, the message) of *view*
    (`prompts.preview`), and what came back. *values* are its
    `max_tokens` and `temperature` (`values_of`)."""
    from ..extraction import runner
    kind = request.get("asked") if request["kind"] == prompts.FOLLOW \
        else request["kind"]
    messages = [dict(message) for message in sent.get("messages") or ()]
    first_user = True
    for message in messages:
        if message.get("role") == "system":
            message["content"] = view["edit"]["system"]
        elif message.get("role") == "user" and first_user:
            first_user = False
            if request["kind"] == prompts.FOLLOW \
                    and isinstance(message.get("content"), str):
                message["content"] = view["edit"]["user"]
    asked = values or runner.asked_values(kind)
    if kind == "phrase":
        limit = asked["max_tokens"]
    else:
        limit = runner.answer_room(view["edit"]["system"], messages[1:],
                                   asked["max_tokens"])
    extra = {key: sent[key] for key in ("response_format", "extra_body")
             if sent.get(key) is not None}
    out = {"answer": None, "answer_json": None, "finish": None,
           "error": None, "ms": None, "prompt_tokens": None,
           "completion_tokens": None, "max_tokens": limit}
    started = time.time()
    try:
        response = client.chat.completions.create(
            model=model, temperature=asked["temperature"],
            max_tokens=limit, messages=messages, **extra)
        choice = response.choices[0]
    except Exception as exc:        # whatever the server or the wire says
        out["error"] = f"{type(exc).__name__}: {exc}"
        out["ms"] = int((time.time() - started) * 1000)
        return out
    out["ms"] = int((time.time() - started) * 1000)
    usage = getattr(response, "usage", None)
    out["prompt_tokens"] = getattr(usage, "prompt_tokens", None)
    out["completion_tokens"] = getattr(usage, "completion_tokens", None)
    out["finish"] = getattr(choice, "finish_reason", None)
    out["answer"] = getattr(choice.message, "content", None)
    answer = runner._loads_object(out["answer"])
    missing = runner._lacking(answer, sent.get("response_format"))
    out["answer_json"] = answer
    out["in_form"] = isinstance(answer, dict) and missing is None
    out["fault"] = None
    if not out["in_form"]:
        try:
            out["fault"] = runner._reply_fault(
                choice, limit, key=missing
                or runner.ASK_KEYS.get(kind, ""))[0]
        except Exception:           # the sentences of a profile not in force
            out["fault"] = "missing_key" if missing else "unreadable"
    return out


def _same(old: dict, new: dict) -> bool:
    """Whether the new answer is the recorded one: as objects where both
    are one, else as texts."""
    if old.get("answer_json") is not None and new["answer_json"] is not None:
        return old["answer_json"] == new["answer_json"]
    return (old.get("answer") or "").strip() == (new["answer"] or "").strip()


def role_of(trace) -> str:
    """Which model the requests of *trace* ask: the stage's for a request
    log of stage 4 or 5 (`staged.role_of`), else the text model."""
    from . import staged
    head = getattr(trace, "head", None) or {}
    if head.get("stage") or any(staged.is_staged(one)
                                for one in trace.requests[:1]):
        return staged.role_of(head, trace.sent(0) if trace.requests
                              else None)
    return "llm"


# The tries that run, by the name the page gave each: `stop` asks one to
# end after the request it is sending.
# (threads of the page start, stop and end tries at once)
_RUNNING = shared.Shared({}, "running tries")


def begin(name: str) -> threading.Event:
    """The flag that stops the try *name* between two requests."""
    flag = threading.Event()
    with _RUNNING.changing() as running:
        running[name] = flag
    return flag


def stop(name: str) -> bool:
    """Stop the try *name* after the request it is sending; False where no
    try of that name runs."""
    with _RUNNING.changing() as running:
        flag = running.get(name)
    if flag is not None:
        flag.set()
    return flag is not None


def end(name: str) -> None:
    with _RUNNING.changing() as running:
        running.pop(name, None)


def run(profile, trace, indexes: list, edits: dict, read: Callable, *,
        config: Optional[dict] = None,
        make_client: Optional[Callable] = None,
        read_bytes: Optional[Callable] = None,
        stopped: Optional[threading.Event] = None) -> dict:
    """The requests *indexes* of *trace* (`requests.Trace`), each sent once
    with the texts of *edits*. `Refused` where nothing may be sent: more
    than the rule `try_requests_most` allows, none, or no model named. A
    request whose instruction cannot be put together is not sent and says
    why. A picture of a request of stage 5 is read with
    *read_bytes(path)*, from the folder of its log. Once *stopped* is set,
    no further request is sent, and each says so."""
    from . import staged
    indexes = list(indexes)
    most = limit_of(profile)
    if not indexes:
        raise Refused("Choose at least one request to send.")
    if len(indexes) > most:
        raise Refused(f"One click on Try sends {most} requests at most (the "
                      f"rule try_requests_most), but {len(indexes)} were "
                      f"chosen.")
    owners = prompts.owners_of(profile)
    config = config or settings(role_of(trace))
    if not config.get("configured"):
        raise Refused(config.get("why") or NO_MODEL)
    read_bytes = read_bytes or (lambda path: Path(path).read_bytes())
    client = None
    results = []
    for index in indexes:
        if not isinstance(index, int) \
                or not 0 <= index < len(trace.requests):
            raise Refused(f"The request log has no request {index!r}.")
        request, sent = trace.requests[index], trace.sent(index)
        old = {"answer": request.get("answer"),
               "answer_json": request.get("answer_json"),
               "check": request.get("check")}
        if stopped is not None and stopped.is_set():
            results.append({"index": index, "sent": False, "why": STOPPED,
                            "stopped": True, "old": old, "new": None})
            continue
        own = staged.is_staged(request)
        view = (staged.preview(profile, request, sent or {}, edits, read,
                               getattr(trace, "head", None))
                if own else
                prompts.preview(profile, request, sent or {}, edits, read,
                                owners))
        if view["why"]:
            results.append({"index": index, "sent": False,
                            "why": view["why"], "old": old, "new": None})
            continue
        if client is None:
            client = (make_client or client_of)(config)
        if own:
            try:
                new = staged.once(client, config["model"], sent, view,
                                  Path(trace.path).parent, read_bytes,
                                  profile)
            except (LookupError, OSError, PermissionError) as exc:
                results.append({"index": index, "sent": False,
                                "why": str(exc), "old": old, "new": None})
                continue
        else:
            new = once(client, config["model"], request, sent, view,
                       values_of(profile, request,
                                 request.get("asked")
                                 if request["kind"] == prompts.FOLLOW
                                 else request["kind"]))
        row = {"index": index, "sent": True, "why": None, "old": old,
               "new": new, "changed_request": view["changed"],
               "same": None, "addresses": [], "holds": None}
        if new["error"] is None and own:
            row["same"] = _same(old, new)
        elif new["error"] is None:
            row["same"] = _same(old, new)
            payload, _, _ = prompts.payload_of(sent)
            row["addresses"] = addresses(new["answer_json"], payload) \
                if new["answer_json"] is not None else []
            held = [one["holds"] for one in row["addresses"]
                    if one["holds"] is not None]
            row["holds"] = all(held) if held else None
        results.append(row)
    sent_rows = [row for row in results if row["sent"]]
    answered = [row for row in sent_rows if row["new"]["error"] is None]
    return {
        "model": config["model"], "host": config.get("host"),
        # requests of stage 4 or 5 name no address
        "staged": any(staged.is_staged(trace.requests[index])
                      for index in indexes),
        "results": results,
        "counts": {
            "named": len(indexes), "sent": len(sent_rows),
            "stopped": sum(row.get("stopped") is True for row in results),
            "failed": len(sent_rows) - len(answered),
            "same": sum(row["same"] is True for row in answered),
            "different": sum(row["same"] is False for row in answered),
            "out_of_form": sum(not row["new"]["in_form"]
                               for row in answered),
            "addresses_hold": sum(row["holds"] is True for row in answered),
            "addresses_fail": sum(row["holds"] is False
                                  for row in answered)}}
