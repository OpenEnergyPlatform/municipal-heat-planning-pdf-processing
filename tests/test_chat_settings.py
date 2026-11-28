"""
test_chat_settings.py: what the chat fixed in code is now set in the page
(owner approval 2026-11-27 of the review of the editor, points 4 and the
chat part of 2).

The promises, in one sentence each; each has a case that breaks it by
construction:

1. The chat's search step passes how it mixes the two searches, how much
   more than the hits wanted it fetches and its cap to the search, with
   today's values as the defaults AND the search uses them (the rank fusion
   weighs by them, the index is asked for what they say).
2. The graph step asks for at least one of the dimensions its setting names
   (today's three by default; none named: any dimension).
3. The values step asks for as many values as its setting says where it has
   one, and sends nothing of its own where it has none.
4. The chat's minimum length of a quote is the rule `quote_min_chars` of the
   harvest AND its split depth and the longest wait are rules of their own
   with today's values AND the setting nothing read is gone.
5. The data server's default result count is a setting (50 by default).
"""
from __future__ import annotations

import contextlib
import sqlite3
import types

import pytest

from docpipe import rules, settings
from docpipe.inference import chatflow, config, hybrid, kg_route, llm_client


# -- 1: the search -------------------------------------------------------------

def search_node(**own) -> dict:
    return {"id": "search", "box": "search", "set": own}


def test_the_search_step_has_today_s_mix_by_default():
    node = search_node()
    assert chatflow.setting(node, "fuse_k") == hybrid.RRF_K
    assert chatflow.setting(node, "overfetch") == hybrid.OVERFETCH
    assert chatflow.setting(node, "max_fetch") == hybrid.MAX_FETCH


def test_a_corpus_searches_with_the_mix_of_the_step():
    from docpipe.inference import answer
    seen = []

    def retrieve(*args, **more):
        seen.append(more)
        return []

    corpus = answer.Corpus(conn=None, index=None, id_to_pos={},
                           embed=lambda item: ([0.0], False),
                           resolve_image=lambda path: None, retrieve=retrieve)
    node = search_node(fuse_k=7, overfetch=3, max_fetch=99)
    mixed = chatflow.mixed(corpus, *(chatflow.setting(node, key) for key in
                                     ("fuse_k", "overfetch", "max_fetch")))
    answer.search_hits("q", "p", [0.0], mixed, None, [config.SCOPE_TEXT], top_k=5)
    mix = ("fuse_k", "overfetch", "max_fetch")
    assert {k: seen[0][k] for k in mix} == {"fuse_k": 7, "overfetch": 3,
                                            "max_fetch": 99}
    # broken by construction: the unmixed corpus carries none of it
    answer.search_hits("q", "p", [0.0], corpus, None, [config.SCOPE_TEXT], top_k=5)
    assert not set(mix) & set(seen[1])


def test_the_rank_fusion_weighs_by_its_k():
    rankings = [["a", "b"], ["c", "b"]]
    # b is second in both: 2 / (k + 2) against 1 / (k + 1) for the others
    assert hybrid.fuse(rankings, 60)[0][0] == "b"
    assert hybrid.fuse(rankings, 0)[0][0] == "a"      # k 0: a tie, first held
    # broken by construction: a fusion that ignored k would not differ
    assert hybrid.fuse(rankings, 60) != hybrid.fuse(rankings, 0)
    assert hybrid.fuse(rankings) == hybrid.fuse(rankings, hybrid.RRF_K)


class Index:
    """An index of many vectors that finds no owner: it records how much it
    was asked for."""
    ntotal = 100000

    def __init__(self):
        self.asked = []

    def search(self, query, count):
        import numpy as np
        self.asked.append(count)
        return (np.zeros((1, count), dtype="float32"),
                np.arange(count, dtype="int64").reshape(1, count))


def asked_for(**mix) -> list:
    conn = sqlite3.connect(":memory:")
    conn.execute('CREATE TABLE "Embeddings" ("faiss_id" INTEGER, '
                 '"embedding_type" TEXT, "owner_kind" TEXT, "owner_id" '
                 'INTEGER)')
    index = Index()
    hybrid.dense_corpus(conn, index, ["section_text"], [0.0, 1.0], 5, **mix)
    return index.asked


def test_the_index_is_asked_for_what_the_mix_says():
    assert asked_for() == [40, 160, 640, 2560, 4096]
    assert asked_for(overfetch=2, max_fetch=100) == [10, 40, 100]
    # broken by construction: a cap that was ignored would ask for more
    assert max(asked_for(overfetch=2, max_fetch=100)) < max(asked_for())


# -- 2: the graph --------------------------------------------------------------

def test_a_question_is_answerable_by_the_dimensions_of_the_setting():
    node = {"id": "c", "box": "graph_coordinates"}
    said = chatflow.setting(node, "axes")
    assert kg_route.deciding_axes(said) == kg_route.DECIDING_AXES
    assert kg_route.answerable({"year": 2030}, said)
    assert not kg_route.answerable({"carrier": "gas"}, said)
    # the dimensions are the page's to name
    assert kg_route.answerable({"carrier": "gas"}, "carrier")
    assert not kg_route.answerable({"year": 2030}, "carrier")
    # none named: any dimension named is enough, none named is not
    assert kg_route.answerable({"carrier": "gas"}, "")
    assert not kg_route.answerable({}, "")


