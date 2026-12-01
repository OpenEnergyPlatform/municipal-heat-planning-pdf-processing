"""
wording.py: What the answer loop says around the prompts.

The prompts belong to the profile; so does everything the loop wraps around
them: the heading over the user's task, the labels inside the history block,
the sentence that tells the model to answer NOW. The core assembles those
pieces and does not write them: it cannot know whether the reader is holding a
German heat plan or an English scenario study.

A profile writes them in `profiles/<name>/prompts/inference/phrases.json`
(`docpipe/phrases.py`; a table in its `inference.py` until 2026-11-10). A
profile that extends another one writes only the pieces it words
differently: its file is laid over those of the profile it extends.

The words of the app's pages come the same way, from the profile's
`prompts/chat/phrases.json` (`CHAT`; its `inference.py` until 2026-11-19,
owner request A2: so that they have a place in the page and are edited
where the other sentences are). A person reads them where a model reads the
sentences: the labels of the pages and of the picker, the tag after a
document's name and the noun for one (`UI_REQUIRED`), the name of each axis
of the spec where the chat shows a value's coordinates (`axis_<axis>`), why
the graph route did not answer (`graph_note_<reason>`), and the marker and
note of a value read off a figure (`readoff_marker`, `readoff_note`). Both
tables are checked for the entries the core asks for (`REQUIRED`,
`CHAT_REQUIRED`).

Author: Felix Vossel
"""
from __future__ import annotations

import logging
from typing import Optional

from .. import phrases as phrase_files
from .. import shared
from ..profile import ENV_VAR, Profile, active_profile, load_profile

MODULE = "inference"
# The module of the words a person reads in the app (`docpipe/phrases.py`).
CHAT = "chat"
# The families of the chat's words besides those of its pages, by the
# prefix of their names: the name of an axis of the spec, and why the graph
# route did not answer, a sentence for each reason of `kg_route.REASONS`.
AXIS_PREFIX = "axis_"
GRAPH_NOTE_PREFIX = "graph_note_"

log = logging.getLogger(__name__)

# Checked as a set at load time: a profile that forgets one should hear about
# it when the stage is imported, not three hours into a batch.
REQUIRED = frozenset({
    "task_heading", "history_heading", "history_task", "history_phrase",
    "history_answer",
    "code_heading", "exec_stdout", "exec_empty", "exec_failed",
    "exec_unknown", "exec_recover", "exec_too_long",
    "compute_heading", "compute_guide", "compute_guide_final",
    "image_heading", "image_uncaptioned", "image_unavailable",
    "image_guide", "image_guide_final", "image_part", "readoff_heading",
    "citation_quotes", "citation_page", "citation_page_unknown",
    "citation_section", "citation_table", "citation_figure",
    "readoff_value", "exec_none", "image_requested",
    "chat_parameter_question",
    "pick_outside",
})


# The words of the app's pages: what a person reads and clicks, as
# opposed to PHRASES, which a model reads. Same rule, same check.
UI_REQUIRED = frozenset({
    "title_fallback", "page_chat", "page_review",
    "selection", "include_old", "no_documents",
    "no_match", "whole_corpus", "whole_corpus_help",
    "compare_help", "choose_one", "scopes",
    "scopes_help", "format", "format_prose",
    "stub_mode", "anchor", "image_upload",
    "image_mode", "image_and_text", "image_only",
    "chat_input", "choose_scope", "with_image",
    "preparing", "recheck", "all_examined",
    "no_hits", "nothing_backed", "no_answer_context",
    "statements_dropped", "replies_unreadable", "answer_unreadable",
    "computed_from", "run_label",
    "compare_dropped", "compare_note", "compare_too_few",
    "compare_failed", "column_document", "column_answer",
    "column_citations", "document_nothing", "show_evidence",
    "show_compute", "compute_no_output", "compute_error",
    "read_off", "open_pdf", "show_context",
    "show_page", "page_not_located", "page_no_file", "page_failed_library",
    "page_failed_open", "page_failed_range", "page_failed_draw",
    "download_pdf", "no_profile",
    "values_heading", "values_note", "values_more",
    "values_level", "index_model_differs",
    "conversation_full",
    "values_no_store", "values_no_parameter", "values_no_values",
    "values_where", "values_used", "values_details",
    "reason_exhausted", "reason_unbacked", "reason_unanswered",
    "reason_conflict", "reason_computed", "reason_read_off",
    "reason_catalogue",
    "reason_not_located", "reason_review_disagree", "reason_page_transcribed",
    "route", "route_help", "route_auto", "route_harvest", "route_graph",
    "route_documents",
    "review_heading", "review_intro", "review_no_harvest",
    "review_by", "review_by_missing", "review_progress",
    "review_none_open", "review_parameter_filter", "review_all_parameters",
    "review_value", "review_field", "review_open",
    "review_correct", "review_wrong", "review_expected",
    "review_note", "review_save", "review_skip",
    "review_nothing_decided", "review_saved", "review_missing_heading",
    "review_missing_intro", "review_missing_document", "review_missing_parameter",
    "review_missing_value", "review_missing_unit", "review_missing_quote",
    "review_missing_page", "review_missing_save", "review_missing_needs",
    "review_checked_heading", "review_checked_intro", "review_checked_save",
    "review_checked_all",
    # The picker's labels (docpipe/inference/catalog.py): the tag after a
    # document's name, and the noun for a profile that names none.
    "version_current", "version_old", "document_noun_fallback",
})
# What the chat cannot run without: the words of its pages and the marker
# and note of a value read off a figure.
CHAT_REQUIRED = UI_REQUIRED | {"readoff_marker", "readoff_note"}
# What the editor says of the chat's words beside each (`docpipe edit`).
CHAT_NOTES = {
    "readoff_marker": (
        "How an answer that says itself that it read values off a figure is "
        "recognised, in the answer's own language."),
    "readoff_note": (
        "Appended to an answer with values read off a figure unless it says "
        "so itself."),
}


