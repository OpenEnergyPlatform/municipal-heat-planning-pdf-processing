"""
specs.py: What the editor does with a profile's extraction spec.

No page and no file in here: text in, text out, so each promise the page makes
can be held to in a test without a server. The page keeps the parsed spec,
changes it and sends it back; what happens to it then is decided here.

The file is written in one fixed form (`dump`), the one `json.dumps` gives
with two spaces, in the line endings the file has. Both profile specs were
brought into that form once, so a save changes the lines an edit changed and
no others; a number the page sends back unchanged is written as the file has
it (`as_written`), because a browser does not tell `1.0` from `1`.

A spec is written only if the run's own loader takes it (`problem`,
`spec.load`). What an edit costs the next run is said with the run's own
functions and nothing else: the fingerprint of every question
(`spec.fingerprints`, in `changes`) and, where a harvest lies beside, the
documents whose stamps the edit makes stale (`runner.stale`, in `affected`).
An edit that takes something away (a field, a coordinate, an entry of a list,
a spelling) is written only after it is confirmed (`save`).

Author: Felix Vossel
"""
from __future__ import annotations

import copy
import difflib
import json
import re
from pathlib import Path
from typing import Optional

from .. import ontology, rules
from ..extraction import spec as spec_module
from ..extraction.spec import SpecError

# -- the one writing form ------------------------------------------------------

# A key a browser would move: an object key that is a whole number goes to the
# front of its object in JavaScript, so a spec with one cannot go through the
# page and keep its order.
_WHOLE_NUMBER = re.compile(r"^(?:0|[1-9][0-9]*)$")


def newline_of(raw: bytes) -> str:
    """The line ending a file is written in."""
    return "\r\n" if b"\r\n" in raw else "\n"


def parse(raw: bytes) -> dict:
    """The spec of a file's bytes; ValueError where they are no JSON object."""
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("the top level of a spec is an object")
    return data


def dump(data: dict, newline: str = "\n") -> str:
    """A spec as the editor writes it: two spaces, every character as it is
    typed, one line break at the end, in the file's line endings."""
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    return text if newline == "\n" else text.replace("\n", newline)


def as_written(old, new):
    """*new* with every number the edit left alone as the file writes it.

    A browser has one kind of number: it reads the file's `1.0` and sends
    back `1`, and written like that every factor of the spec would be a
    changed line. A number that equals the one at the same place of the
    file is therefore written as the file has it; one the edit changed or
    added is written as it was sent. Objects are matched by key, the fields
    of a spec by their `uri` (a copy or a removal moves the ones after it),
    any other list by position.
    """
    if isinstance(new, dict) and isinstance(old, dict):
        return {key: as_written(old.get(key), value)
                for key, value in new.items()}
    if isinstance(new, list) and isinstance(old, list):
        def uris(items) -> Optional[dict]:
            if items and all(isinstance(item, dict) and "uri" in item
                             for item in items):
                return {item["uri"]: item for item in items}
            return None
        known = uris(old) if uris(new) is not None else None
        if known is not None:
            return [as_written(known.get(item["uri"]), item) for item in new]
        return [as_written(old[position] if position < len(old) else None,
                           item) for position, item in enumerate(new)]
    number = (int, float)
    if isinstance(new, number) and isinstance(old, number)             and not isinstance(new, bool) and not isinstance(old, bool)             and new == old:
        return old
    return new


def _numbered_key(node, path: str = "spec") -> Optional[str]:
    """The path of the first object key that is a whole number, else None."""
    if isinstance(node, dict):
        for key, value in node.items():
            if _WHOLE_NUMBER.match(str(key)):
                return f"{path}.{key}"
            found = _numbered_key(value, f"{path}.{key}")
            if found:
                return found
    elif isinstance(node, list):
        for position, value in enumerate(node):
            found = _numbered_key(value, f"{path}[{position}]")
            if found:
                return found
    return None


# -- the check: the run's loader -----------------------------------------------

def problem(data) -> Optional[dict]:
    """{"where", "message"} of why the run would refuse this spec, None
    where it loads. The loader's own words: a refusal names the field."""
    numbered = _numbered_key(data)
    if numbered:
        return {"where": numbered,
                "message": "a key that is a whole number: a browser moves "
                           "such a key to the front of its object, so the "
                           "page cannot keep the order of the file"}
    try:
        spec_module.load(data)
    except SpecError as exc:
        where, _, message = str(exc).partition(": ")
        return {"where": where, "message": message}
    except Exception as exc:           # a shape the loader does not expect
        return {"where": "spec", "message": f"{type(exc).__name__}: {exc}"}
    return None


# -- what an edit changes for the run ------------------------------------------

REMAP, READ, APPEND, GONE = "remap", "read", "append", "gone"


def _prints(data) -> dict:
    """The fingerprints of a spec's questions, {} where it does not load."""
    try:
        return spec_module.fingerprints(spec_module.load(data))
    except Exception:
        return {}


def _lists_of(data: dict, key: str) -> Optional[tuple]:
    """(the list a key's answers come from, everything else that asks it) of
    an answer-space key, None where the spec has no such key.

    The list as {entry: its labels}; the rest is the raw block without that
    list, so two specs can be asked whether anything but the list moved.
    """
    parts = key.split("/")
    parameters = {p.get("uri"): p for p in data.get("parameters", [])
                  if isinstance(p, dict)}
    parameter = parameters.get(parts[1]) if len(parts) > 1 else None
    if parameter is None:
        return None
    if parts[0] == "value" and len(parts) == 2:
        block = {k: parameter.get(k) for k in ("vocabulary",
                                               "vocabulary_dynamic")}
    elif parts[0] == "axis" and len(parts) == 3:
        block = spec_module.axes_of(data, parameter).get(parts[2])
        if not isinstance(block, dict):
            return None
    else:
        return None
    rest = {k: v for k, v in block.items() if k != "vocabulary"}
    return _entries(block.get("vocabulary")), rest


def _entries(raw) -> dict:
    """{entry: (labels, what else the entry says)} of a list in either
    form."""
    out: dict = {}
    for uri, entry in (raw or {}).items() if isinstance(raw, dict) else ():
        if isinstance(entry, dict):
            labels = [entry.get("label")] + list(entry.get("spellings")
                                                 or [])
            said = {k: v for k, v in entry.items()
                    if k not in ("label", "spellings", "note")}
        else:
            labels, said = list(entry or []), {}
        out[uri] = (labels, said)
    return out


