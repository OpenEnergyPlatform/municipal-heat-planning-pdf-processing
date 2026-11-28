"""
measured.py: What the requests of a harvest's traces say about the numbers of
the flow.

A number of the flow was set at least once without knowing what the runs
before did under it. The traces know (`extraction.trace`): every request of
a document with what it showed and what came back. This module counts from
them what bears on a number, and says it as a sentence that names what it
counts: after how many shown pieces a search ended with an answer that
names a place (so how many of those answers a smaller budget would have
come too late for), at which attempt a reply was read, how many answers
were asked again, how long the lists were that requests showed.

Every sentence is one template of `SAID` with its numbers as {names}, in
the words of the page: the page finds its German by that template
(ui/src/i18n/templates.json), so no sentence is glued from pieces. A kind of
request and the cause of an unreadable reply are named as code, as the
request log names them.

Nothing here reads a file: it takes the requests `requests.Trace` made of a
trace. Nothing here says whether an answer held; a trace does not record
that. So a sentence speaks of "an answer that gives a line number", never
of a value read.

Which pieces of a search count toward its budget is noted with each of its
requests since 2026-11-10 (`shows`: "found" for those of the budget, "near"
for the pieces beside the value, "fetched" for those the model asked for
itself). A trace written before says nothing of it; for such a trace the
pieces of every request of a search are counted, and `notes` says so.

Author: Felix Vossel
"""
from __future__ import annotations

import collections
import json
import statistics
from typing import Optional

from ..extraction.spec import PLAN_FIELDS

# The notes that say which value's search a request belongs to.
SEARCH = ("doc", "parameter", "coordinate", "owner", "value")
# What a request of a search shows: its trace's `shows`, engine.SearchSupply.
FOUND, NEAR = "found", "near"


def step_of(request: dict) -> Optional[str]:
    """The box of the default drawing a recorded request that names no box
    of its own (`box`, written since 2026-11-11) was asked in, by its kind;
    None for a request of no box. A follow-up is its question's, which
    `facts` gives by the kind it follows."""
    kind = request.get("kind")
    if kind == "phrase":
        return "search_sentence" if request.get("coordinate") else "sentences"
    if kind == "docfield":
        return "settled" if request.get("parameter") in PLAN_FIELDS \
            else "document_fields"
    if kind == "search":
        return "beside" if request.get("shows") == NEAR else "search"
    if kind == "list":
        # the step that says how list entries are chosen (owner decision
        # 2026-11-12), the plan's years where the request names them
        return "plan_years" if request.get("step") == "plan_years" \
            else "settled_list"
    return {"transcribe": "figures", "work": "works", "find": "finds",
            "coord": "own_place", "check": "about", "names": "name",
            "compute": "compute"}.get(kind)


# Every id `step_of` can give, for the test that holds them to the default
# drawing.
STEPS = ("figures", "sentences", "settled", "works", "document_fields",
         "finds", "own_place", "beside", "search_sentence", "search", "about",
         "plan_years", "settled_list", "name", "compute")


def names_place(answer) -> bool:
    """Does an answer name a line of what its request showed: an address
    other than 0, or a find with one?"""
    def place(at) -> bool:
        return at not in (None, "", 0, "0")
    if not isinstance(answer, dict):
        return False
    if isinstance(answer.get("found"), list):
        return any(isinstance(entry, dict) and place(entry.get("at"))
                   for entry in answer["found"])
    return place(answer.get("at"))


# The finish reason of a reply that ended at its limit.
CUT_OFF = "length"


def _whole(value) -> Optional[int]:
    """*value* where it is a whole number (a token count), else None."""
    return value if isinstance(value, int) and not isinstance(value, bool) \
        else None


def _shown(request: dict) -> int:
    try:
        return int(request.get("chunks") or 0)
    except (TypeError, ValueError):
        return 0


def _list_shown(request: dict) -> Optional[int]:
    """How many entries the list has that a request shows, None where it
    shows none: as `light` noted it, else read from the request's message."""
    if "list_length" in request:
        return request["list_length"]
    try:
        payload, _ = json.JSONDecoder().raw_decode(request.get("user") or "")
    except ValueError:
        return None
    shown = payload.get("list") if isinstance(payload, dict) else None
    return len(shown) if isinstance(shown, list) else None


