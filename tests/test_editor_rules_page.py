"""
test_editor_rules_page.py: what the rules drawer of `docpipe edit` is sent
(owner request 2026-11-27, "Bau alles wie vorgeschlagen"; points 6, 9 and 15
of the review of the editor).

The promises, one sentence each, each with a case that breaks it by
construction:

1. Every choice of every choice rule of the core and of both profiles, in
   the rules file and in the graph file, has a short name AND one sentence,
   AND no rule has words for a choice it does not offer.
2. The page is sent those words by the key of each choice, as the rule
   declares them, and nothing for a rule that declares none.
3. A rule is sent the steps of the saved flow whose kind reads it, each once,
   AND no step of a kind that does not read it.
4. A reply counts as cut off exactly where its request ended at its limit,
   AND only a request that came back with a finish reason counts as replied.
5. A count of answer tokens against a limit counts the replies with more
   tokens than the limit, nothing at the limit.
6. A rule with a counter is told what the request log says only where there
   is a log, and a rule with no counter is told nothing.
7. Every rule that has a counter is a rule the run knows.

Author: Felix Vossel
"""
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from docpipe import graphfile, rules
from docpipe.editor import measured, rulespage
from docpipe.extraction import flow as flow_map
from docpipe.profile import load_profile

from test_editor_flow import harvest, make_app, post, profile  # noqa: F401

PROFILES = ("kwp", "scenarios")


def choice_rules() -> dict:
    """{(profile, name): Rule} of every choice rule a profile shows: the
    core's, its rules file's and its graph file's."""
    out = {("core", name): one for name, one in rules.BY_NAME.items()
           if one.kind == "choice"}
    for name in PROFILES:
        prof = load_profile(name)
        for rule_name, one in {**rules.registry(prof),
                               **graphfile.declared(prof)}.items():
            if one.kind == "choice":
                out[(name, rule_name)] = one
    return out


def faults(one) -> list:
    """What is wrong with the words of a rule: a choice without a name or
    without a sentence, a word for a choice the rule does not offer."""
    out = []
    said = {choice: (name, sentence) for choice, name, sentence in one.words}
    for choice in one.choices:
        name, sentence = said.get(choice, ("", ""))
        if not name.strip():
            out.append(f"{choice}: no name")
        if not sentence.strip():
            out.append(f"{choice}: no sentence")
    out += [f"{choice}: not a choice" for choice in said
            if choice not in one.choices]
    return out


# -- 1. the words of every choice ---------------------------------------------

def test_every_choice_of_every_choice_rule_has_a_name_and_a_sentence():
    found = choice_rules()
    assert len(found) >= 60, "almost no choice rule found"
    bad = {key: faults(one) for key, one in found.items() if faults(one)}
    assert not bad, bad
    # the failures by construction: a choice left without words, one with a
    # blank name, a word for a choice the rule does not offer
    one = rules.BY_NAME["answer_leaves_out"]
    assert faults(dataclasses.replace(one, words=one.words[:-1])) \
        == [f"{one.choices[-1]}: no name", f"{one.choices[-1]}: no sentence"]
    blank = (one.words[0][0], " ", one.words[0][2]),
    assert faults(dataclasses.replace(one, words=blank + one.words[1:])) \
        == [f"{one.words[0][0]}: no name"]
    extra = one.words + (("made_up", "A name", "A sentence."),)
    assert faults(dataclasses.replace(one, words=extra)) \
        == ["made_up: not a choice"]


# -- 2. what the page is sent -------------------------------------------------

def view_of(name: str, tab: str) -> dict:
    return rulespage.view(load_profile(name), tab, None,
                          lambda path: Path(path).name)


def test_the_page_is_sent_the_words_of_each_choice_by_its_key():
    sent = {}
    for name in PROFILES:
        for tab in rules.TABS:
            for row in view_of(name, tab)["rules"]:
                if row["kind"] == "choice":
                    sent[(name, row["name"])] = row
    assert ("kwp", "answer_leaves_out") in sent and len(sent) >= 55
    for (_name, rule_name), row in sent.items():
        assert set(row["words"]) == set(row["choices"]), rule_name
        assert all(w["name"] and w["sentence"] for w in row["words"].values())
    one = rules.BY_NAME["answer_leaves_out"]
    said = {choice: {"name": name, "sentence": sentence}
            for choice, name, sentence in one.words}
    assert sent[("kwp", "answer_leaves_out")]["words"] == said
    # the failure by construction: a rule that declares no words is sent
    # none, however many choices it has
    bare = dataclasses.replace(one, words=())
    assert rulespage.words_of(bare) == {} and rulespage.words_of(one) == said


# -- 3. the steps that read a rule --------------------------------------------

def test_a_rule_is_sent_the_steps_of_the_saved_flow_that_read_it():
    prof = load_profile("kwp")
    tree = flow_map.tree_of(prof)
    by_kind = rulespage.steps_by_kind(tree)
    one = rules.BY_NAME["lines_around"]
    got = rulespage.read_at(one, by_kind)
    ids = [step["id"] for step in got]
    assert ids and len(ids) == len(set(ids))
    every = [(str(node.get("id") or ""), rules.step_kind(node))
             for node, _frames in flow_map.walk(tree)]
    assert sorted(ids) == sorted(i for i, kind in every if kind in one.steps)
    assert all(step["kind"] in one.steps for step in got)
    # the drawer is sent exactly that, for the rule's tab
    row = next(r for r in rulespage.view(
        prof, one.tab, None, lambda path: Path(path).name, None,
        by_kind)["rules"] if r["name"] == "lines_around")
    assert row["read_at"] == got
    # the failures by construction: a step of a kind that does not read the
    # rule is no step of it, a kind named twice gives each step once, and a
    # rule no step reads has none
    stray = {"id": "stray", "kind": "write"}
    assert "write" not in one.steps
    plus = {**by_kind, "write": by_kind.get("write", []) + [stray]}
    assert stray not in rulespage.read_at(one, plus)
    assert stray in [s for steps in plus.values() for s in steps]
    twice = dataclasses.replace(one, steps=("coord", "coord"))
    got_twice = rulespage.read_at(twice, by_kind)
    assert len(got_twice) == len({s["id"] for s in got_twice}) \
        == len(by_kind["coord"])
    assert rulespage.read_at(dataclasses.replace(one, steps=()),
                             by_kind) == []
    assert rulespage.read_at(one, None) == []