def _grew(old: dict, new: dict, key: str) -> bool:
    """Whether an answer space only gained: every entry it had is still
    there with all its labels and its meaning, and nothing but the list
    changed. That is the case `--remap` exists for."""
    before, after = _lists_of(old, key), _lists_of(new, key)
    if before is None or after is None or before[1] != after[1]:
        return False
    for uri, (labels, said) in before[0].items():
        if uri not in after[0]:
            return False
        now_labels, now_said = after[0][uri]
        if said != now_said or not set(labels) <= set(now_labels) \
                or labels[:1] != now_labels[:1]:
            return False
    return True


def _by_addition(old: dict, new: dict, before: dict, after: dict) -> set:
    """The keys that moved only because the spec gained fields, by the rule
    of the pass that appends a field (`topup_parameter.addition`): the keys
    the new fields own, and a question no field owns that reads as it did
    once the new fields are taken out again."""
    from ..extraction import topup_parameter as appending
    known = set(_by_uri(old))
    try:
        loaded = spec_module.load(new)
    except Exception:
        return set()
    gained = [p for p in loaded.parameters if p.uri not in known]
    if not gained or not before:
        return set()
    out: set = set()
    for parameter in gained:
        out |= appending.owned_keys(parameter.uri, after)
    without = spec_module.fingerprints(appending.without(loaded, gained))
    out |= {key for key in appending.SHARED_KEYS
            if key in after and without.get(key) == before.get(key)}
    return out


def _effect(key: str, state: str, old: dict, new: dict,
            added: bool) -> tuple:
    """(effect, the sentence the page shows) of one moved key, in the terms
    of the passes a run has for it. *added*: only a gained field moved it."""
    kind = key.split("/")[0]
    if state == "gone":
        return GONE, ("the spec no longer asks this: a document stamped "
                      "with it is stale until it is harvested again "
                      "(--force-stale)")
    if added:
        if kind == "parameter":
            return APPEND, ("a new field: --top-up-parameters searches each "
                            "stored document for it alone and appends its "
                            "rows")
        if kind == "slot":
            return APPEND, ("moved only because the spec gained a field: "
                            "answered by the pass that appends it "
                            "(--top-up-parameters)")
        return APPEND, ("belongs to the new field: answered by the pass "
                        "that appends it (--top-up-parameters)")
    if kind == "parameter":
        return READ, ("what this field asks changed: its documents are "
                      "stale until they are harvested again (--force-stale)")
    if kind in ("axis", "value"):
        if state == "new":
            return READ, ("a stored document was not asked this: --top-up "
                          "asks it of the stored values"
                          if kind == "axis" else
                          "a stored document was not asked this list and is "
                          "stale in this key")
        if _grew(old, new, key):
            return REMAP, "the list grew: --remap settles it without a model"
        if kind == "axis":
            return READ, ("the question or an entry of this coordinate "
                          "changed: --remap maps the stored wordings onto "
                          "the list without a model, --top-up asks the "
                          "coordinate again (a coordinate of the frame "
                          "needs --force-stale)")
        return READ, ("an entry of this field's own list changed: --remap "
                      "maps the stored wordings onto the list without a "
                      "model; a wording it cannot place leaves the document "
                      "stale")
    if key == "slot/parameter":
        return READ, ("the question that assigns a value to a field, or the "
                      "fields it offers, changed: stored documents are "
                      "stale until they are harvested again (--force-stale)")
    if key == "slot/unit":
        return READ, ("the unit question or the units it offers changed: "
                      "--top-up asks the unit of the stored values again")
    return READ, "a stored document is stale in this key"


def changes(old: dict, new: dict) -> list:
    """What an edit changes for the run: one entry per question whose
    fingerprint moved, [] where it moved none.

    The keys are the stamp's (`spec.fingerprints`), in the order of the new
    spec, a key the new spec no longer has last.
    """
    before, after = _prints(old), _prints(new)
    added = _by_addition(old, new, before, after)
    out: list = []
    for key in list(after) + [k for k in before if k not in after]:
        if before.get(key) == after.get(key):
            continue
        state = ("new" if key not in before
                 else "gone" if key not in after else "changed")
        effect, text = _effect(key, state, old, new, key in added)
        out.append({"key": key, "state": state, "effect": effect,
                    "text": text, "documents": None})
    return out


def name_of(stamp: Path) -> str:
    """The document a stamp file belongs to."""
    name = stamp.name
    return name[:-len(".stamp.json")] if name.endswith(".stamp.json") \
        else stamp.stem


def affected(stamps: list, old: dict, new: dict) -> dict:
    """{key: [documents]} an edit makes stale: the documents whose stamp is
    current in that key under the spec on disk and not under the edited one,
    asked of the run's own comparison (`runner.stale`)."""
    from ..extraction import runner            # heavy, and only needed here
    before, after = _prints(old), _prints(new)
    out: dict = {}
    for stamp in stamps:
        was = set(runner.stale(Path(stamp), before))
        for key in runner.stale(Path(stamp), after):
            if key not in was:
                out.setdefault(key, []).append(name_of(Path(stamp)))
    return out


# -- what an edit takes away ---------------------------------------------------

def _labels(entry) -> list:
    if isinstance(entry, dict):
        return [entry.get("label")] + list(entry.get("spellings") or [])
    return list(entry or []) if isinstance(entry, list) else []


def _gone_from_list(where: str, old, new) -> list:
    """What a list lost: entries, and names or spellings of entries it
    still has."""
    out: list = []
    for uri, entry in (old or {}).items() if isinstance(old, dict) else ():
        if not isinstance(new, dict) or uri not in new:
            out.append(f"entry {uri} of {where}")
            continue
        kept = set(map(str, _labels(new[uri])))
        for position, label in enumerate(_labels(entry)):
            if str(label) not in kept:
                what = "name" if position == 0 else "spelling"
                out.append(f"{what} {label!r} of entry {uri} of {where}")
    return out


def _by_uri(data: dict) -> dict:
    return {p.get("uri"): p for p in data.get("parameters", [])
            if isinstance(p, dict)} if isinstance(data, dict) else {}


