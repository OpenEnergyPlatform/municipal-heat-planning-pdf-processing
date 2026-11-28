"""
test_editor_flow_page.py: four small modules of the Flow tab of `docpipe edit`
(docpipe/editor/ui/src/flow/pages.ts, runedits.ts, removal.ts, model.ts; the
review of the editor of 2026-11-27, points 7, 9, 10 and 13).

The promises, each in one sentence, each with a case that breaks it by
construction:

1. The pages field of the dry run is read by the page as the server reads it
   (`flowtry.pages_of`): the same pages for a page, a range and a list of
   them AND the same refusal for anything else, which the page never takes
   for every page.
2. The section Run counts as edited exactly where a rule or a value of the
   machine differs from the one it was loaded with, in whatever form the
   value is (a list, a map), AND not where an edit was put back.
3. A step that holds others is counted with every step inside it at any
   depth, a step alone holds none, so that deleting one asks first and names
   the number.
4. Every step names the prompt the run asks it with, as the server finds it
   (`blocks.prompt_id_of` for the harvest, `chatflow.prompt_id_of` for the
   chat), AND a step whose preset names a prompt of its own is not named by
   its kind of request, AND a step that asks with a text of its own names
   none.

The modules are the page's own TypeScript, run by node with their types
stripped; those tests are skipped where node cannot do that.

Author: Felix Vossel
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from docpipe.editor import chatpage, flowtry
from docpipe.editor import flow as flow_page
from docpipe.extraction import blocks
from docpipe.extraction import flow as flow_map
from docpipe.inference import chatflow
from docpipe.profile import load_profile

ROOT = Path(__file__).resolve().parent.parent
DRIVER = ROOT / "tests" / "editor_flow_page_driver.mjs"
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


# -- 1. the pages field -------------------------------------------------------

TEXTS = ["12", "3-9", "3-5, 8", " 3 – 9 ;11", "", "  ", "abc", "9-3",
         "0", "3-", "-3", "1,,2", "3-5 8", "1-2-3", "page 4", "007", "2-2"]


def server_reads(text: str):
    try:
        got = flowtry.pages_of(text)
    except flowtry.Refused:
        return "error"
    return None if got is None else [list(one) for one in got]


@needs_node
def test_the_page_reads_the_pages_field_as_the_server_does():
    got = run_node([{"op": "pages", "text": text} for text in TEXTS])
    assert got == [server_reads(text) for text in TEXTS]
    # the cases above hold both kinds of answer
    assert "error" in got and [[3, 5], [8, 8]] in got and None in got


@needs_node
def test_an_input_that_is_not_understood_is_never_every_page():
    refused = [text for text in TEXTS if server_reads(text) == "error"]
    assert refused
    assert all(run_node([{"op": "pages", "text": text}])[0] == "error"
               for text in refused)
    # the failure by construction: the page as it was takes "12" and "3-5, 8"
    # for every page, which the comparison above would show
    broken = run_node([{"op": "pages", "text": "12", "broken": "whole"},
                       {"op": "pages", "text": "3-5, 8", "broken": "whole"}])
    assert broken == [None, None]
    assert [server_reads("12"), server_reads("3-5, 8")] != broken


# -- 2. what the section Run has edited ---------------------------------------

RULES = [{"name": "workers", "value": 4}, {"name": "tags", "value": ["a"]},
         {"name": "map", "value": {"x": 1}}]
MACHINE = [{"name": "url", "in_effect": "http://a"}]


@needs_node
def test_the_section_run_counts_as_edited_where_a_value_differs():
    got = run_node([
        # nothing edited
        {"op": "edits", "rules": RULES, "cur": {}},
        # every rule as loaded
        {"op": "edits", "rules": RULES,
         "cur": {"workers": 4, "tags": ["a"], "map": {"x": 1}}},
        # a number, a list and a map edited
        {"op": "edits", "rules": RULES,
         "cur": {"workers": 5, "tags": ["a", "b"], "map": {"x": 2}}},
        # an edit put back
        {"op": "edits", "rules": RULES, "cur": {"workers": 4}},
        # a value of the machine edited, and one put back
        {"op": "edits", "rules": [], "cur": {}, "machine": MACHINE,
         "mcur": {"url": "http://b"}},
        {"op": "edits", "rules": [], "cur": {}, "machine": MACHINE,
         "mcur": {"url": "http://a"}}])
    assert got == [[], [], ["workers", "tags", "map"], [], ["url"], []]


@needs_node
def test_an_edit_of_a_list_or_a_map_is_seen_not_only_one_of_a_number():
    job = {"op": "edits", "rules": RULES,
           "cur": {"tags": ["a", "b"], "map": {"x": 2}}}
    assert run_node([job])[0] == ["tags", "map"]
    # the failure by construction: a comparison of numbers only sees neither
    assert run_node([{**job, "broken": "shallow"}])[0] != ["tags", "map"]


# -- 3. how many steps a step holds -------------------------------------------

BOX = {"id": "a", "box": "find"}


def nest(*steps) -> list:
    return list(steps)


@needs_node
def test_a_step_holds_every_step_inside_it_at_any_depth():
    loop = {"id": "l", "each": "field", "steps": nest(
        BOX, {"id": "r", "round": 2, "steps": nest(BOX, BOX)})}
    branching = {"id": "b", "if": [{"when": {}, "steps": nest(BOX)},
                                   {"when": {}, "steps": nest(BOX, BOX)}],
                 "else": nest(BOX)}
    side = {"id": "t", "together": [{"steps": nest(BOX)},
                                    {"steps": nest(loop)}]}
    got = run_node([{"op": "holds", "step": step} for step in (
        BOX, {"id": "e", "each": "field", "steps": []}, loop, branching,
        side)])
    # a step alone none; an empty loop none; the loop its step, its round
    # and the two steps of the round; the branching its four; the frame its
    # step, its loop and what the loop holds
    assert got == [0, 0, 4, 4, 1 + 1 + 4]


@needs_node
def test_a_deeper_step_is_counted_not_only_the_first_level():
    loop = {"id": "l", "each": "field", "steps": nest(
        BOX, {"id": "r", "round": 2, "steps": nest(BOX, BOX)})}
    assert run_node([{"op": "holds", "step": loop}])[0] == 4
    # the failure by construction: counting the first level only gives 2
    assert run_node([{"op": "holds", "step": loop, "broken": "top"}])[0] == 2


# -- 4. the prompt a step asks with -------------------------------------------

def harvest_tab(name: str) -> tuple:
    """The Flow tab of the main flow of the profile *name* as the server
    sends it, and its steps."""
    profile = load_profile(name)
    own = flow_map.path_of(profile)
    spec = json.loads((ROOT / "profiles" / name / "extraction_spec.json")
                      .read_text(encoding="utf-8"))
    shown = flow_page.view(profile, own.read_bytes() if own.is_file()
                           else None, spec, str)
    return shown, [node for node, _ in flow_map.walk(shown["tree"])
                   if "box" in node]


def prompt_job(shown: dict, steps: list, broken: str = "") -> dict:
    return {"op": "prompts", "lib": shown["library"],
            "prompts": shown["prompts"], "ids": shown.get("prompt_ids") or [],
            "steps": steps, "broken": broken}


@needs_node
@pytest.mark.parametrize("name", ("kwp", "scenarios"))
def test_every_step_of_the_harvest_names_the_prompt_the_run_asks_with(name):
    shown, steps = harvest_tab(name)
    assert steps
    got = run_node([prompt_job(shown, steps)])[0]
    assert got == [blocks.prompt_id_of(node) for node in steps]


@needs_node
def test_a_step_whose_preset_names_its_prompt_is_not_named_by_its_kind():
    shown, steps = harvest_tab("scenarios")
    want = [blocks.prompt_id_of(node) for node in steps]
    # the steps that choose among what was read: each asks with a prompt of
    # its own, not with that of its kind of request
    own = [one for node, one in zip(steps, want) if one
           and one != f"extraction/{blocks.box_of(node).asks}"]
    assert own
    assert run_node([prompt_job(shown, steps)])[0] == want
    # the failure by construction: the prompt of the kind of request, as the
    # canvas once named it
    assert run_node([prompt_job(shown, steps, "kind")])[0] != want


@needs_node
def test_a_step_of_the_chat_names_the_prompt_its_setting_names():
    profile = load_profile("kwp")
    own = chatflow.path_of(profile)
    shown = chatpage.view(profile, own.read_bytes() if own.is_file()
                          else None, str)
    steps = list(chatflow.walk(shown["tree"])) + [
        {"id": "way", "box": "choose"},
        {"id": "named", "box": "ask", "set": {"prompt": "inference/compare"}},
        {"id": "own_text", "box": "ask",
         "set": {"prompt": "Say which way fits the question."}}]
    got = run_node([prompt_job(shown, steps)])[0]
    assert got == [chatflow.prompt_id_of(node) for node in steps]
    # the library's default, the prompt it names, none for a text of its own
    assert got[-3:] == ["inference/choose_way", "inference/compare", None]
