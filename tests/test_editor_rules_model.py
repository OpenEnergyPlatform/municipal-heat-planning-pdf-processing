"""
test_editor_rules_model.py: what the rules drawer of `docpipe edit` decides
without drawing (docpipe/editor/ui/src/rules/model.ts; owner request
2026-11-27, points 8 and 10).

The promises, one sentence each, each with a case that breaks it by
construction (a deliberately broken variant of the module's behaviour, which
the driver can run and the test shows would fail):

1. Edits of one rule that follow each other within a moment are one step
   back, an edit of another rule or a later one is a step of its own, undo
   gives the state before and redo the state after, AND an edit after an
   undo drops the steps forward.
2. Discard keeps the state before it one step back, so Ctrl+Z brings the
   edits back.
3. A rule is edited exactly where its current value differs from the saved
   one, a group counts exactly its edited rules, AND the filter "only
   edited" shows exactly those, "only set in this profile" exactly the rules
   the profile sets or declares itself, "all" every rule.
4. After a save the drawer lists what the server says it changed, AND
   nothing for an answer that is no save.
5. A count against a rule's value is made only with the whole numbers of the
   rules that say so.

The module is the page's own TypeScript, run by node with its types
stripped; these tests are skipped where node cannot do that.

Author: Felix Vossel
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DRIVER = ROOT / "tests" / "editor_rules_driver.mjs"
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


RULES = [
    {"name": "a", "group": "One", "value": 1, "own": True},
    {"name": "b", "group": "One", "value": "x"},
    {"name": "c", "group": "Two", "value": [1], "declared_here": True},
    {"name": "d", "group": "Two", "value": None},
]
SAVED = {"a": 1, "b": "x", "c": [1], "d": None}
EDITED = {"a": 2, "b": "x", "c": [1, 2], "d": None}


# -- 1. the steps back and forth ----------------------------------------------

def edit(state, key, at):
    return {"do": "edit", "state": state, "key": key, "at": at}


STEPS = [edit("s1", "a", 0), edit("s2", "a", 400),     # one rule, soon after
         edit("s3", "b", 800),                         # another rule
         edit("s4", "b", 5_000),                       # the same, much later
         {"do": "back"}, {"do": "back"}, {"do": "forward"},
         edit("s5", "c", 6_000),                       # drops the way forward
         {"do": "forward"}, {"do": "back"}, {"do": "back"}, {"do": "back"},
         {"do": "back"}, {"do": "back"}]


@needs_node
def test_edits_of_a_rule_are_one_step_and_an_edit_drops_the_way_forward():
    good, ungrouped, kept = run_node([
        {"op": "history", "start": "s0", "steps": STEPS},
        {"op": "history", "start": "s0", "steps": STEPS,
         "broken": "ungrouped"},
        {"op": "history", "start": "s0", "steps": STEPS,
         "broken": "keeps_redo"}])
    # s1 and s2 are one step; back from s4 gives s3, then s2; forward gives
    # s3; the edit s5 drops s4, so forward gives nothing; going back then
    # gives s3, s2, s0 and nothing
    assert good["seen"] == ["s3", "s2", "s3", None, "s3", "s2", "s0", None,
                            None]
    assert good["snap"] == "s0" and good["undo"] == []
    assert good["redo"] == ["s5", "s3", "s2"]
    # the failures by construction: every edit a step of its own gives
    # other states, and an edit that leaves the way forward standing lets
    # redo go to a state that edit overwrote
    assert ungrouped["seen"] != good["seen"]
    assert kept["seen"] != good["seen"]
    assert kept["seen"][3] == "s4"


# -- 2. discard ---------------------------------------------------------------

@needs_node
def test_discard_keeps_the_edits_one_step_back():
    steps = [edit("s1", "a", 0), {"do": "dropped", "state": "s0"},
             {"do": "back"}, {"do": "forward"}]
    good, forgets = run_node([
        {"op": "history", "start": "s0", "steps": steps},
        {"op": "history", "start": "s0", "steps": steps,
         "broken": "forgets"}])
    assert good["seen"] == ["s1", "s0"]
    # the failure by construction: a discard that drops the edits with no
    # step back cannot bring them back
    assert forgets["seen"] != good["seen"] and "s1" not in forgets["seen"]


# -- 3. what is edited and what a filter shows --------------------------------

@needs_node
def test_a_rule_is_edited_where_it_differs_and_a_filter_shows_what_it_says():
    jobs = [{"op": "edited", "rules": RULES, "cur": EDITED},
            {"op": "edited", "rules": RULES, "cur": SAVED},
            {"op": "groups", "rules": RULES, "cur": EDITED},
            {"op": "groups", "rules": RULES, "cur": EDITED,
             "broken": "counts_all"}]
    jobs += [{"op": "passes", "rules": RULES, "cur": EDITED, "filter": f}
             for f in ("all", "edited", "own")]
    jobs.append({"op": "passes", "rules": RULES, "cur": EDITED,
                 "filter": "edited", "broken": "shows_all"})
    (edited, none, groups, counted, everything, only_edited, own,
     shows_all) = run_node(jobs)
    assert edited == ["a", "c"] and none == []
    assert groups == {"One": 1, "Two": 1}
    assert everything == ["a", "b", "c", "d"]
    assert only_edited == ["a", "c"]
    assert own == ["a", "c"]        # a is set by the profile, c declared by it
    # the failures by construction: a count of every rule, and a filter that
    # shows everything, are not what the module answers
    assert counted != groups
    assert shows_all != only_edited
    # a rule edited back to its saved value is no longer edited, and a rule
    # the profile does not set is not "own"
    back = run_node([{"op": "edited", "rules": RULES,
                      "cur": {**EDITED, "a": 1}},
                     {"op": "passes", "rules": RULES, "cur": SAVED,
                      "filter": "own"}])
    assert back[0] == ["c"] and back[1] == ["a", "c"]


# -- 4. the list after a save -------------------------------------------------

@needs_node
def test_a_save_lists_what_the_server_says_it_changed():
    saved = {"saved": True, "file": "rules.json", "writes": "changed",
             "changed": [{"name": "a", "title": "A", "from": 1, "to": 2}]}
    refused = {"saved": False, "reason": "moved", "message": "moved"}
    got, none, nothing, loose = run_node([
        {"op": "saved", "answer": saved},
        {"op": "saved", "answer": refused},
        {"op": "saved", "answer": None},
        {"op": "saved", "answer": refused, "broken": "any_answer"}])
    assert got == {"file": "rules.json", "writes": "changed",
                   "changed": saved["changed"]}
    assert none is None and nothing is None
    # the failure by construction: a list made of any answer is not none
    assert loose is not None


# -- 5. the numbers a count is made against -----------------------------------

@needs_node
def test_a_count_is_made_against_whole_numbers_of_the_rules_that_say_so():
    rules = [{"name": "max_tokens", "counted_against": True},
             {"name": "temperature", "counted_against": False},
             {"name": "word_joiners", "counted_against": True},
             {"name": "fraction", "counted_against": True}]
    cur = {"max_tokens": 4096, "temperature": 7, "word_joiners": "-",
           "fraction": 0.5}
    assert run_node([{"op": "numbers", "rules": rules, "cur": cur}])[0] \
        == {"max_tokens": 4096}
    # the failures by construction: an emptied field is no number
    assert run_node([{"op": "numbers", "rules": rules,
                      "cur": {**cur, "max_tokens": None}}])[0] == {}