def removed(old: dict, new: dict) -> list:
    """What the edited spec no longer has that the spec on disk has, in
    words: fields, coordinates, entries of lists, names and spellings, units,
    and the blocks of what a document settles and of its works. A shared
    dimension is held field by field, as each field asks it.

    A changed text is no removal. These are the things a harvest was read
    against or asked through, so taking one away is confirmed before it is
    written.
    """
    out: list = []
    old, new = spec_module.expanded(old), spec_module.expanded(new)
    now = _by_uri(new)
    for uri, parameter in _by_uri(old).items():
        if uri not in now:
            out.append(f"field {uri}")
            continue
        other = now[uri]
        for key in ("vocabulary", "beside"):
            out += _gone_from_list(f"field {uri}" if key == "vocabulary"
                                   else f"field {uri} (beside)",
                                   parameter.get(key), other.get(key))
        for unit in (parameter.get("units_accepted") or {}):
            if unit not in (other.get("units_accepted") or {}):
                out.append(f"unit {unit!r} of field {uri}")
        axes, other_axes = parameter.get("axes") or {}, other.get("axes") or {}
        for name, axis in axes.items():
            if name not in other_axes:
                out.append(f"coordinate {name} of field {uri}")
                continue
            where = f"coordinate {uri}.{name}"
            for key in ("vocabulary", "beside"):
                out += _gone_from_list(where if key == "vocabulary"
                                       else f"{where} (beside)",
                                       (axis or {}).get(key),
                                       (other_axes[name] or {}).get(key))
            kept = set(other_axes[name].get("enum") or [])
            out += [f"choice {choice!r} of {where}"
                    for choice in (axis or {}).get("enum") or []
                    if choice not in kept]
    for key in (old.get("plan_fields") or {}):
        if key not in (new.get("plan_fields") or {}):
            out.append(f"what a document settles: {key}")
    if old.get("works") is not None:
        if new.get("works") is None:
            out.append("the list of other works")
        else:
            kept = (new["works"].get("fields") or {})
            out += [f"question for {uri} of the list of other works"
                    for uri in (old["works"].get("fields") or {})
                    if uri not in kept]
    for key in ("parameter_question", "unit_question"):
        if old.get(key) is not None and new.get(key) is None:
            out.append(f"the question {key}")
    return out


# -- the report of a check, and a save -----------------------------------------

NO_HARVEST = ("no harvest folder was given (--harvest), so the documents an "
              "edit makes stale are not counted")
NO_STAMPS = ("the harvest folder holds no stamp (*.stamp.json), so the "
             "documents an edit makes stale are not counted")


def judge(old_raw: bytes, data: dict, stamps: Optional[list] = None,
          snapshot: Optional[dict] = None, name: str = "extraction_spec.json"
          ) -> dict:
    """Everything the page shows after "Check", for the spec *data* against
    the file's bytes *old_raw*; nothing is written.

    *stamps* are the stamp files of a harvest, None where the editor was
    given none; *snapshot* the profile's ontology snapshot, for the notes on
    definitions that differ from it.
    """
    try:
        old = parse(old_raw)
    except (ValueError, UnicodeDecodeError):
        old = {}
    data = as_written(old, data)
    error = problem(data)
    moved = changes(old, data) if error is None else []
    note = None
    if stamps is None:
        note = NO_HARVEST
    elif not stamps:
        note = NO_STAMPS
    elif moved:
        hit = affected(stamps, old, data)
        for change in moved:
            change["documents"] = sorted(hit.get(change["key"], []))
    newline = newline_of(old_raw)
    before = old_raw.decode("utf-8", errors="replace").replace("\r\n", "\n")
    after = dump(data)
    diff = list(difflib.unified_diff(
        before.splitlines(), after.splitlines(),
        f"a/{name}", f"b/{name}", lineterm="", n=2))
    body = [line for line in diff if not line.startswith(("+++", "---"))]
    return {"ok": error is None, "error": error, "changes": moved,
            "documents_note": note, "removed": removed(old, data),
            "notes": notes(data, snapshot) if snapshot else [],
            "lines": {"added": sum(line.startswith("+") for line in body),
                      "removed": sum(line.startswith("-") for line in body)},
            "diff": "\n".join(diff), "text": dump(data, newline)}


def save(old_raw: bytes, data: dict, *, confirm: bool = False,
         stamps: Optional[list] = None, snapshot: Optional[dict] = None,
         name: str = "extraction_spec.json") -> tuple:
    """(what the page is told, the bytes to write or None).

    Bytes come back only for a spec the loader takes, and for one that takes
    something away only with *confirm*. The caller writes them; this decides.
    """
    report = judge(old_raw, data, stamps, snapshot, name)
    text = report.pop("text")
    if not report["ok"]:
        return {"saved": False, "reason": "check", **report}, None
    if report["removed"] and not confirm:
        return {"saved": False, "reason": "confirm", **report}, None
    return {"saved": True, **report}, text.encode("utf-8")


# -- copies and removals -------------------------------------------------------

class Refused(ValueError):
    """An operation the editor does not carry out; `where` names the place."""

    def __init__(self, where: str, message: str):
        super().__init__(f"{where}: {message}")
        self.where, self.message = where, message

    def said(self) -> dict:
        return {"where": self.where, "message": self.message}


def _new_key(where: str, key, taken) -> str:
    key = str(key or "").strip()
    if not key:
        raise Refused(where, "a copy needs a key of its own")
    if any(char.isspace() for char in key) or "/" in key:
        raise Refused(where, f"{key!r} cannot be a key: no blank and no "
                             f"slash, a stamp names a question by "
                             f"<field>/<coordinate>")
    if key in taken:
        raise Refused(where, f"{key!r} is taken already")
    return key


def _field(data: dict, uri: str) -> tuple:
    for position, parameter in enumerate(data.get("parameters") or []):
        if isinstance(parameter, dict) and parameter.get("uri") == uri:
            return position, parameter
    raise Refused(f"field {uri}", "the spec has no such field")


def _after(mapping: dict, key: str, new_key: str, value) -> dict:
    """*mapping* with *new_key* right after *key*."""
    out: dict = {}
    for name, held in mapping.items():
        out[name] = held
        if name == key:
            out[new_key] = value
    return out


def copy_field(data: dict, uri: str, key: str) -> dict:
    """The spec with a copy of a field under a new key, right after it: all
    its coordinates and lists, and no example, because an example is a
    passage of a document with the values it states and a field has its
    own."""
    out = copy.deepcopy(data)
    position, original = _field(out, uri)
    key = _new_key(f"field {uri}", key, _by_uri(out))
    made = {name: value for name, value in copy.deepcopy(original).items()
            if name != "example"}
    made["uri"] = key
    out["parameters"].insert(position + 1, made)
    return out


