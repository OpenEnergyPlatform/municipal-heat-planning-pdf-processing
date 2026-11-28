"""
datafiles.py: The data files of a profile that no other tab edits.

Owner request 2026-11-19, point A2 of the review of that day ("Daten eines
Profils ohne Platz in der Seite"): the regions of the scenario profile and
their spellings, the exceptions of the KWP register. A profile names them in
its `profile.py` (`DATA_FILES`): the file in its folder, what it holds
(`about`), and whether a person keeps it (`kept`) or a fetch writes it. A
kept one also says what a key has to be (`key`, a pattern) and what an entry
has to be (`value`, a JSON schema); `key_about` says in a few plain words
what a key is, for the message of a key that does not fit. A file a fetch
writes may name a kept one it `marks` (the spellings in its entries that stand
in that file's entry of the same key), and a YAML schema it `view`s as a tree
of classes and slots instead of entries (owner request 2026-11-27, points 9
and 15 of the review of that day).

Each file is one JSON object, a key -> its entry. The Sources tab lists them
and shows the entries of one; a kept one is checked and written here. A
file that changed on disk since the page read it is not overwritten, and a
written file keeps its form: the indent, the order of its keys (sorted where
the file on disk has them sorted, else as the page holds them) and its line
ends. A file a fetch writes is shown and not written: a change of it would
be gone at the next fetch.

Author: Felix Vossel
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Callable, Optional

from . import specs


class Refused(ValueError):
    """A data file the editor does not write, said in one sentence."""


def declared(profile) -> list:
    """The data files *profile* names itself, each {name, path, about,
    kept, key, key_about, value, view, marks}."""
    folder = Path(profile.package_dir)
    out = []
    for entry in profile.own("profile", "DATA_FILES") or ():
        out.append({"name": entry["file"], "path": folder / entry["file"],
                    "about": entry.get("about", ""),
                    "kept": bool(entry.get("kept")),
                    "key": entry.get("key"), "value": entry.get("value"),
                    "key_about": entry.get("key_about", ""),
                    "view": entry.get("view"), "marks": entry.get("marks")})
    return out


def find(profile, name: str) -> dict:
    """The declared data file *name*; KeyError for one the profile does not
    name."""
    for one in declared(profile):
        if one["name"] == name:
            return one
    raise KeyError(name)


def _form(raw: str) -> tuple:
    """(indent, keys sorted) of the JSON object *raw* as it is written."""
    indent = 1
    for line in raw.split("\n")[1:]:
        if line.strip():
            indent = len(line) - len(line.lstrip(" ")) or 1
            break
    keys = list(json.loads(raw)) if raw.strip() else []
    return indent, keys == sorted(keys) and len(keys) > 1


def _read(one: dict, read: Callable) -> tuple:
    """(bytes, text with "\\n" line ends, entries) of a data file on disk;
    (b"", "", {}) for one not written yet. The entries of a file viewed as a
    schema are its classes and slots by name."""
    if not one["path"].is_file():
        return b"", "", {}
    data = read(one["path"])
    raw = data.decode("utf-8").replace("\r\n", "\n")
    if one.get("view") == "schema":
        return data, raw, _schema_entries(raw)
    return data, raw, json.loads(raw)


def _schema_entries(raw: str) -> dict:
    import yaml
    loaded = yaml.safe_load(raw) or {}
    return {**{f"class {name}": 1 for name in loaded.get("classes") or {}},
            **{f"slot {name}": 1 for name in loaded.get("slots") or {}}}


def schema_tree(raw: str) -> dict:
    """A LinkML schema as the page shows it: {id, title, source, classes
    [{name, uri, about, slots [{name, uri, range}]}], slots [{name, uri,
    range, required, about}], enums [{name, values}]}: what the schema says,
    nothing this repository adds."""
    import yaml
    loaded = yaml.safe_load(raw) or {}
    slots = loaded.get("slots") or {}

    def range_of(slot: dict, usage: dict) -> str:
        found = usage.get("range") or [one["range"] for one
                                       in usage.get("any_of") or ()
                                       if one.get("range")]
        if not found:
            found = slot.get("range") or loaded.get("default_range") or ""
        return " | ".join(found) if isinstance(found, list) else str(found)

    def first(text) -> str:
        return " ".join(str(text or "").split())[:300]

    classes = []
    for name, block in (loaded.get("classes") or {}).items():
        block = block or {}
        usage = block.get("slot_usage") or {}
        classes.append({
            "name": name, "uri": block.get("class_uri"),
            "about": first(block.get("description")),
            "slots": [{"name": slot,
                       "uri": (slots.get(slot) or {}).get("slot_uri"),
                       "range": range_of(slots.get(slot) or {},
                                         usage.get(slot) or {})}
                      for slot in block.get("slots") or ()]})
    return {"id": loaded.get("id"), "title": loaded.get("title"),
            "source": loaded.get("source"), "classes": classes,
            "slots": [{"name": name, "uri": (block or {}).get("slot_uri"),
                       "range": range_of(block or {}, {}),
                       "required": bool((block or {}).get("required")),
                       "about": first((block or {}).get("description"))}
                      for name, block in slots.items()],
            "enums": [{"name": name,
                       "values": len((block or {}).get("permissible_values")
                                     or ())}
                      for name, block in (loaded.get("enums") or {}).items()]}


def listing(profile, read: Callable) -> list:
    """What the page lists of each data file: its name, what it holds,
    whether a person keeps it, whether it is there, how many entries it has,
    and how the page shows it ("schema" for a tree, else None)."""
    out = []
    for one in declared(profile):
        data, _raw, entries = _read(one, read)
        out.append({"name": one["name"], "about": one["about"],
                    "kept": one["kept"], "exists": bool(data),
                    "entries": len(entries), "bytes": len(data),
                    "view": one["view"]})
    return out


def _marks(one: dict, profile, entries: dict,
           read: Callable) -> Optional[dict]:
    """The spellings of *entries* that stand in the entry of the same key of
    the file *one* names (`marks`): {"file", "spellings": {key: [spelling]}};
    None for a file that marks none."""
    if not one.get("marks"):
        return None
    _data, _raw, theirs = _read(find(profile, one["marks"]), read)
    spellings = {}
    for key, value in entries.items():
        if isinstance(value, list) and isinstance(theirs.get(key), list):
            spellings[key] = [word for word in value if word in theirs[key]]
    return {"file": one["marks"], "spellings": spellings}


def detail(profile, name: str, read: Callable) -> dict:
    """One data file with its entries in the order of the file, and the
    sha256 of its bytes that a save names as its base. A file viewed as a
    schema carries its tree (`schema_tree`) in place of entries; one that
    marks spellings carries `marks`."""
    one = find(profile, name)
    data, raw, entries = _read(one, read)
    out = {"name": one["name"], "path": one["path"], "about": one["about"],
           "kept": one["kept"], "key": one["key"], "value": one["value"],
           "key_about": one["key_about"], "view": one["view"],
           "sha256": hashlib.sha256(data).hexdigest() if data else None,
           "entries": {} if one["view"] == "schema" else entries,
           "marks": _marks(one, profile, entries, read)}
    if one["view"] == "schema":
        out["schema"] = schema_tree(raw) if raw else None
    return out


# The English words of each kind of JSON type, for "must be {kind}".
TYPE_WORDS = {"string": "a text", "integer": "a whole number",
              "number": "a number", "object": "an object", "array": "a list",
              "boolean": "true or false", "null": "nothing"}
# The sentences `problems` writes: each has its German in the page's
# catalogue and, where it fills in names, its template in
# i18n/templates.json.
SAID = {
    "not_object": "The entries are one object: each key with its entry.",
    "no_key": "An entry has no key.",
    "bad_key": "{key}: the key is not allowed. A key is {allowed}.",
    "bad_key_pattern": "{key}: the key does not fit the pattern {pattern}.",
    "lacks": "{key}: the entry lacks the field {field}.",
    "extra": "{key}: the entry has a field that is not allowed: {field}. "
             "Allowed are {allowed}.",
    "type_at": "{key}: the field {field} must be {kind}.",
    "type_of": "{key}: the entry must be {kind}.",
    "empty_at": "{key}: the field {field} must not be empty.",
    "empty_of": "{key}: the entry must not be empty.",
    "other_at": "{key}: the field {field} does not fit what the file allows.",
    "other_of": "{key}: the entry does not fit what the file allows.",
}


def _says(error, key: str) -> str:
    """The plain sentence for one error of the entry schema."""
    where = "/".join(str(part) for part in error.path)
    at = "_at" if where else "_of"
    if error.validator == "required":
        missing = [name for name in error.validator_value
                   if name not in (error.instance or {})]
        return SAID["lacks"].format(key=key, field=", ".join(missing))
    if error.validator == "additionalProperties":
        allowed = list((error.schema.get("properties") or {}))
        extra = [name for name in error.instance if name not in allowed]
        return SAID["extra"].format(key=key, field=", ".join(extra),
                                    allowed=", ".join(allowed))
    if error.validator == "type":
        kinds = error.validator_value
        kinds = kinds if isinstance(kinds, list) else [kinds]
        words = " or ".join(TYPE_WORDS.get(kind, kind) for kind in kinds)
        return SAID["type" + at].format(key=key, field=where, kind=words)
    if error.validator in ("minLength", "minItems", "minProperties") \
            and error.validator_value == 1:
        return SAID["empty" + at].format(key=key, field=where)
    return SAID["other" + at].format(key=key, field=where)


def problems(one: dict, entries) -> list:
    """Why *entries* cannot be written as the data file *one*, each in a
    plain sentence of `SAID` that says what is wrong and what is allowed:
    each key that does not match its pattern, each entry its schema does not
    take; [] for entries it takes."""
    import jsonschema
    if not isinstance(entries, dict):
        return [SAID["not_object"]]
    out = []
    pattern = re.compile(one["key"]) if one.get("key") else None
    checker = (jsonschema.Draft202012Validator(one["value"])
               if one.get("value") else None)
    for key, value in entries.items():
        if not key:
            out.append(SAID["no_key"])
            continue
        if pattern is not None and not pattern.search(key):
            out.append(SAID["bad_key"].format(key=key,
                                              allowed=one["key_about"])
                       if one.get("key_about")
                       else SAID["bad_key_pattern"].format(
                           key=key, pattern=one["key"]))
        if checker is not None:
            for error in sorted(checker.iter_errors(value),
                                key=lambda error: list(error.path)):
                out.append(_says(error, key))
    return out


def kept(profile, name: str) -> dict:
    """The data file *name* where a person keeps it; `Refused` for one a
    fetch writes."""
    one = find(profile, name)
    if not one["kept"]:
        raise Refused(f"{name} is written by a fetch; a change of it would "
                      f"be gone at the next fetch")
    return one


def judge(profile, name: str, entries, read: Callable) -> dict:
    """Everything the page shows after "Check" for *entries*, the data file
    *name* as the page holds it; nothing is written."""
    one = kept(profile, name)
    data, raw, old = _read(one, read)
    said = problems(one, entries)
    out = {"ok": not said, "problems": said, "text": None,
           "file": one["name"],
           "changed": False, "added": [], "removed": [], "edited": []}
    if said:
        return out
    indent, ordered = _form(raw) if raw else (1, False)
    text = json.dumps(entries, indent=indent, ensure_ascii=False,
                      sort_keys=ordered) + "\n"
    newline = specs.newline_of(data) if data else "\n"
    out.update({
        "text": text.replace("\n", newline),
        "changed": text != raw,
        "added": [key for key in entries if key not in old],
        "removed": [key for key in old if key not in entries],
        "edited": [key for key in entries
                   if key in old and old[key] != entries[key]]})
    return out


def current(profile, name: str, read: Callable) -> Optional[str]:
    """The sha256 of the data file *name* on disk, None where it is not
    written yet: what a save is held against (the page's `base`)."""
    data, _raw, _entries = _read(find(profile, name), read)
    return hashlib.sha256(data).hexdigest() if data else None


def save(profile, name: str, entries, read: Callable) -> tuple:
    """(report, bytes to write, path) of a save of *entries* as the data
    file *name*; `Refused` where they are not taken. The caller holds the
    file against what the page read first (`current`)."""
    report = judge(profile, name, entries, read)
    if not report["ok"]:
        raise Refused("; ".join(report["problems"][:5]))
    text = report.pop("text").encode("utf-8")
    report["sha256"] = hashlib.sha256(text).hexdigest()
    return report, text, find(profile, name)["path"]
