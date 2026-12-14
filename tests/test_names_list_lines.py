"""The request for the entry of a name shows the document's list with the
line each entry was first read in, and a name it calls new is asked once
more against the list as it is then where the list has grown meanwhile
(owner decision 2026-11-25, on the OEKG's review of a bundle: one scenario
stood twice, under its short name and under its name in full).

1. Each entry stands with the line it was first read in where the rule
   `names_list_lines` is on, AND bare where it is off, AND an entry read
   without a line stands bare.
2. Two names for one thing asked at the same moment become one entry: the
   one whose request called it new while the list grew is asked once more,
   against the list as it is then, AND with the rule
   `names_new_asked_again` off both become entries.
3. A name called new while the list did not grow becomes an entry without
   a second request, AND a name the second request still calls new becomes
   one too.
"""
import contextvars
import threading

import pytest

from docpipe import rules
from docpipe.extraction.addressed import Counts, Found, Names
from docpipe.extraction.units import Line

from conftest import joined, step_node
from test_addressed import (SCENARIOS, TEXT, Model, listed_names,
                            named_new, plan_of, reader_of)


@pytest.fixture(autouse=True)
def fresh():
    rules.reset()
    yield
    rules.reset()


def at(values: dict):
    """What the engine does around the step that asks a name, which sets
    *values*."""
    return rules.in_step(rules.stepped(step_node("names"), values))


def read_at(text: str, words: str) -> Found:
    """*words* read in a line of *text*."""
    return Found(lines=[(Line(1, text), TEXT)], words=words)


def scenario_plan():
    plan = plan_of(TEXT)
    plan.names["scenario"] = Names("scenario")
    return plan


# -- 1. the line of an entry --------------------------------------------------

def lists_shown(**values) -> list:
    model = Model()                              # every name is new
    plan = scenario_plan()
    reader = reader_of(model, spec=SCENARIOS)
    with at(values):
        reader.name_of(plan, "scenario", "REF", read_at(
            "The reference  scenario (REF)\nassumes current policies.",
            "REF"), Counts())
        reader.name_of(plan, "scenario", "Delayed", None, Counts())
        reader.name_of(plan, "scenario", "Rapid", None, Counts())
    return [listed_names(payload["list"])
            for payload, _ in model.of("names")]


def test_an_entry_stands_with_the_line_it_was_first_read_in():
    line = "The reference scenario (REF) assumes current policies."
    assert lists_shown() == [
        [], [f"1 REF (line: {line})"],
        # read without a line, the second entry stands bare
        [f"1 REF (line: {line})", "2 Delayed"]]
    # the failure by construction: the rule is off, every entry bare
    assert lists_shown(names_list_lines=False) == [
        [], ["1 REF"], ["1 REF", "2 Delayed"]]


# -- 2. two names for one thing, asked at the same moment ---------------------

def asked_at_once(**values) -> tuple:
    """(the entries of the list, the requests) where two names for one
    thing are asked at the same moment: each request is built before either
    is answered, and the model calls a name new where the list is empty and
    the entry it is where the list shows one."""
    built = threading.Barrier(2)
    seen: set = set()
    guard = threading.Lock()

    def names(payload, noted):
        with guard:
            first = payload["name"] not in seen
            seen.add(payload["name"])
        if first:
            built.wait(5)
        return {"entry": 1} if listed_names(payload["list"]) \
            else named_new(payload)

    model = Model(names=names)
    plan = scenario_plan()
    reader = reader_of(model, spec=SCENARIOS)

    def one(words):
        with at(values):
            reader.name_of(plan, "scenario", words,
                           read_at(f"{words} assumes little.", words),
                           Counts())

    threads = [threading.Thread(
        target=contextvars.copy_context().run, args=(one, words))
        for words in ("REF", "Reference scenario")]
    for thread in threads:
        thread.start()
    joined(*threads)
    return ([entry.label for entry in plan.names["scenario"].entries],
            model.of("names"))


def test_two_names_for_one_thing_asked_at_once_become_one_entry():
    entries, asked = asked_at_once()
    assert len(entries) == 1
    # both saw an empty list, and the one that came second is asked again
    assert [listed_names(payload["list"])
            for payload, _ in asked[:2]] == [[], []]
    (again,) = asked[2:]
    payload, noted = again
    assert noted.get("repeat") == 1
    assert listed_names(payload["list"]) == [
        f"1 {entries[0]} (line: {entries[0]} assumes little.)"]
    assert payload["name"] != entries[0]


def test_without_the_rule_both_become_entries():
    # the failure by construction
    entries, asked = asked_at_once(names_new_asked_again=False)
    assert sorted(entries) == ["REF", "Reference scenario"]
    assert len(asked) == 2


# -- 3. a name that is new ----------------------------------------------------

def test_a_new_name_is_asked_once_where_the_list_did_not_grow():
    model = Model()
    plan = scenario_plan()
    reader = reader_of(model, spec=SCENARIOS)
    reader.name_of(plan, "scenario", "REF", None, Counts())
    reader.name_of(plan, "scenario", "Delayed", None, Counts())
    assert [entry.label for entry in plan.names["scenario"].entries] == [
        "REF", "Delayed"]
    assert len(model.of("names")) == 2
    assert not any(noted.get("repeat") for _, noted in model.of("names"))


def test_a_name_still_new_against_the_grown_list_becomes_an_entry():
    built = threading.Barrier(2)
    seen: set = set()
    guard = threading.Lock()

    def names(payload, noted):
        with guard:
            first = payload["name"] not in seen
            seen.add(payload["name"])
        if first:
            built.wait(5)
        return named_new(payload)                # two things, two names

    model = Model(names=names)
    plan = scenario_plan()
    reader = reader_of(model, spec=SCENARIOS)

    def one(words):
        reader.name_of(plan, "scenario", words, None, Counts())

    threads = [threading.Thread(
        target=contextvars.copy_context().run, args=(one, words))
        for words in ("REF", "Delayed")]
    for thread in threads:
        thread.start()
    joined(*threads)
    assert sorted(entry.label for entry in plan.names["scenario"].entries) \
        == ["Delayed", "REF"]
    assert len(model.of("names")) == 3
