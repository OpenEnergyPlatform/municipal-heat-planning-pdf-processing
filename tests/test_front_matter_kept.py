"""Stage 4 never removes a section of the front matter of the first page or of
the title page, whatever action the model returns; a section elsewhere that
the model removes goes."""
from docpipe.refinement import refine
from docpipe.refinement.refine import _apply_actions, _front_pages, _page_of


def section(title, content, page):
    return {"title": title, "content": content, "tables": [], "figures": [],
            "segments": [{"page": page}], "pages": [page]}


def remove(sec):
    return {**sec, "_action": "remove"}


DOC = [section("Ken Oshiro, Mikiko Kainuma", "a Institute, Tokyo", 1),
       section("Introduction", "The study", 1),
       section("Contents", "1 ..... 3", 3)]


def test_the_author_section_of_the_first_page_survives_a_remove():
    applied, _ = _apply_actions([remove(s) for s in DOC[:1]], None,
                                _front_pages(DOC, None))
    assert [s["content"] for s in applied] == ["a Institute, Tokyo"]


def test_without_the_first_page_the_same_remove_takes_the_text():
    # the failure by construction: no first page known, the text goes
    applied, _ = _apply_actions([remove(DOC[0])], None, set())
    assert [s["content"] for s in applied] == [""]


def test_a_body_section_the_model_removes_still_goes():
    applied, _ = _apply_actions([remove(DOC[2])], None, _front_pages(DOC, None))
    assert [s["content"] for s in applied] == [""]


def test_the_first_page_is_the_lowest_page_any_section_carries():
    assert _page_of(DOC) == 1
    assert _page_of([{"title": "x", "content": ""}]) is None


# Promise: the front pages are the lowest page any section carries AND Stage
# 3's title page; Stage 4 removes no section starting on either, AND removes
# one starting elsewhere.
COVERED = [section("Repository cover", "Open access archive", 1),
           section("Ken Oshiro, Mikiko Kainuma", "a Institute, Tokyo", 2),
           section("Methods", "We model", 3)]


def test_the_front_pages_are_the_first_page_and_the_title_page():
    assert _front_pages(COVERED, 2) == {1, 2}
    assert _front_pages(COVERED, 89) == {1, 89}
    assert _front_pages(COVERED, None) == {1}
    assert _front_pages([{"title": "x", "content": ""}], None) == set()


def test_a_cover_and_the_author_section_of_title_page_two_survive_a_remove():
    applied, _ = _apply_actions([remove(s) for s in COVERED[:2]], None,
                                _front_pages(COVERED, 2))
    assert [s["content"] for s in applied] == ["Open access archive",
                                               "a Institute, Tokyo"]


def test_a_section_after_the_title_page_the_model_removes_goes():
    applied, _ = _apply_actions([remove(COVERED[2])], None,
                                _front_pages(COVERED, 2))
    assert [s["content"] for s in applied] == [""]


def test_a_section_starting_on_the_title_page_survives_though_it_runs_on():
    running = {**section("Ken Oshiro", "a Institute, Tokyo", 2),
               "segments": [{"page": 2}, {"page": 3}], "pages": [2, 3]}
    applied, _ = _apply_actions([remove(running)], None, {1, 2})
    assert [s["content"] for s in applied] == ["a Institute, Tokyo"]


# Promise: run_refine hands the title page Stage 3 wrote beside the sections
# (`title_page`) to the pass, so a section starting on it survives a remove
# the model returns, AND without it the same remove takes that section.
def refined(monkeypatch, tmp_path, data):
    monkeypatch.setattr(refine.providers, "client", lambda *a, **k: object())
    monkeypatch.setattr(refine, "_ask_window",
                        lambda window, client, prev: [remove(s) for s in window])
    out = refine.run_refine(tmp_path, data=data, force=True)
    return [s["content"] for s in out["sections"]]


def test_run_refine_keeps_the_title_page_stage_3_names(monkeypatch, tmp_path):
    data = {"sections": [dict(s) for s in COVERED], "title_page": 2}
    assert refined(monkeypatch, tmp_path, data) == ["Open access archive",
                                                    "a Institute, Tokyo"]
    # the failure by construction: no title page beside the sections
    data = {"sections": [dict(s) for s in COVERED]}
    assert refined(monkeypatch, tmp_path, data) == ["Open access archive"]


# Promise (owner decision 2026-12-14): a section the model marks as a page
# the publisher, a repository or the download put in front of the publication
# is a cover where the line the reply names stands character for character in
# it, AND then leaves the sections whole, its heading AND its pictures, on the
# first page AND before the first heading, AND is set aside, not deleted; a
# section marked so whose line does not stand in it, or that names none,
# stays; a "remove" of the same sections is still refused, and the
# publication after the cover stays.
IOP = [section("Dokument", "LETTER - OPEN ACCESS You may also like", 1),
       {**section("Ratcheting ambition", "To cite this article: Holz et al",
                  1), "figures": [{"id": "p1_img0", "caption": "licence"}]},
       section("Ratcheting ambition to limit warming", "Abstract text", 2)]