def copy_coordinate(data: dict, uri: str, name: str, key: str) -> dict:
    """The spec with a copy of a coordinate of a field under a new name,
    right after it, the field's own (a copy of a shared dimension is no
    longer shared), and beside its original in the order of the questions
    with what the order says of the original."""
    out = copy.deepcopy(data)
    _, parameter = _field(out, uri)
    axes = parameter.get("axes") or {}
    if name not in axes:
        raise Refused(f"coordinate {uri}.{name}",
                      "the field has no such coordinate")
    key = _new_key(f"coordinate {uri}.{name}", key, axes)
    asked = spec_module.axes_of(out, parameter).get(name, axes[name])
    parameter["axes"] = _after(axes, name, key, copy.deepcopy(asked))
    coordinates = out.get("coordinates")
    for listed in spec_module.COORDINATE_KEYS:
        members = (coordinates.get(listed) if isinstance(coordinates, dict)
                   else None)
        if isinstance(members, list) and name in members \
                and key not in members:
            members.insert(members.index(name) + 1, key)
    return out


def _prune_coordinates(data: dict) -> None:
    """Takes out of the order of the questions every coordinate no field
    has any more, and out of the shared dimensions every one no field asks:
    the loader refuses both."""
    known = {name for parameter in data.get("parameters") or []
             if isinstance(parameter, dict)
             for name in (parameter.get("axes") or {})}
    types = type_settings(data)
    numeric = any(isinstance(p, dict)
                  and (types.get(p.get("value_type", "float")) or {})
                  .get("units")
                  for p in data.get("parameters") or [])
    if data.get("unit_question") and numeric:
        known.add(spec_module.UNIT)
    coordinates = data.get("coordinates")
    if isinstance(coordinates, dict):
        for listed in spec_module.COORDINATE_KEYS:
            if isinstance(coordinates.get(listed), list):
                coordinates[listed] = [c for c in coordinates[listed]
                                       if c in known]
    shared = data.get("shared_axes")
    if isinstance(shared, dict):
        asked = {name for parameter in data.get("parameters") or []
                 if isinstance(parameter, dict)
                 for name, axis in (parameter.get("axes") or {}).items()
                 if axis == spec_module.SHARED}
        for name in [n for n in shared if n not in asked]:
            del shared[name]
        if not shared:
            del data["shared_axes"]


def _list_of(data: dict, uri: str, coordinate: Optional[str],
             which: str) -> tuple:
    """(the block that holds a list, the list) of a field or a
    coordinate."""
    if which not in ("vocabulary", "beside"):
        raise Refused(f"field {uri}", f"{which!r} is no list")
    _, parameter = _field(data, uri)
    where = f"field {uri}"
    block = parameter
    if coordinate is not None:
        block = spec_module.axes_of(data, parameter).get(coordinate)
        where = f"coordinate {uri}.{coordinate}"
        if not isinstance(block, dict):
            raise Refused(where, "the field has no such coordinate")
    listed = block.get(which)
    if not isinstance(listed, dict):
        raise Refused(where, f"has no {which}")
    return where, listed


def remove(data: dict, kind: str, **named) -> dict:
    """The spec without one thing: a field, a coordinate, an entry of a
    list, a spelling, something a document settles, or the works block.

    Nothing is written here. What follows from a removal goes with it, so
    the result still loads: a coordinate no field has any more leaves the
    order of the questions, a shared dimension no field asks any more goes,
    and a question the works block asks of a removed field leaves the
    block.
    """
    out = copy.deepcopy(data)
    if kind == "field":
        position, _ = _field(out, named.get("field"))
        del out["parameters"][position]
        fields = (out.get("works") or {}).get("fields")
        if isinstance(fields, dict):
            fields.pop(named.get("field"), None)
        _prune_coordinates(out)
    elif kind == "coordinate":
        uri, name = named.get("field"), named.get("coordinate")
        _, parameter = _field(out, uri)
        if name not in (parameter.get("axes") or {}):
            raise Refused(f"coordinate {uri}.{name}",
                          "the field has no such coordinate")
        del parameter["axes"][name]
        _prune_coordinates(out)
    elif kind in ("entry", "spelling"):
        where, listed = _list_of(out, named.get("field"),
                                 named.get("coordinate"),
                                 named.get("list") or "vocabulary")
        entry = named.get("entry")
        if entry not in listed:
            raise Refused(where, f"has no entry {entry!r}")
        if kind == "entry":
            del listed[entry]
        else:
            spelling = named.get("spelling")
            held = listed[entry]
            rest = held.get("spellings") if isinstance(held, dict) \
                else held[1:] if isinstance(held, list) else None
            if not isinstance(rest, list) or spelling not in rest:
                raise Refused(where, f"entry {entry!r} has no spelling "
                                     f"{spelling!r}; its name is changed, "
                                     f"not removed")
            if isinstance(held, dict):
                held["spellings"].remove(spelling)
            else:
                del held[1 + rest.index(spelling)]
    elif kind == "plan_field":
        fields = out.get("plan_fields")
        key = named.get("key")
        if not isinstance(fields, dict) or key not in fields:
            raise Refused("what a document settles",
                          f"the spec has no {key!r}")
        del fields[key]
        if not fields:
            del out["plan_fields"]
    elif kind == "works":
        if out.pop("works", None) is None:
            raise Refused("the list of other works", "the spec has none")
    else:
        raise Refused("remove", f"{kind!r} is nothing the editor removes")
    return out


# -- the ontology snapshot beside the spec -------------------------------------

def _folded(text) -> str:
    return " ".join(str(text or "").split())


def _all_lists(data: dict):
    """(where, the uri of the field or None, the coordinate or None, list
    key, the list) for every closed list of the spec: a shared dimension's
    once, where "shared.<name>"."""
    for parameter in data.get("parameters") or []:
        if not isinstance(parameter, dict):
            continue
        uri = parameter.get("uri")
        for key in ("vocabulary", "beside"):
            if isinstance(parameter.get(key), dict):
                yield f"{uri}", uri, None, key, parameter[key]
        for name, axis in (parameter.get("axes") or {}).items():
            for key in ("vocabulary", "beside"):
                if isinstance(axis, dict) and isinstance(axis.get(key), dict):
                    yield f"{uri}.{name}", uri, name, key, axis[key]
    shared = data.get("shared_axes")
    for name, axis in (shared.items() if isinstance(shared, dict) else ()):
        for key in ("vocabulary", "beside"):
            if isinstance(axis, dict) and isinstance(axis.get(key), dict):
                yield f"shared.{name}", None, name, key, axis[key]


