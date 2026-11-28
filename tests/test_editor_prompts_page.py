"""
test_editor_prompts_page.py: what the Prompts tab of `docpipe edit` keeps and
shows for its columns, its request log and its Save (owner decision
2026-11-27, "Bau alles wie vorgeschlagen", points 8, 9, 13 and 14 of the
review of the editor).

The promises, each in one sentence:

1. A side column is folded exactly where the browser says it was left
   folded, AND a browser that refuses to answer or to keep it is no reason
   for the page to fail.
2. The boxes of the request log choose requests for a try in the order they
   were clicked, one more only while there is room for the limit the rule
   gives, and a chosen one is let go by clicking it again.
3. The filters of the log offer a step by the name the flow gives it with the
   kinds of its requests beside it, and a field by the name its spec gives it
   with its address beside it; a request is named by its step, its field and
   its dimension in words, the kind beside it as a code.
4. Save says before the click which text blocks it adds, changes and removes.
5. Every prompt, stage and text block of the repository has a name in words
   in the page's table AND a German one in the catalogue, so that no key
   stands alone.

The modules are the page's own TypeScript, run by node with their types
stripped; those tests are skipped where node cannot do that. Each part has a
case that breaks it by construction.

Author: Felix Vossel
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DRIVER = ROOT / "tests" / "editor_prompts_page_driver.mjs"
CATALOGUE = ROOT / "docpipe" / "editor" / "ui" / "src" / "i18n" / "de.json"
NODE = shutil.which("node")


def _strips_types() -> bool:
    if NODE is None:
        return False
    done = subprocess.run([NODE, "-p", "process.features.typescript"],
                          capture_output=True, text=True, timeout=30)
    return done.returncode == 0 and done.stdout.strip() in ("strip",
                                                            "transform")


needs_node = pytest.mark.skipif(not _strips_types(),
                                reason="no node that strips TypeScript types")


def run_node(jobs: list) -> list:
    done = subprocess.run([NODE, str(DRIVER)], input=json.dumps(jobs),
                          capture_output=True, text=True, encoding="utf-8",
                          timeout=120)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


# -- 1. folded columns ----------------------------------------------------------------

@needs_node
def test_a_column_is_folded_where_the_browser_says_and_a_refusal_breaks_nothing():
    key = "docpipe-prompts-folded-left"
    steps = [{"op": "read", "key": key},
             {"op": "write", "key": key, "folded": True},
             {"op": "read", "key": key},
             {"op": "write", "key": key, "folded": False},
             {"op": "read", "key": key}]
    kept, refused, nothing, broken = run_node([
        {"op": "fold", "steps": steps},
        {"op": "fold", "steps": steps, "refuse": ["get", "set"]},
        {"op": "fold", "steps": steps, "refuse": ["storage"]},
        {"op": "fold", "steps": steps, "broken": "inverted"}])
    assert kept["reads"] == [False, True, False]
    # a browser that refuses to answer or to keep: not folded, no error
    assert refused["reads"] == [False, False, False]
    assert nothing["reads"] == [False, False, False]
    # by construction: a column read the wrong way round is not what was kept
    assert broken["reads"] != kept["reads"]
    # a column kept folded earlier is folded now
    (again,) = run_node([{"op": "fold", "kept": {key: "1"},
                          "steps": [{"op": "read", "key": key},
                                    {"op": "read", "key": key + "-right"}]}])
    assert again["reads"] == [True, False]


# -- 2. the requests chosen for a try -----------------------------------------------------

@needs_node
def test_requests_are_chosen_in_order_within_the_limit_and_let_go_again():
    clicks = [5, 2, 9, 4, 2, 4]
    ok, tight, broken = run_node([
        {"op": "pick", "limit": 3, "clicks": clicks},
        {"op": "pick", "limit": 1, "clicks": [5, 2]},
        {"op": "pick", "limit": 3, "clicks": clicks, "broken": "nolimit"}])
    # 5, 2, 9 are chosen; 4 finds no room; 2 is let go; 4 now has room
    assert ok["seen"] == [[5], [5, 2], [5, 2, 9], [5, 2, 9], [5, 9],
                          [5, 9, 4]]
    assert tight["seen"] == [[5], [5]]
    assert all(len(one) <= 3 for one in ok["seen"])
    # by construction: without the limit a fourth request is chosen
    assert max(len(one) for one in broken["seen"]) == 4


# -- 3. the filters and the names of requests -----------------------------------------------

@needs_node
def test_the_filters_name_steps_and_fields_and_keep_the_codes_beside():
    steps = [{"id": "name_forms", "label": "Ask a scenario's name", "n": 2,
              "kinds": ["choose"]},
             {"id": "finds", "label": "Find values", "n": 7,
              "kinds": ["find", "follow"]}]
    names = {"uri:a": "Energy use"}
    good, no_kinds = run_node([
        {"op": "options", "steps": steps, "fields": ["uri:a", "uri:b"],
         "names": names},
        {"op": "options", "steps": steps, "fields": ["uri:a", "uri:b"],
         "names": names, "broken": "no_kinds"}])
    assert good["steps"][0] == {"value": "name_forms",
                                "label": "<Ask a scenario's name> (2)",
                                "code": "choose"}
    assert good["steps"][1]["code"] == "find, follow"
    assert good["fields"] == [
        {"value": "uri:a", "label": "Energy use", "code": "uri:a"},
        {"value": "uri:b", "label": "uri:b", "code": ""}]
    # by construction: kinds left out, or a field shown by its address
    assert no_kinds["steps"][0]["code"] == ""
    (raw,) = run_node([{"op": "options", "steps": [], "fields": ["uri:a"],
                        "names": names, "broken": "raw"}])
    assert raw["fields"][0]["label"] == "uri:a"


@needs_node
def test_a_request_is_named_by_its_step_its_field_and_its_dimension():
    requests = [
        {"kind": "choose", "step": "name_forms"},
        {"kind": "coord", "step": "finds", "parameter": "uri:a",
         "coordinate": "year"},
        {"kind": "coord", "parameter": "uri:z"},
        {"kind": "review", "step": "unknown_step"}]
    steps = {"name_forms": "Scenario name", "finds": "Find values"}
    fields = {"uri:a": "Energy use"}
    got, broken = run_node([
        {"op": "head", "requests": requests, "steps": steps,
         "fields": fields},
        {"op": "head", "requests": requests, "steps": steps,
         "fields": fields, "broken": "kind_first"}])
    assert got[0] == {"name": "Scenario name", "code": "choose"}
    assert got[1] == {"name": "Find values · Energy use · #year",
                      "code": "coord"}
    # no step name known: the kind stands as the name, and no code beside it
    assert got[2] == {"name": "coord · uri:z", "code": ""}
    assert got[3] == {"name": "review", "code": ""}
    # by construction: the kind shown in place of the step
    assert broken[0]["name"] == "choose" != got[0]["name"]


# -- 4. what Save says before the click ----------------------------------------------------------

@needs_node
def test_save_names_the_text_blocks_it_adds_changes_and_removes():
    orig = json.dumps({"a": "one", "b": ["x", "y"], "c": "three"})
    table = {"a": "one", "b": ["x", "z"], "d": "new"}
    got, none, broken = run_node([
        {"op": "changes", "orig": orig, "table": table},
        {"op": "changes", "orig": orig, "table": json.loads(orig)},
        {"op": "changes", "orig": orig, "table": table,
         "broken": "no_removed"}])
    assert got == {"added": ["d"], "changed": ["b"], "removed": ["c"]}
    assert none == {"added": [], "changed": [], "removed": []}
    # by construction: a removal left unsaid is a removal Save hides
    assert broken["removed"] == [] != got["removed"]


# -- 5. every key has a name in words, and a German one -----------------------------------------

def _repo_prompt_ids() -> set:
    paths = list((ROOT / "docpipe" / "builtin").glob("*/prompts/*/*.md"))
    paths += (ROOT / "profiles").glob("*/prompts/*/*.md")
    return {f"{path.parent.name}/{path.stem}" for path in paths}


def _repo_blocks() -> dict:
    from docpipe import phrases
    out: dict = {}
    folders = list((ROOT / "docpipe" / "builtin").iterdir()) + list(
        (ROOT / "profiles").iterdir())
    for module in phrases.MODULES:
        for folder in folders:
            path = folder / "prompts" / module / "phrases.json"
            if path.is_file():
                out.setdefault(module, set()).update(
                    phrases.parse(path.read_text(encoding="utf-8"), path))
    return out


def lacking(tables: dict, ids: set, blocks: dict, german: dict) -> list:
    """What has no name in words or no German one."""
    out = []
    for prompt_id in sorted(ids):
        name = tables["prompts"].get(prompt_id)
        if not name:
            out.append(f"prompt {prompt_id}: no name")
        elif german.get(name, name) == name:
            out.append(f"prompt {prompt_id}: no German for {name!r}")
    for module, keys in sorted(blocks.items()):
        if module not in tables["modules"]:
            out.append(f"module {module}: no name")
        for key in sorted(keys):
            name = tables["blocks"].get(module, {}).get(key)
            if not name:
                out.append(f"text block {module}/{key}: no name")
            elif german.get(name, name) == name:
                out.append(f"text block {module}/{key}: no German for "
                           f"{name!r}")
    for stage in sorted({one.partition("/")[0] for one in ids}):
        if stage not in tables["stages"]:
            out.append(f"stage {stage}: no name")
    for name in list(tables["stages"].values()) + list(
            tables["modules"].values()):
        if german.get(name, name) == name:
            out.append(f"no German for {name!r}")
    return out


@needs_node
def test_every_prompt_stage_and_text_block_has_a_name_and_a_german_one():
    (tables,) = run_node([{"op": "names"}])
    german = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    ids, blocks = _repo_prompt_ids(), _repo_blocks()
    assert len(ids) > 50 and sum(len(v) for v in blocks.values()) > 200
    assert lacking(tables, ids, blocks, german) == []
    # the helpers answer as the tables do
    assert tables["one"][0] == tables["prompts"]["extraction/find"]
    assert tables["one"][1] is None and tables["one"][3] is None
    # by construction: a prompt of no name, a text block dropped from the
    # table and a name nobody put into German are all found
    spoiled = json.loads(json.dumps(tables))
    spoiled["prompts"].pop("extraction/find")
    spoiled["blocks"]["extraction"].pop("cut_off")
    spoiled["prompts"]["extraction/coord"] = "A name without German"
    found = lacking(spoiled, ids, blocks, german)
    assert found == [
        "prompt extraction/coord: no German for 'A name without German'",
        "prompt extraction/find: no name",
        "text block extraction/cut_off: no name"]