def graph_turn(coordinates: dict):
    put = {}
    turn = types.SimpleNamespace(
        question="q", put=put.__setitem__,
        progress=lambda label: contextlib.nullcontext(),
        services=types.SimpleNamespace(words={}))
    return turn, put


def test_the_graph_step_falls_back_without_a_deciding_dimension(monkeypatch):
    hooks = types.SimpleNamespace(prompt=None, spec=None, axes=())
    monkeypatch.setattr(chatflow, "_hooks", lambda turn: hooks)
    monkeypatch.setattr(kg_route, "to_coordinates",
                        lambda *args: {"carrier": "gas"})
    turn, put = graph_turn({})
    chatflow._graph_coordinates({"id": "c", "box": "graph_coordinates"}, turn)
    assert put["graph"]["reason"] == "no_coordinates"
    turn, put = graph_turn({})
    chatflow._graph_coordinates(
        {"id": "c", "box": "graph_coordinates", "set": {"axes": "carrier"}},
        turn)
    assert "graph" not in put and put["coordinates"] == {"carrier": "gas"}


# -- 3: the values -------------------------------------------------------------

def test_the_values_step_sends_a_limit_only_where_it_has_one():
    calls = []

    class Services:
        def values_outcome(self, *args, **more):
            calls.append(more)
            return None

    def turn():
        return types.SimpleNamespace(
            question="q", document_id=None, vars={}, services=Services(),
            put=lambda name, value: None)

    chatflow._values_pick({"id": "v", "box": "values_pick"}, turn())
    chatflow._values_pick(
        {"id": "v", "box": "values_pick", "set": {"limit": 7}}, turn())
    assert calls == [{}, {"limit": 7}]


# -- 4: the requests -----------------------------------------------------------

ITEM = {"text": "Die GmbH Nord liefert die Wärme."}


def test_the_chat_s_quote_minimum_is_the_rule_of_the_harvest():
    nine = "GmbH Nord"
    assert len(nine) == 9
    assert llm_client._quote_is_grounded(nine, [ITEM])            # 8 holds
    with rules.overlaid(quote_min_chars=10):
        assert not llm_client._quote_is_grounded(nine, [ITEM])
    # a quote of 7 characters is short at the default, whatever it says
    assert not llm_client._quote_is_grounded("GmbH No", [ITEM])
    with rules.overlaid(quote_min_chars=7):
        assert llm_client._quote_is_grounded("GmbH No", [ITEM])


def test_the_split_depth_and_the_wait_are_rules_with_today_s_values():
    assert rules.get("chat_split_depth") == 3
    assert rules.get("chat_backoff_most_s") == 10
    assert rules.problem("chat_split_depth", 0) is None
    assert rules.problem("chat_split_depth", -1) is not None
    assert rules.problem("chat_backoff_most_s", -1) is not None


def asked_splittable(depth: int) -> bool:
    seen = []

    def ask(shape, messages, temperature, splittable=False):
        seen.append(splittable)
        return {"statements": [], "complete": True}

    items = [{"index": 0, "text": "a", "source": "s"},
             {"index": 1, "text": "b", "source": "s"}]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(llm_client, "_ask", ask)
        llm_client.answer_from_sources("q", items, _depth=depth)
    return seen[0]


def test_a_cut_off_request_is_halved_as_often_as_the_rule_says():
    assert asked_splittable(2) is True
    assert asked_splittable(3) is False
    with rules.overlaid(chat_split_depth=5):
        assert asked_splittable(4) is True
        assert asked_splittable(5) is False
    with rules.overlaid(chat_split_depth=0):
        assert asked_splittable(0) is False


def test_the_wait_before_asking_again_stops_at_the_rule():
    slept = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(llm_client.time, "sleep", slept.append)
        patch.setattr(llm_client, "LLM_MAX_RETRIES", 100)
        for attempt in (1, 4, 5, 8):
            llm_client._backoff(attempt)
        assert slept == [2, 8, 10, 10]
        slept.clear()
        with rules.overlaid(chat_backoff_most_s=3):
            for attempt in (1, 4):
                llm_client._backoff(attempt)
        assert slept == [2, 3]


def test_the_setting_nothing_read_is_gone():
    names = {one.env for one in settings.SETTINGS}
    assert "EXTRACT_SPLIT_DEPTH" not in names
    assert "SERVE_FIND_LIMIT" in names


# -- 5: the data server --------------------------------------------------------

def test_the_data_server_s_default_count_is_a_setting(monkeypatch):
    from docpipe.serve import tools
    monkeypatch.delenv("SERVE_FIND_LIMIT", raising=False)
    assert tools._find_default() == 50
    monkeypatch.setenv("SERVE_FIND_LIMIT", "12")
    assert tools._find_default() == 12
    # held to what one answer carries
    monkeypatch.setenv("SERVE_FIND_LIMIT", "100000")
    assert tools._find_default() == tools.MAX_LIMIT
    # broken by construction: a text that is no number does not stop a call
    monkeypatch.setenv("SERVE_FIND_LIMIT", "many")
    assert tools._find_default() == 50