def pin(data: dict, snapshot: dict) -> dict:
    """{entry: the snapshot's term} for every entry of the spec's lists that
    is a term of the profile's ontology snapshot."""
    terms = snapshot.get("terms") or {}
    out: dict = {}
    for _where, _uri, _name, _key, listed in _all_lists(data):
        for entry in listed:
            term = terms.get(ontology.identifier(entry) or "")
            if term is not None and entry not in out:
                out[entry] = _term(ontology.identifier(entry), term)
    return out


def ontology_lists(snapshot: Optional[dict], profile=None) -> dict:
    """What the Spec tab shows of where the spec's lists come from: each
    list of the profile's sources with the root it is drawn from, the root's
    label and definition and the terms the snapshot carries under it
    ({"sets": {name: {"root", "kind", "label", "definition", "members"}}}),
    which dimension the sources say draws from which list
    ({"axis_sets": {dimension: list name}}), and each of those terms as the
    snapshot has it, with the terms it stands under, so the page can list
    them under their root and put them into a list of the spec
    ({"terms": {identifier: {"id", "label", "definition", "alt_labels",
    "deprecated", "parents"}}}). Empty where the profile has no
    snapshot."""
    from .. import sources as sources_module
    if not snapshot:
        return {"sets": {}, "axis_sets": {}, "terms": {}}
    made = sources_module.load(profile) if profile is not None \
        else sources_module.Sources()
    terms = snapshot.get("terms") or {}
    held = snapshot.get("sets") or {}
    out: dict = {}
    listed: dict = {}
    for name, one in (made.lists or {}).items():
        root = ontology.identifier(one.get("root")) or ""
        term = terms.get(root) or {}
        members = sorted(held.get(name) or [])
        out[name] = {"root": root, "kind": one.get("kind"),
                     "label": term.get("label"),
                     "definition": term.get("definition"),
                     "members": members}
        for key in members:
            if key in terms and key not in listed:
                listed[key] = {**_term(key, terms[key]),
                               "parents": list(terms[key].get("parents")
                                               or [])}
    return {"sets": out, "axis_sets": dict(made.axis_lists or {}),
            "terms": listed}


def _term(key: str, term: dict) -> dict:
    return {"id": key, "label": term.get("label"),
            "definition": term.get("definition"),
            "alt_labels": list(term.get("alt_labels") or []),
            "deprecated": bool(term.get("deprecated"))}


def notes(data: dict, snapshot: dict) -> list:
    """Where the spec's definition of an entry is not the snapshot's, one
    note per entry and list: the rule and the line of the profile check
    (`ontology.definition_differences`, `ontology.definition_note`), said
    for every place and not once per class, so the page can mark the row."""
    terms = snapshot.get("terms") or {}
    out: list = []
    for where, _uri, _name, key, listed in _all_lists(data):
        if key != "vocabulary":
            continue
        for entry, held in listed.items():
            name = ontology.identifier(entry)
            term = terms.get(name or "")
            if term is None:
                continue
            theirs = _folded(term.get("definition"))
            ours = _folded(held.get("definition")
                           if isinstance(held, dict) else "")
            if not theirs or ours == theirs:
                continue
            kind = ontology.REWRITTEN if ours else ontology.PIN_ONLY
            out.append({"where": where, "id": entry, "kind": kind,
                        "text": ontology.definition_note(
                            (where, name, kind, ours, theirs)).strip()})
    return out


def terms(snapshot: dict, query: str, limit: int = 50) -> dict:
    """The terms of the snapshot whose identifier, label and alternative
    labels together contain every word of *query*, for choosing a new
    entry: {"terms", "total"}."""
    wanted = str(query or "").casefold().strip()
    found: list = []
    for key, term in (snapshot.get("terms") or {}).items():
        said = " ".join([key, term.get("label") or ""] + list(
            term.get("alt_labels") or [])).casefold()
        if all(word in said for word in wanted.split()):
            found.append(_term(key, term))
    # A label that starts with the words first, then by label.
    found.sort(key=lambda t: (not str(t["label"] or "").casefold()
                              .startswith(wanted),
                              str(t["label"] or "").casefold(), t["id"]))
    return {"terms": found[:max(1, int(limit))], "total": len(found)}


# -- the form: the keys `spec.py` reads, each with what the page says of it ---