def light(events) -> list:
    """The requests among a trace's *events* as far as `facts` reads them,
    without putting any request back together (`requests.requests_of` does
    that, and holds every prompt and passage of a document for it): the
    notes of each, its answer, whether its reply could not be read, and how
    long the list is that its message shows. A harvest of many documents is
    counted from this."""
    out: list = []
    pieces: dict = {}
    before = None               # the event before, pieces aside
    for event in events:
        kind = str(event.get("t", ""))
        if kind == "piece":
            pieces[event.get("id")] = event.get("text")
            continue
        if kind == "error" and event.get("kind") == "unreadable" and out \
                and before is out[-1].get("_event") \
                and event.get("where") == out[-1]["kind"]:
            out[-1]["check"] = f"unreadable: {event.get('cause')}"
        before = event
        if not kind.endswith("_ask"):
            continue
        output = event.get("output")
        content = output.get("content") if isinstance(output, dict) else None
        answer = content if isinstance(content, str) and content.strip() \
            else None
        try:
            parsed = json.loads(answer) if answer else None
        except ValueError:
            parsed = None
        request = {key: value for key, value in event.items()
                   if key not in ("input", "output", "t", "kind")}
        request.update(kind=kind[:-4], answer=answer, check="",
                       finish=output.get("finish")
                       if isinstance(output, dict) else None,
                       answer_json=parsed if isinstance(parsed, (dict, list))
                       else None,
                       list_length=_list_in(event, pieces), _event=event)
        out.append(request)
    for request in out:
        request.pop("_event")
    return out


def _list_in(event: dict, pieces: dict) -> Optional[int]:
    """How many entries the list has in the message of a traced request,
    None where its message is no object with a list (`trace.sent`: a
    message that is a JSON object is traced by its keys, the long ones as
    references to pieces)."""
    given = event.get("input")
    for message in (given.get("messages") or ()) \
            if isinstance(given, dict) else ():
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        content = message.get("content")
        shown = None
        if isinstance(content, dict) and isinstance(content.get("json"),
                                                    dict):
            if "list" in (content.get("pieces") or {}):
                try:
                    shown = json.loads(
                        pieces.get(content["pieces"]["list"]) or "null")
                except ValueError:
                    shown = None
            else:
                shown = content["json"].get("list")
        elif isinstance(content, (str, dict)):
            text = content if isinstance(content, str) \
                else pieces.get(content.get("piece")) or ""
            try:
                payload, _ = json.JSONDecoder().raw_decode(text)
            except ValueError:
                payload = None
            shown = payload.get("list") if isinstance(payload, dict) \
                else None
        return len(shown) if isinstance(shown, list) else None
    return None


def after(positions, bound: int) -> int:
    """How many of *positions* lie beyond *bound*: the answers that came
    only after more than *bound* pieces (or attempts) and so would have
    come too late under it."""
    return sum(1 for position in positions if position > bound)