def cover(sec, line):
    return {**sec, "_action": "cover", "cover_line": line}


def test_a_cover_with_its_line_is_set_aside_whole_with_its_heading():
    aside = []
    applied, _ = _apply_actions(
        [cover(IOP[0], "You may also like"),
         cover(IOP[1], "To cite this article: Holz et al"), IOP[2]],
        None, _front_pages(IOP, 2), aside)
    assert [(s["title"], s["content"]) for s in applied] == [
        ("Ratcheting ambition to limit warming", "Abstract text")]
    assert [(s["title"], s["content"]) for s in aside] == [
        ("Dokument", "LETTER - OPEN ACCESS You may also like"),
        ("Ratcheting ambition", "To cite this article: Holz et al")]
    assert aside[1]["figures"] == [{"id": "p1_img0", "caption": "licence"}]
    assert "cover_line" not in aside[0]


def test_a_cover_line_in_the_heading_shows_it_too():
    aside = []
    marked = cover(section("This content was downloaded from IP 1.2.3.4",
                           "on 12/05/2020", 1),
                   "This content was downloaded from IP 1.2.3.4")
    applied, _ = _apply_actions([marked], None, {1}, aside)
    assert applied == [] and len(aside) == 1


def test_a_cover_whose_line_does_not_stand_in_it_stays():
    # the failure by construction: the line is the model's own words, or
    # stands in it only in other letters or spaces
    for line in ("To cite this article: Holz et al 2018",
                 "to cite this article: Holz et al",
                 "To cite this  article: Holz et al", "", "   ", None):
        aside = []
        applied, _ = _apply_actions([cover(IOP[1], line)], None,
                                    _front_pages(IOP, 2), aside)
        assert aside == [], line
        assert [s["content"] for s in applied] == [
            "To cite this article: Holz et al"], line
        assert "cover_line" not in applied[0]


def test_a_cover_without_a_line_of_its_own_stays():
    # the run of 2026-11-28: the publication's own title page marked as one
    own = {**section("Ratcheting ambition to limit warming", "Abstract text",
                     2), "_action": "cover"}
    aside = []
    applied, _ = _apply_actions([own], None, _front_pages(IOP, 2), aside)
    assert aside == []
    assert [s["content"] for s in applied] == ["Abstract text"]


def test_a_remove_of_the_same_cover_is_still_refused():
    # the failure by construction: the old action keeps the front page
    applied, _ = _apply_actions([remove(IOP[0]), remove(IOP[1])], None,
                                _front_pages(IOP, 2))
    assert [s["content"] for s in applied] == [IOP[0]["content"],
                                               IOP[1]["content"]]


def test_run_refine_keeps_a_cover_apart_from_the_sections(monkeypatch,
                                                          tmp_path):
    monkeypatch.setattr(refine.providers, "client", lambda *a, **k: object())
    monkeypatch.setattr(refine, "_ask_window", lambda window, client, prev: [
        cover(s, s["content"][:20])
        if (s.get("segments") or [{}])[0].get("page") == 1
        else {**s, "_action": "keep"} for s in window])
    data = {"sections": [dict(s) for s in IOP], "title_page": 2}
    out = refine.run_refine(tmp_path, data=data, force=True)
    assert [s["content"] for s in out["sections"]] == ["Abstract text"]
    assert [s["content"] for s in out["cover"]] == [
        "LETTER - OPEN ACCESS You may also like",
        "To cite this article: Holz et al"]
    assert all(s.get("page_number") == 1 for s in out["cover"])


def test_run_refine_without_a_cover_writes_none(monkeypatch, tmp_path):
    monkeypatch.setattr(refine.providers, "client", lambda *a, **k: object())
    monkeypatch.setattr(refine, "_ask_window", lambda window, client, prev: [
        {**s, "_action": "keep"} for s in window])
    data = {"sections": [dict(s) for s in IOP], "title_page": 2}
    out = refine.run_refine(tmp_path, data=data, force=True)
    assert "cover" not in out and len(out["sections"]) == 3


# Promise: a reply of corrections that marks a section as a cover carries the
# line it names to the section AND the section's text stays the original; the
# grammar of both replies has room for the line.
def test_a_corrections_reply_carries_the_cover_line():
    window = [dict(IOP[1]), dict(IOP[2])]
    built = refine._materialise_corrections(
        [{"index": 0, "_action": "cover",
          "cover_line": "To cite this article: Holz et al"},
         {"index": 1, "_action": "keep", "corrections": []}], window)
    assert built[0]["_action"] == "cover"
    assert built[0]["cover_line"] == "To cite this article: Holz et al"
    assert built[0]["content"] == IOP[1]["content"]
    # the failure by construction: a kept section carries no line
    assert "cover_line" not in built[1]


def test_both_reply_forms_have_room_for_the_cover_line():
    from docpipe.refinement import replies
    item = replies.CORRECTIONS["properties"]["sections"]["items"]
    assert "cover_line" in item["properties"]
    whole = replies.window([dict(IOP[0])])
    assert "cover_line" in \
        whole["properties"]["sections"]["items"]["properties"]