# What the form says of each key, for someone who edits the spec, not the
# code: the comments at the fields of `spec.py` are written for the code.
HELP = {
    ("spec", "_comment"): (
        "A note for the people who edit the spec. No request shows it and "
        "no stamp depends on it, so changing it costs nothing. Empty: "
        "there is no note."),
    ("spec", "parameter_question"): (
        "The line of the request that asks which field a value belongs to. "
        "Every request that finds a value shows it beside the list of "
        "fields. It must not be empty, because without it the run cannot "
        "tell the fields apart. Changing it changes how every value is "
        "assigned."),
    ("spec", "unit_question"): (
        "The line of the request that asks in which of a field's accepted "
        "units a number is printed. It is shown with the units of every "
        "field of numbers. It must not be empty as soon as the spec has a "
        "field of numbers; without such a field it is not used."),
    ("coordinates", "order"): (
        "The order in which the dimensions of a value are asked, one "
        "request each. Every dimension of the spec stands in it once; a "
        "dimension that is missing makes the spec invalid. The rule "
        "`coordinate_order` may put some of them first."),
    ("coordinates", "own_passage"): (
        "The dimensions that are stated only where the value stands, such "
        "as what a number counts. They are asked again with the lines "
        "around the value and are never searched for elsewhere in the "
        "document. A dimension cannot be here and in `own_value`."),
    ("coordinates", "own_value"): (
        "The dimensions that are printed with the number itself, such as "
        "\"ca.\" or \"bis zu\". They are read once with the value and never "
        "asked again; \"not stated\" is then the answer that nothing "
        "qualifies the number. A dimension cannot be here and in "
        "`own_passage`."),
    ("coordinates", "frame"): (
        "The dimensions that make up the frame of a value, normally its "
        "scenario and its year. The document's base and target years refer "
        "to this pair, and every value is asked its own scenario and "
        "year."),
    ("parameter", "uri"): (
        "The key of the field. It names the field in every stamp and in "
        "every row of a harvest, so changing it makes the harvests that "
        "name the old key stale."),
    ("parameter", "label"): (
        "The name of the field as a request shows it to the model. A "
        "clear name helps the model assign a value to the right field."),
    ("parameter", "description"): (
        "What a value of this field is, in the words of the ontology. "
        "This is the definition that requests show where the short "
        "description is not used. It needs at least as many words as "
        "the rule `description_least_words` says, or the Spec is "
        "refused."),
    ("parameter", "brief"): (
        "What a value of this field is, in one paragraph. Most requests "
        "show this short description instead of the full definition. "
        "Empty: the requests show the full description."),
    ("parameter", "value_type"): (
        "What a value of this field is. float and int are numbers, with "
        "or without decimals, and need a target unit and accepted units. "
        "text is the document's own words. category is one entry of a "
        "list, which the model must choose from. A value type of the "
        "Spec's own (under Value types) says the same with its settings."),
    ("parameter", "checks"): (
        "Your own checks of the answers of this field: where a condition "
        "holds, the answer is refused and asked again with its sentence, "
        "as the flow's own check does. They can only refuse more and "
        "never accept what the fixed checks refuse; their refusals are "
        "counted under check:<name>. Empty: no check of its own."),
    ("parameter", "once_per_document"): (
        "Checked: the field is asked once per document, with the title page "
        "and the chunks a search finds best for it. Use this for a field a "
        "document states once, such as its title, its authors or its "
        "organisation. Not checked: the field is asked in every chunk, "
        "which finds every value but costs a request per chunk."),
    ("parameter", "takes_group"): (
        "Checked: a value stated for a group (\"all scenarios\") becomes "
        "one row for each member the document names. Use this for years, "
        "regions and types. Not checked: the words of the group stay as "
        "they stand, as is right for a description. Unset: the rule "
        "`default_takes_group` decides."),
    ("parameter", "merged"): (
        "For a field of free text that is the name the document gives "
        "something, such as a scenario: the names that mean the same thing "
        "become one entry of the document's list. The text of this key is "
        "the kind of thing that is named. Empty: the field is not a name "
        "and builds no list."),
    ("parameter", "vocabulary_dynamic"): (
        "Checked: the list of this field is closed but differs from "
        "document to document, so the profile fills it in before the "
        "harvest. Not checked: the list is the one written in the spec."),
    ("parameter", "unit_target"): (
        "The unit that every value of this field of numbers is converted "
        "into. Each accepted unit says by which factor it converts. A "
        "field of numbers needs a target unit; a field of another type "
        "has none."),
    ("parameter", "integrated"): (
        "Checked: the unit is an amount over a period, such as a "
        "consumption in MWh/a, and a number printed without its period is "
        "flagged as having left something out. Not checked: the unit is "
        "a rate, such as a power in MW, which has no period to leave "
        "out. A checked field needs `names_period` on every unit."),
    ("parameter", "units_accepted"): (
        "The units in which a number of this field may be printed, each "
        "with its factor for converting into the target unit. The model "
        "chooses one of these entries for every number, with the quote "
        "that shows the unit."),
    ("parameter", "example"): (
        "A real passage of a document with the values it states. Requests "
        "for this field show it as their example, and the run's golden "
        "test uses it. Every field needs one."),
    ("axis", "question"): (
        "The one line that a request asks for this dimension. Each "
        "dimension is asked in a line of its own, so the model cannot skip "
        "it among others."),
    ("axis", "required"): (
        "Checked: a value without this dimension is refused. Not "
        "checked: the value is kept without this dimension."),
    ("axis", "several"): (
        "Checked: a value that the document states for several entries "
        "of the list becomes one row for each entry, so \"Fernwärme + "
        "Gas-NT\" is read once for Fernwärme and once for Gas. Not "
        "checked: such a value gets one entry only."),
    ("axis", "merged"): (
        "For a dimension of free text that is the name the document gives "
        "something, such as a scenario: a value stated for several names "
        "becomes one row per name. Which names mean the same thing is "
        "asked while the document is read. Empty: the dimension is an "
        "ordinary one."),
    ("axis", "keep"): (
        "The entry of this dimension's list that a value must have to "
        "count as a value of its field, such as \"scenario year\" for a "
        "year or \"this publication\" for an author. Only a value read "
        "with this entry goes into the graph; a value read with another "
        "entry, or whose entry stayed open, stays in the harvest only. A "
        "step with the condition \"follows a dimension that found the "
        "value does not belong to its field\" stops asking such a value "
        "further. Empty: every entry counts."),
    ("axis", "derive"): (
        "Decides this dimension where no request read it: its entry "
        "follows from the unit the number is printed in, or holds where "
        "a condition about the reading is met. The dimension is asked "
        "first, and only an unanswered one is derived (rule "
        "`derive_from_unit`). Empty: the dimension is only asked."),
    ("entry", "label"): (
        "The name of the entry. This is what the model is offered in the "
        "list and answers with, so it should be the name a reader would "
        "give the entry."),
    ("entry", "spellings"): (
        "Other ways in which a document writes this entry. A stored "
        "wording is mapped onto the entry by them. Empty: only the "
        "label is known."),
    ("entry", "definition"): (
        "What the ontology says that the entry means, in one sentence. "
        "A request shows it with the list, whole. Empty: the entry is "
        "shown by its name."),
    ("entry", "gloss"): (
        "One line in the language of the profile that says what the entry "
        "means. It is shown instead of the definition and written once by "
        "the model from the definition. Empty: the definition is shown."),
    ("entry", "group"): (
        "The group the entry belongs to. Empty: the entry is in no "
        "group."),
    ("unit", "factor"): (
        "The factor by which a number in this unit is multiplied to give "
        "the field's target unit, so 1 means that the unit is the target "
        "unit itself."),
    ("unit", "names_period"): (
        "Checked: the unit names a period, such as \"MWh/a\" or \"t per "
        "year\". Not checked: it is a plain amount, such as \"MWh\". "
        "Every unit of a field whose `integrated` is checked must say "
        "which of the two it is."),
    ("unit", "target"): (
        "The unit this unit converts into where that is not the field's "
        "target unit, such as an emission factor in g CO2/kWh, which has "
        "no factor onto tonnes. A unit the ontology does not know keeps "
        "the value in the harvest and out of the graph. Empty: the "
        "field's target unit."),
    ("plan_field", "name"): (
        "The name that a request shows for this field of the whole "
        "document."),
    ("plan_field", "means"): (
        "What this field is, as a request shows it. The model reads it to "
        "know what to look for once for the whole document."),
    ("plan_field", "sentence"): (
        "A sentence as the document would print it. The chunks that the "
        "field is asked over are found with this search sentence, so it "
        "should sound like the document and not like a question."),
    ("plan_field", "kind"): (
        "What this field of the whole document is: the settings that hold "
        "for every value, shown beside them, or a year of the document's "
        "own. Empty: settings, base_year and target_year say it by their "
        "key; any other key must say it."),
    ("plan_field", "state"): (
        "For a year: the state of the document it is the year of, such as "
        "base or target. Empty: the state in the key (base_year, "
        "target_year)."),
    ("plan_field", "of"): (
        "Which stored values have this year: a dimension and an entry of "
        "its list, such as scenario = status_quo. Only a later run over a "
        "stored harvest (--top-up, --top-up-open) reads it. A run that "
        "reads the document asks the model for the year."),
    ("works", "name"): (
        "The name that a request shows for another work, such as a study "
        "or a plan that the document presents, compares or cites."),
    ("works", "means"): (
        "What counts as another work, as a request shows it. The model "
        "uses it to tell a line that speaks of another work from a line "
        "of this publication."),
    ("works", "fields"): (
        "What is asked at the line of a new work: each entry is a field "
        "and the question that asks it, such as the title or the "
        "organisation of the work."),
    ("value_type", "answer"): (
        "How the answer is given: a number, an entry of the field's list, "
        "or the words the document uses."),
    ("value_type", "in_quote"): (
        "How the answer is found in its quote, one of the two fixed "
        "checks: a number as a printed number of its own, or as the words "
        "it is printed with; an entry by its name or a spelling of its "
        "list; words as themselves."),
    ("value_type", "units"): (
        "For a number: checked, it is in one of the field's accepted "
        "units, which the unit question asks; not checked, it has no "
        "unit."),
    ("value_type", "converts"): (
        "For a number with units: checked, it is converted onto the "
        "field's target unit (value_target), which the graph carries; not "
        "checked, it keeps the unit it is printed in."),
    ("value_type", "note"): (
        "What this value type is for, in your words. Shown only here."),
}
# What the form says above the two lists that are not fields.
ABOUT = {
    "coordinates": (
        "The order in which the dimensions of a value are asked, and the "
        "dimensions that are read otherwise than the rest: only where the "
        "value stands, once with the number itself, or as the frame that "
        "the base and target years date a value by."),
    "plan_field": (
        "Fields of the whole document hold for all its values, such as its "
        "settings, its base year and its target year. Each is asked once "
        "per document, not once per value. Add one here to have the run "
        "read another such fact."),
    "value_type": (
        "A value type says what a value of a field is: how its answer is "
        "given, whether a number has units and is converted, and how the "
        "answer is found in its quote. float, int, text and category are "
        "built in; a type of your own is chosen for a field like them."),
    "works": (
        "The other works a document presents, compares, reviews or cites. "
        "A value can belong to one of them instead of to this publication. "
        "What counts as a work and what is asked about a new one is set "
        "here."),
}