def facts(requests: list) -> dict:
    """What the requests of one trace say, counted once whatever the
    numbers asked about:

    - "requests": how many, and "steps": how many per box of the flow
      (the box a request names, else `step_of`);
    - "searches": one entry per search of a value's coordinate, in order:
      {"requests", "after" (pieces of its budget shown when it ended),
      "found" (its last request's answer names a place), "noted" (its
      requests say which pieces count)};
    - "docfields": the pieces shown when a request for a field the document
      has once found something, {"plain": [...], "listed": [...]} by
      whether the field has a list;
    - "read": {attempt: replies read at it}, "unreadable": {cause: replies
      that could not be read};
    - "follow": {kind of request: answers asked again};
    - "lists": the lengths of the lists that requests for an entry showed;
    - "replied": the requests that came back with a reason why the reply
      ended, and "cut_off" those that ended at their limit (finish
      "length"); "tokens": {"completion": the answer tokens of each request
      that reports them, "together": most prompt plus answer tokens of one
      request}.
    """
    steps: collections.Counter = collections.Counter()
    by_search: dict = {}
    shown_of: collections.Counter = collections.Counter()
    docfields: dict = {"plain": [], "listed": []}
    read: collections.Counter = collections.Counter()
    unreadable: collections.Counter = collections.Counter()
    follow: collections.Counter = collections.Counter()
    lists: list = []
    replied = cut_off = together = 0
    completion: list = []
    for request in requests:
        # Since 2026-11-11 a request names the box of the flow that asked it
        # (`box`); an older one is counted at the box of the default
        # drawing its kind stands for, a follow-up at its question's.
        step = request.get("box") or step_of(
            {**request, "kind": request.get("asked")}
            if request.get("kind") == "follow" and request.get("asked")
            else request)
        if step is not None:
            steps[step] += 1
        kind = request.get("kind")
        check = request.get("check") or ""
        if request.get("finish") is not None:
            replied += 1
            cut_off += request["finish"] == CUT_OFF
        spent = _whole(request.get("completion_tokens"))
        prompt = _whole(request.get("prompt_tokens"))
        if spent is not None:
            completion.append(spent)
            if prompt is not None:
                together = max(together, prompt + spent)
        if check.startswith("unreadable"):
            unreadable[check.partition(": ")[2] or "unknown"] += 1
        elif request.get("answer") is not None:
            try:
                read[int(request.get("attempt") or 1)] += 1
            except (TypeError, ValueError):
                read[1] += 1
        if kind == "search":
            by_search.setdefault(tuple(request.get(key) for key in SEARCH),
                                 []).append(request)
        elif kind == "docfield" and step == "document_fields":
            key = (request.get("doc"), request.get("parameter"))
            shown_of[key] += _shown(request)
            if names_place(request.get("answer_json")):
                listed = _list_shown(request) is not None
                docfields["listed" if listed else "plain"].append(
                    shown_of[key])
        elif kind == "follow":
            follow[str(request.get("asked") or "?")] += 1
        elif kind == "list" and not request.get("step"):
            shown = _list_shown(request)
            if shown is not None:
                lists.append(shown)
    searches = []
    for asked in by_search.values():
        noted = all("shows" in request for request in asked)
        searches.append({
            "requests": len(asked), "noted": noted,
            "after": sum(_shown(request) for request in asked
                         if not noted or request.get("shows") == FOUND),
            "found": names_place(asked[-1].get("answer_json"))})
    return {"requests": len(requests), "steps": dict(steps),
            "searches": searches, "docfields": docfields,
            "read": dict(read), "unreadable": dict(unreadable),
            "follow": dict(follow), "lists": lists, "replied": replied,
            "cut_off": cut_off,
            "tokens": {"completion": completion, "together": together}}


def joined(many: list) -> dict:
    """The facts of several traces as one."""
    out = {"requests": 0, "steps": collections.Counter(), "searches": [],
           "docfields": {"plain": [], "listed": []},
           "read": collections.Counter(),
           "unreadable": collections.Counter(),
           "follow": collections.Counter(), "lists": [], "replied": 0,
           "cut_off": 0, "tokens": {"completion": [], "together": 0}}
    for one in many:
        out["requests"] += one["requests"]
        out["searches"] += one["searches"]
        out["lists"] += one["lists"]
        out["replied"] += one.get("replied", 0)
        out["cut_off"] += one.get("cut_off", 0)
        spent = one.get("tokens") or {}
        out["tokens"]["completion"] += spent.get("completion", [])
        out["tokens"]["together"] = max(out["tokens"]["together"],
                                        spent.get("together", 0))
        for key in ("plain", "listed"):
            out["docfields"][key] += one["docfields"][key]
        for key in ("steps", "read", "unreadable", "follow"):
            out[key].update(one[key])
    return {**out, **{key: dict(out[key])
                      for key in ("steps", "read", "unreadable", "follow")}}