# -- 4. replies cut off and replied -------------------------------------------

def asked(**more) -> dict:
    return {"kind": "find", **more}


def test_a_reply_is_cut_off_where_its_request_ended_at_its_limit():
    found = measured.facts([
        asked(finish="stop", completion_tokens=100, prompt_tokens=900),
        asked(finish="length", completion_tokens=512, prompt_tokens=700),
        asked(completion_tokens=50)])
    assert (found["replied"], found["cut_off"]) == (2, 1)
    assert found["tokens"] == {"completion": [100, 512, 50],
                               "together": 1_212}
    # the failures by construction: a request with no finish reason got no
    # reply and counts as none; a reply that stopped by itself is not cut off
    assert measured.facts([asked()])["replied"] == 0
    assert measured.facts([asked(finish="stop")])["cut_off"] == 0
    # several logs count as one
    both = measured.joined([found, found])
    assert (both["replied"], both["cut_off"], both["tokens"]["together"]) \
        == (4, 2, 1_212) and len(both["tokens"]["completion"]) == 6


# -- 5. answer tokens against a limit -----------------------------------------

def test_a_reply_is_longer_than_a_limit_only_where_it_has_more_tokens():
    found = measured.facts([asked(finish="stop", completion_tokens=n)
                            for n in (100, 512, 513)])
    said = measured.rules_say(found, {"max_tokens": 512})["max_tokens"]
    assert any("1 had more than 512 tokens; the longest had 513" in s
               for s in said)
    # the failures by construction: a reply at the limit is not over it, and
    # without a limit nothing is said against one
    at = measured.facts([asked(finish="stop", completion_tokens=512)])
    assert any("0 had more than 512 tokens" in s for s in
               measured.rules_say(at, {"max_tokens": 512})["max_tokens"])
    assert not any("had more than" in s for s in
                   measured.rules_say(found, {})["max_tokens"])
    assert not any("had more than" in s for s in
                   measured.rules_say(found, {"max_tokens": True})
                   .get("max_tokens", []))


# -- 6. a counter says something only where the log does ----------------------

def test_a_rule_with_a_counter_is_told_only_what_its_log_says():
    cut = measured.facts([asked(finish="length"), asked(finish="stop")])
    assert measured.rules_say(cut)["least_answer_tokens"] \
        == ["1 reply of 2 ended cut off at its limit."]
    clean = measured.facts([asked(finish="stop")] * 3)
    assert measured.rules_say(clean)["least_answer_tokens"] \
        == ["None of the 3 replies ended cut off at its limit."]
    again = measured.facts([asked(answer="{}", attempt=1),
                            asked(answer="{}", attempt=2)])
    assert measured.rules_say(again)["retry_wait_s"][0].startswith(
        "2 replies were read; 1 needed more than one attempt.")
    # the failures by construction: no request says nothing, a rule with no
    # counter has no entry, and a log without a reply says nothing of a cut
    assert measured.rules_say(measured.facts([])) == {}
    assert "quote_min_chars" not in measured.rules_say(cut)
    assert "least_answer_tokens" not in measured.rules_say(
        measured.facts([asked()]))


def test_the_page_is_told_the_counters_only_where_a_harvest_has_a_log(
        tmp_path, profile, harvest):  # noqa: F811
    app = make_app(tmp_path, profile, harvest)
    status, told = post(app, "/api/rules/measured", {"numbers": {
        "max_tokens": 1}})
    assert (status, told["harvest"], told["why"], told["requests"]) \
        == (200, True, None, 8)
    assert told["says"]["least_answer_tokens"] \
        == ["None of the 8 replies ended cut off at its limit."]
    assert any("8 had more than 1 tokens" in s
               for s in told["says"]["max_tokens"])
    assert set(told["says"]) <= set(measured.RULE_COUNTERS)
    # the failures by construction: no harvest folder, and a folder with no
    # request log, say nothing
    bare = post(make_app(tmp_path, profile), "/api/rules/measured", {})[1]
    assert bare["says"] == {} and not bare["harvest"] and bare["why"]
    (tmp_path / "empty").mkdir()
    empty = post(make_app(tmp_path, profile, tmp_path / "empty"),
                 "/api/rules/measured", {})[1]
    assert empty["says"] == {} and empty["harvest"] and empty["why"]


# -- 7. a counter belongs to a rule -------------------------------------------

def test_every_counter_belongs_to_a_rule_the_run_knows():
    assert set(measured.RULE_COUNTERS) <= set(rules.BY_NAME)
    assert set(measured.COUNTED_AGAINST) <= set(measured.RULE_COUNTERS)
    assert all(rules.BY_NAME[name].kind in ("whole", "number")
               for name in measured.COUNTED_AGAINST)
    # the failure by construction: a counter named for no rule is found
    assert {"no_such_rule": ("cut_off",)}.keys() - set(rules.BY_NAME)