# What each key of the form is called (owner request 2026-11-19, A5): the
# page shows it above the help, the key small beside it; German in the
# page's catalogue.
TITLES = {
    ("spec", "_comment"): "Note for the editors",
    ("spec", "parameter_question"): "Question that asks which field",
    ("spec", "unit_question"): "Question that asks the unit",
    ("coordinates", "order"): "Order of the questions",
    ("coordinates", "own_passage"): "Only where the value stands",
    ("coordinates", "own_value"): "Once with the number",
    ("coordinates", "frame"): "Frame of the document",
    ("parameter", "uri"): "Identifier of the field",
    ("parameter", "label"): "Name of the field",
    ("parameter", "description"): "Full description",
    ("parameter", "brief"): "Short description",
    ("parameter", "value_type"): "Kind of value",
    ("parameter", "once_per_document"): "Asked once per document",
    ("parameter", "takes_group"): "Group words become members",
    ("parameter", "merged"): "Kind of thing named",
    ("parameter", "vocabulary_dynamic"): "List differs per document",
    ("parameter", "unit_target"): "Target unit",
    ("parameter", "integrated"): "Amount over a period",
    ("parameter", "units_accepted"): "Accepted units",
    ("parameter", "example"): "Example passage",
    ("parameter", "checks"): "Own checks",
    ("axis", "question"): "Question of the dimension",
    ("axis", "required"): "Answer required",
    ("axis", "several"): "Several entries per value",
    ("axis", "merged"): "Kind of thing named",
    ("axis", "keep"): "Entry a value must have",
    ("axis", "derive"): "Decided without a request",
    ("entry", "label"): "Name of the entry",
    ("entry", "spellings"): "Other spellings",
    ("entry", "definition"): "Definition of the entry",
    ("entry", "gloss"): "Short explanation",
    ("entry", "group"): "Group of the entry",
    ("unit", "factor"): "Conversion factor",
    ("unit", "names_period"): "Names a period",
    ("unit", "target"): "Own target unit",
    ("plan_field", "name"): "Name of the field",
    ("plan_field", "means"): "What the field is",
    ("plan_field", "sentence"): "Search sentence",
    ("plan_field", "kind"): "Kind of field",
    ("plan_field", "state"): "State of the document",
    ("plan_field", "of"): "Which values have this year",
    ("value_type", "answer"): "Kind of answer",
    ("value_type", "in_quote"): "How the quote shows the answer",
    ("value_type", "units"): "Has units",
    ("value_type", "converts"): "Converted to the target unit",
    ("value_type", "note"): "Note on the type",
    ("works", "name"): "Name of a work",
    ("works", "means"): "What counts as a work",
    ("works", "fields"): "Questions about a new work",
}

# The keys of a field that the loader reads only under some settings of the
# field's value type (`spec._parameter`: a unit for an answer that is a
# number with units, a name to merge for free text, a list closed per
# document for an entry), as {setting: the values it reads the key under}.
# The form shows such a key only for a value type with those settings, or
# where the field has it (owner request 2026-11-19, A6).
_NUMBER_WITH_UNITS = {"answer": ["number"], "units": [True]}
READ_FOR = {"unit_target": _NUMBER_WITH_UNITS,
            "units_accepted": _NUMBER_WITH_UNITS,
            "integrated": _NUMBER_WITH_UNITS,
            "merged": {"answer": ["words"]},
            "vocabulary_dynamic": {"answer": ["entry"]}}