# The sentences of what the traces say, one template each with its numbers
# as {names}. A template whose count is its subject has a form for one and
# one for many.
SAID = {
    "searches": (
        "Of {n} search for an open dimension, {found} ended with an answer "
        "that gives a line number and {open} without one.",
        "Of {n} searches for an open dimension, {found} ended with an answer "
        "that gives a line number and {open} without one."),
    "after_budget": (
        "Those answers came after {least} to {most} shown chunks of the "
        "budget, half of them within {median}, {late} of them only after "
        "more than {budget}."),
    "after_all": (
        "Those answers came after {least} to {most} shown chunks, half of "
        "them within {median}, {late} of them only after more than "
        "{budget}."),
    "docfields": (
        "For fields asked once per document, {n} request found something, "
        "{late} of them only after more than {budget} shown chunks.",
        "For fields asked once per document, {n} requests found something, "
        "{late} of them only after more than {budget} shown chunks."),
    "listed": (
        "For fields asked once per document that have a list, {n} request "
        "found something, {late} of them only after more than {limit} shown "
        "chunks ({budget} times {factor}).",
        "For fields asked once per document that have a list, {n} requests "
        "found something, {late} of them only after more than {limit} shown "
        "chunks ({budget} times {factor})."),
    "per_search": (
        "The search sent {sent} requests.",
        "The {n} searches sent {sent} requests, {mean} each on average."),
    "follow": (
        "{n} answer did not pass the checks and was asked again, by kind of "
        "request: {listed}.",
        "{n} answers did not pass the checks and were asked again, by kind "
        "of request: {listed}."),
    "follow_none": "Every answer passed the checks, so none was asked again.",
    "read": (
        "{n} reply was read, {late} of them only after more than {replies} "
        "attempts. Attempt \u2192 replies read: {by_attempt}.",
        "{n} replies were read, {late} of them only after more than "
        "{replies} attempts. Attempt \u2192 replies read: {by_attempt}."),
    "lost": (
        "{n} reply could not be read, by cause: {listed}.",
        "{n} replies could not be read, by cause: {listed}."),
    # what a rule's counter says (`rules_say`)
    "cut_off": (
        "{n} reply of {total} ended cut off at its limit.",
        "{n} replies of {total} ended cut off at their limit."),
    "cut_off_none": (
        "The reply did not end cut off at its limit.",
        "None of the {n} replies ended cut off at its limit."),
    "longer": (
        "Of {n} reply, {late} had more than {limit} tokens; the longest "
        "had {longest} tokens.",
        "Of {n} replies, {late} had more than {limit} tokens; the longest "
        "had {longest} tokens."),
    "together": "The largest request used {together} tokens, prompt and "
                "reply together.",
    "attempts": (
        "{n} reply was read; {again} needed more than one attempt. Attempt "
        "\u2192 replies read: {by_attempt}.",
        "{n} replies were read; {again} needed more than one attempt. "
        "Attempt \u2192 replies read: {by_attempt}."),
}
# What `notes` says of traces written before a search noted its budget.
NOT_NOTED = (
    "These request logs were written before a search noted which of its "
    "chunks count toward its budget; the neighbouring chunks of a value and "
    "the chunks the model fetched itself do not. For them every chunk a "
    "search showed is counted, so an answer may seem to come later than it "
    "did within the budget.")


def _say(key: str, n: Optional[int] = None, **values) -> str:
    """The sentence *key* of SAID with its values written in: its form for
    one where the count *n* is 1, every whole number with its thousands
    marked."""
    form = SAID[key]
    if isinstance(form, tuple):
        form = form[0] if n == 1 else form[1]
    if n is not None:
        values["n"] = n
    return form.format(**{name: f"{value:,}" if isinstance(value, int)
                          else value for name, value in values.items()})


def _listed(counts: dict) -> str:
    """Names with their counts, the most first, each name as code."""
    return ", ".join(f"`{name}` {n:,}" for name, n
                     in sorted(counts.items(), key=lambda kv: -kv[1]))