# What a comment said above a sentence while the sentences were tables in
# the profiles' modules, each above the sentence it stood before: said once
# here, and shown there by the editor (`docpipe edit`).
NOTES = {
    "compute_guide": (
        "How a statement about a number the code printed, or one read off a "
        "requested image, is given: told in the message that brings the "
        "output or the image, not before: each request is told what it is "
        "to do."),
    "citation_quotes": (
        "The citation under the answer, which the model also reads as "
        "`source`."),
    "readoff_value": (
        "What the loop splices into a reading, a failed run and an image "
        "part."),
}

BUILT_IN = "default"
# Threads change it: the fallback is said once, by the first to find it.
_said_fallback = shared.Shared([], "fallback profile said")


def chat_profile(profile: Optional[Profile] = None) -> Profile:
    """The profile the answer loop reads from: the one given, else the one
    in force, else the built-in one.

    The chat starts on any corpus, and its pages already take their words
    from the built-in profile when none is named; its prompts and phrases
    follow, so the first question is answered in English instead of stopping.
    The fallback is here and not in `prompts.load` or `require_profile`: the
    stages that write a corpus keep their stop without a profile, because a
    forgotten flag there would start a real run on the wrong prompts. Said
    once per process, since the loop asks for a profile on every hit.
    """
    profile = profile or active_profile()
    if profile is not None:
        return profile
    profile = load_profile(BUILT_IN)
    with _said_fallback.changing() as said:
        first = not said
        if first:
            said.append(profile.name)
    if first:
        log.warning("chat: no profile is named, so the answer loop reads its "
                    "prompts and phrases from the built-in profile %r; name "
                    "another with --profile, `profile` in docpipe.toml or "
                    "$%s", profile.name, ENV_VAR)
    return profile


# Complete tables per profile name: built once, whole before any thread sees
# one.
_checked = shared.PerKey("inference phrases")


def phrases(profile: Optional[Profile] = None) -> dict:
    """The profile's labels and guides, complete.

    Cached: citation_label asks once per retrieval hit, and the completeness
    check has nothing new to say the second time.
    """
    profile = chat_profile(profile)

    def build() -> dict:
        got = phrase_files.table(profile, MODULE)
        missing = sorted(REQUIRED - set(got))
        if missing:
            raise LookupError(
                f"the inference sentences of profile {profile.name!r} are "
                f"missing {missing} "
                f"({phrase_files.path_of(profile, MODULE)})")
        return got
    return _checked.get(profile.name, build)


_chat_checked = shared.PerKey("chat words")


def chat_words(profile: Optional[Profile] = None) -> dict:
    """Every word of the chat a person reads (`CHAT`), complete: the
    profile's file laid over those of the profiles it extends. Without a
    profile they are those of the profile the package brings itself: the app
    starts on any corpus, and what it shows then is in English. A name of
    none of its families is refused: no page would show it."""
    profile = profile or active_profile() or load_profile(BUILT_IN)

    def build() -> dict:
        got = phrase_files.table(profile, CHAT)
        missing = sorted(CHAT_REQUIRED - set(got))
        extra = sorted(key for key in got if key not in CHAT_REQUIRED
                       and not key.startswith((AXIS_PREFIX,
                                               GRAPH_NOTE_PREFIX)))
        if missing or extra:
            raise LookupError(
                f"the chat words of profile {profile.name!r} are missing "
                f"{missing} and have {extra} no page uses "
                f"({phrase_files.path_of(profile, CHAT)})")
        return got
    return _chat_checked.get(profile.name, build)


def ui(profile: Optional[Profile] = None) -> dict:
    """The words of the app's pages and of the picker, complete
    (`chat_words`, those of `UI_REQUIRED`)."""
    got = chat_words(profile)
    return {key: got[key] for key in got if key in UI_REQUIRED}


def axis_names(profile: Optional[Profile] = None) -> dict:
    """{axis: its name in the profile's words} where the chat shows a
    value's coordinates; an axis the profile does not name is shown by its
    key."""
    return {key[len(AXIS_PREFIX):]: value
            for key, value in chat_words(profile).items()
            if key.startswith(AXIS_PREFIX)}


def graph_notes(profile: Optional[Profile] = None) -> Optional[dict]:
    """{reason of kg_route.REASONS: why the graph route did not answer, in
    the profile's words}; None where the profile words none."""
    got = {key[len(GRAPH_NOTE_PREFIX):]: value
           for key, value in chat_words(profile).items()
           if key.startswith(GRAPH_NOTE_PREFIX)}
    return got or None


def readoff(profile: Optional[Profile] = None) -> tuple:
    """(marker, note) for values the model read off a figure.

    The note is appended unless the answer already says so itself, and the
    marker is how that is recognised — both in the answer's own language.
    """
    got = chat_words(chat_profile(profile))
    return got["readoff_marker"], got["readoff_note"]