# kind -> (key, widget, extras)
_FORM = {
    "spec": [("_comment", "lines", {}),
             ("parameter_question", "text", {}),
             ("unit_question", "text", {})],
    "coordinates": [("order", "strings", {}),
                    ("own_passage", "strings", {}),
                    ("own_value", "strings", {}),
                    ("frame", "strings", {})],
    "parameter": [("uri", "line", {}),
                  ("label", "line", {}),
                  ("description", "text", {}),
                  ("brief", "text", {}),
                  ("value_type", "value_type",
                   {"choices": list(spec_module.VALUE_TYPES),
                    "default": "float"}),
                  ("once_per_document", "bool", {"default": False}),
                  ("takes_group", "bool",
                   {"default_rule": "default_takes_group"}),
                  ("merged", "line", {"when": READ_FOR["merged"]}),
                  ("vocabulary_dynamic", "bool",
                   {"default": False,
                    "when": READ_FOR["vocabulary_dynamic"]}),
                  ("unit_target", "line", {"when": READ_FOR["unit_target"]}),
                  ("integrated", "bool",
                   {"default": True, "when": READ_FOR["integrated"]}),
                  ("units_accepted", "units",
                   {"when": READ_FOR["units_accepted"]}),
                  ("example", "example", {}),
                  ("checks", "checks", {})],
    "axis": [("question", "text", {}),
             ("required", "bool", {"default": False}),
             ("several", "bool", {"default": False}),
             ("merged", "line", {}),
             ("keep", "line", {}),
             ("derive", "derive", {})],
    "entry": [("label", "line", {}),
              ("spellings", "strings", {}),
              ("definition", "text", {}),
              ("gloss", "text", {}),
              ("group", "line", {})],
    "unit": [("factor", "number", {}),
             ("names_period", "bool", {}),
             ("target", "line", {})],
    "plan_field": [("name", "line", {}),
                   ("means", "text", {}),
                   ("sentence", "text", {}),
                   ("kind", "choice",
                    {"choices": list(spec_module.PLAN_FIELD_KINDS)}),
                   ("state", "line", {"year": True}),
                   ("of", "entry_of", {"year": True})],
    "value_type": [("answer", "choice",
                    {"choices": list(spec_module.ANSWERS)}),
                   ("in_quote", "choice",
                    {"choices": sorted({one for ways in
                                        spec_module.IN_QUOTE.values()
                                        for one in ways})}),
                   ("units", "bool", {"default": False}),
                   ("converts", "bool", {"default": False}),
                   ("note", "text", {})],
    "works": [("name", "line", {}),
              ("means", "text", {}),
              ("fields", "questions", {})],
}


def type_settings(data: dict) -> dict:
    """name -> settings of every value type a spec *data* may give a field:
    the built-in ones and those under its `value_types`, as written."""
    out = {name: kind.settings()
           for name, kind in spec_module.BUILTIN_TYPES.items()}
    own = data.get("value_types") if isinstance(data, dict) else None
    for name, entry in (own.items() if isinstance(own, dict) else ()):
        if isinstance(entry, dict):
            out.setdefault(name, entry)
    return out


# What the library offers to put into the tree (owner request 2026-11-14,
# wish 4b: "Bibliothek wie im Ablauf: Feld je Werttyp, Dimension, Liste,
# Einheit, eigene Prüfung"): what each puts in, before it is filled.
DIMENSIONS = {
    "list": {"vocabulary": {}},
    "year": {"type": "int"},
    "words": {"type": "text"},
    "per_document": {"dynamic": True},
}
UNIT = {"factor": 1.0, "names_period": True}
CHECK = {"name": "", "refuse": None, "sentence": ""}
VALUE_TYPE = {"answer": "number", "units": True, "converts": True,
              "in_quote": "number"}


def new_field(uri: str, value_type: str, settings: dict) -> dict:
    """A field of *value_type* as the library puts it in: what the loader
    asks of such a field, empty, to be filled before it is saved."""
    out: dict = {"uri": uri, "label": "", "description": "",
                 "value_type": value_type}
    answer = settings.get("answer")
    if answer == "number" and settings.get("units"):
        out.update(unit_target="", units_accepted={})
    if answer == "entry":
        out["vocabulary"] = {}
    out["example"] = {"source": "", "tuples": []}
    out["axes"] = {}
    return out


def library(data: dict) -> dict:
    """What the Spec tab's library offers and what its condition editors
    know: the value types with their settings, the kinds of a dimension,
    a unit, a check, and the things a condition of a field's check (as
    the flow's own check) and of a derived dimension (the reading) is
    about."""
    from ..extraction import conditions
    reading = [dict(one, ops=[op for op in one.get("ops") or ()
                              if op not in ("listed", "names", "answer_of")])
               for one in conditions.catalogue(graph=True)
               if one["name"] == "reading"]
    return {"types": [{"name": name, "settings": settings,
                       "builtin": name in spec_module.BUILTIN_TYPES,
                       "field": new_field("", name, settings)}
                      for name, settings in type_settings(data).items()],
            "dimensions": DIMENSIONS, "unit": UNIT, "check": CHECK,
            "value_type": VALUE_TYPE,
            "conditions": conditions.catalogue(added={
                "value_types": tuple(type_settings(data))}),
            "reading": reading}


# A plain name for each choice of a choice field of the form, shown with the
# key small beside it (owner request 2026-11-27, point 9: every choice has a
# name). The texts are English; the page finds their German in its catalogue.
CHOICE_NAMES = {
    ("plan_field", "kind"): {"settings": "Settings of the document",
                             "year": "A year of the document"},
    ("value_type", "answer"): {"number": "A number",
                               "entry": "An entry of the list",
                               "words": "The words of the document"},
    ("value_type", "in_quote"): {"number": "As a printed number",
                                 "words": "In the words it is printed with",
                                 "entry": "By its name or a spelling"},
}


def form(profile=None) -> dict:
    """The form of each kind of node, {kind: [{"key", "widget", "help",
    ...}]}: the keys `spec.py` reads, each with what the page says of it
    (`HELP`). A key that is not here is one the form does not know; the
    page leaves it in the file as it is."""
    out: dict = {}
    for kind, fields in _FORM.items():
        out[kind] = []
        for key, widget, extras in fields:
            extras = dict(extras)
            if "default_rule" in extras:
                # The default a run takes is a rule's, as the rules say it.
                extras["default"] = rules.get(extras.pop("default_rule"))
            if (kind, key) in CHOICE_NAMES:
                extras["words"] = dict(CHOICE_NAMES[(kind, key)])
            out[kind].append({"key": key, "widget": widget,
                              "title": TITLES.get((kind, key), ""),
                              "help": HELP.get((kind, key), ""), **extras})
    for kind, said in ABOUT.items():
        out[kind][0]["about"] = said
    return out