def says(found: dict, numbers: dict) -> dict:
    """{number: [sentences]} of what the traces say about the numbers of the
    flow at the values *numbers* gives them, each sentence at the named
    number it measures. A number that is no whole number there says
    nothing, and a number the traces say nothing about has no entry."""
    def whole(name: str) -> Optional[int]:
        value = numbers.get(name)
        return value if isinstance(value, int) \
            and not isinstance(value, bool) else None

    out: dict = collections.defaultdict(list)
    searches = found["searches"]
    ended = [search["after"] for search in searches if search["found"]]
    budget, factor = whole("search_pieces"), whole("listed_field_factor")
    if budget is not None and searches:
        out["search_pieces"].append(_say(
            "searches", len(searches), found=len(ended),
            open=len(searches) - len(ended)))
        if ended:
            # Only where every search noted it are these the budget's.
            noted = all(search["noted"] for search in searches)
            out["search_pieces"].append(_say(
                "after_budget" if noted else "after_all", least=min(ended),
                most=max(ended), median=int(statistics.median(ended)),
                late=after(ended, budget), budget=budget))
    plain, listed = found["docfields"]["plain"], found["docfields"]["listed"]
    if budget is not None and plain:
        out["search_pieces"].append(_say(
            "docfields", len(plain), late=after(plain, budget),
            budget=budget))
    if budget is not None and factor is not None and listed:
        out["listed_field_factor"].append(_say(
            "listed", len(listed), late=after(listed, budget * factor),
            limit=budget * factor, budget=budget, factor=factor))
    if whole("search_per_request") is not None and searches:
        sent = sum(search["requests"] for search in searches)
        out["search_per_request"].append(_say(
            "per_search", len(searches), sent=sent,
            mean=f"{sent / len(searches):.1f}"))
    if whole("follow_ups") is not None and found["requests"]:
        asked = sum(found["follow"].values())
        out["follow_ups"].append(
            _say("follow", asked, listed=_listed(found["follow"]))
            if asked else _say("follow_none"))
    replies = whole("replies")
    if replies is not None and found["read"]:
        read = found["read"]
        attempts = [attempt for attempt, n in read.items()
                    for _ in range(n)]
        by_attempt = "; ".join(f"{attempt} \u2192 {n:,}"
                               for attempt, n in sorted(read.items()))
        out["replies"].append(_say(
            "read", len(attempts), late=after(attempts, replies),
            replies=replies, by_attempt=by_attempt))
        lost = sum(found["unreadable"].values())
        if lost:
            out["replies"].append(_say(
                "lost", lost, listed=_listed(found["unreadable"])))
    return dict(out)


def notes(found: dict) -> list:
    """What has to be said about how the traces were counted."""
    if any(not search["noted"] for search in found["searches"]):
        return [NOT_NOTED]
    return []


# What each rule's counter over the request log says: the rule -> its
# counters, each a sentence or two about the requests of the chosen harvest
# folder (owner request 2026-11-27, point 6). Only what a trace carries: how
# many replies ended cut off, how long the replies were against the rule's
# value, and at which attempt replies were read.
RULE_COUNTERS = {
    "least_answer_tokens": ("cut_off",),
    "max_tokens": ("cut_off", "longer", "together"),
    "cut_off": ("cut_off",),
    "retry_temperature_step": ("attempts",),
    "retry_temperature_most": ("attempts",),
    "retry_wait_s": ("attempts",),
    "retry_wait_most_s": ("attempts",),
    "retry_wait_growth": ("attempts",),
}
# The rules whose value a counter holds the replies against (the page sends
# their value in effect: `numbers` of `rules_say`).
COUNTED_AGAINST = ("max_tokens",)


def _counter(found: dict, counter: str, numbers: dict) -> list:
    """The sentences of one counter of *found*, none where the request log
    says nothing about it."""
    tokens = found.get("tokens") or {}
    if counter == "cut_off":
        total = found.get("replied", 0)
        if not total:
            return []
        cut = found.get("cut_off", 0)
        return [_say("cut_off", cut, total=total) if cut
                else _say("cut_off_none", total)]
    if counter == "longer":
        spent, limit = tokens.get("completion") or [], numbers.get(
            "max_tokens")
        if not spent or _whole(limit) is None:
            return []
        return [_say("longer", len(spent), limit=limit,
                     late=after(spent, limit), longest=max(spent))]
    if counter == "together":
        most = tokens.get("together", 0)
        return [_say("together", together=most)] if most else []
    read = found.get("read") or {}
    if counter == "attempts" and read:
        by_attempt = "; ".join(f"{attempt} \u2192 {n:,}"
                               for attempt, n in sorted(read.items()))
        out = [_say("attempts", sum(read.values()),
                    again=sum(n for attempt, n in read.items()
                              if attempt > 1), by_attempt=by_attempt)]
        lost = sum((found.get("unreadable") or {}).values())
        if lost:
            out.append(_say("lost", lost,
                            listed=_listed(found["unreadable"])))
        return out
    return []


def rules_say(found: dict, numbers: Optional[dict] = None) -> dict:
    """{rule: [sentences]} of what the requests of *found* say about the
    rules that have a counter (`RULE_COUNTERS`); *numbers* holds the value
    of each rule a count is made against (`COUNTED_AGAINST`). A rule the
    request log says nothing about has no entry."""
    out = {}
    for name, counters in RULE_COUNTERS.items():
        said = [sentence for counter in counters
                for sentence in _counter(found, counter, numbers or {})]
        if said:
            out[name] = said
    return out
