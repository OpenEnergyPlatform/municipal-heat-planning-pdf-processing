"""
test_chat_templates.py: the chat's library holds the templates of the
package AND of the profile, and the page keeps chosen steps as a template of
the profile (owner approval 2026-11-27, review of the editor, CFG-2).

The promise, in one sentence: the library shows the package's templates and
the profile's own, a profile's template replacing the package's of the same
name; a save puts a valid template into the profile's own file of templates
(`chat_templates.json`) AND keeps what the file held (its other keys, its
other templates in their order, its line ends) AND refuses a file that
changed on disk since the page loaded it AND refuses a template that is
none. Each part has a case that breaks it by construction.

The page's part (which chosen steps can be kept, the name from a label) is
run by node on the page's own module, as tests/test_editor_spec_terms.py
does; those tests are skipped where node cannot do that.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from docpipe.editor import chatpage, server
from docpipe.inference import chatflow
from docpipe.profile import load_profile

ROOT = Path(__file__).resolve().parent.parent
DRIVER = ROOT / "tests" / "editor_chat_templates_driver.mjs"
NODE = shutil.which("node")


@pytest.fixture
def profile(tmp_path):
    """scenarios with a folder of its own, still extending default."""
    home = tmp_path / "scenarios"
    home.mkdir()
    return dataclasses.replace(load_profile("scenarios"), home=home)


def make_app(tmp_path, profile) -> server.App:
    root = tmp_path / "repo"
    root.mkdir(exist_ok=True)
    return server.App(profile, None, root)


def template(name="ours", steps=None) -> dict:
    return {"name": name, "label": "Unser Vergleich",
            "says": "Fragt zwei Dokumente und vergleicht sie.",
            "steps": steps if steps is not None else [
                {"id": "mine", "box": "rerank"}]}


def post(app, body):
    status, shown = app.call("POST", "/api/chat/template", {}, body)
    return status, shown


def library(app) -> dict:
    return app.call("GET", "/api/chat", {}, None)[1]["library"]


def test_the_library_holds_the_package_s_templates_and_the_profile_s(
        tmp_path, profile):
    app = make_app(tmp_path, profile)
    first = library(app)
    names = [one["name"] for one in first["templates"]]
    assert {"statements", "answer", "graph"} <= set(names)
    assert {one["owner"] for one in first["templates"]} == {"default"}
    assert first["templates_base"] is None
    _status, told = post(app, {"base": None, "template": template()})
    assert told["saved"] is True
    after = library(app)
    mine = next(one for one in after["templates"] if one["name"] == "ours")
    assert mine["owner"] == "scenarios" and mine["steps"][0]["id"] == "mine"
    assert [one["name"] for one in after["templates"]][:len(names)] == names
    assert after["templates_base"] == told["base"]
    # broken by construction: without the save the profile has none
    assert "ours" not in names


def test_a_template_of_the_profile_replaces_the_package_s_of_its_name(
        tmp_path, profile):
    app = make_app(tmp_path, profile)
    post(app, {"base": None, "template": template("statements")})
    found = [one for one in library(app)["templates"]
             if one["name"] == "statements"]
    assert len(found) == 1 and found[0]["owner"] == "scenarios"
    assert found[0]["label"] == "Unser Vergleich"


def test_a_save_keeps_what_the_file_held(tmp_path, profile):
    app = make_app(tmp_path, profile)
    path = chatflow.templates_path(profile)
    old = {"note": "kept", "templates": [
        dict(template("first"), group="own"),
        dict(template("second"), group="own")]}
    raw = (json.dumps(old, indent=2, ensure_ascii=False) + "\n").replace(
        "\n", "\r\n").encode("utf-8")
    path.write_bytes(raw)
    base = library(app)["templates_base"]
    _status, told = post(app, {"base": base, "template": template("third")})
    assert told["saved"] and told["writes"] == "changed"
    written = path.read_bytes()
    assert b"\r\n" in written and b"\n" not in written.replace(b"\r\n", b"")
    data = json.loads(written)
    assert data["note"] == "kept"
    assert [one["name"] for one in data["templates"]] == [
        "first", "second", "third"]
    assert data["templates"][:2] == old["templates"]
    # the same name again replaces in place
    _status, again = post(app, {"base": told["base"],
                                "template": template("first")})
    data = json.loads(path.read_bytes())
    assert [one["name"] for one in data["templates"]] == [
        "first", "second", "third"]
    assert data["templates"][0]["steps"] == template()["steps"]
    # broken by construction: a rewrite that dropped the other key is caught
    assert "note" in data


def test_a_file_changed_on_disk_is_refused(tmp_path, profile):
    app = make_app(tmp_path, profile)
    _status, told = post(app, {"base": None, "template": template()})
    path = chatflow.templates_path(profile)
    path.write_bytes(path.read_bytes() + b" ")          # someone else wrote
    before = path.read_bytes()
    _status, refused = post(app, {"base": told["base"],
                                  "template": template("other")})
    assert refused["saved"] is False and refused["reason"] == "moved"
    assert path.read_bytes() == before
    # the file as it is now is saved on top of
    _status, now = post(app, {"base": library(app)["templates_base"],
                              "template": template("other")})
    assert now["saved"] is True


@pytest.mark.parametrize("bad", [
    {"name": "no good", "label": "x", "says": "y", "steps": [
        {"id": "a", "box": "rerank"}]},
    {"name": "ok", "label": " ", "says": "y", "steps": [
        {"id": "a", "box": "rerank"}]},
    {"name": "ok", "label": "x", "says": "", "steps": [
        {"id": "a", "box": "rerank"}]},
    {"name": "ok", "label": "x", "says": "y", "steps": []},
    {"name": "ok", "label": "x", "says": "y", "steps": [
        {"id": "a", "box": "rerank"}, {"id": "a", "box": "rerank"}]},
    {"name": "ok", "label": "x", "says": "y", "steps": [
        {"id": "a", "box": "no_such_box"}]},
    {"name": "ok", "label": "x", "says": "y", "steps": [{"box": "rerank"}]},
    {"name": "ok", "label": "x", "says": "y", "steps": [
        {"id": "q", "box": "question"}]},
    "not an object",
])
def test_a_template_that_is_none_is_refused_and_nothing_is_written(
        tmp_path, profile, bad):
    app = make_app(tmp_path, profile)
    _status, told = post(app, {"base": None, "template": bad})
    assert told["saved"] is False and told["reason"] == "invalid"
    assert not chatflow.templates_path(profile).exists()
    # broken by construction: the same save with a good template writes
    assert post(app, {"base": None, "template": template()})[1]["saved"]


def test_a_template_file_that_is_no_templates_is_named(tmp_path):
    with pytest.raises(chatflow.ChatFlowError):
        chatflow.read_templates(b'{"templates": [1]}', "x.json")
    with pytest.raises(chatflow.ChatFlowError):
        chatflow.read_templates(b"not json", "x.json")
    assert chatflow.read_templates(b'{"templates": []}') == []


def test_the_page_gets_the_templates_of_the_profile_in_its_catalogue(
        tmp_path, profile):
    path = chatflow.templates_path(profile)
    path.write_text(json.dumps({"templates": [template()]}), encoding="utf-8")
    shown = chatpage.library(profile, path.read_bytes())
    assert "ours" in [one["name"] for one in shown["templates"]]
    plain = chatpage.library()
    assert "templates_base" not in plain
    assert "ours" not in [one["name"] for one in plain["templates"]]


# -- the page's part -----------------------------------------------------------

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


TREE = [
    {"id": "question", "box": "question"},
    {"id": "loop", "each": "list", "list": "batches", "as": "batch",
     "steps": [{"id": "ask", "box": "ask_batch"},
               {"id": "crop", "box": "crop"},
               {"id": "sandbox", "box": "compute"}]},
    {"id": "branch", "if": [{"when": {"all": []}, "steps": [
        {"id": "a", "box": "rerank"}, {"id": "b", "box": "rerank"}]}],
     "else": [{"id": "c", "box": "rerank"}]},
]


def chosen(ids, broken=None):
    return run_node([{"what": "run", "tree": TREE, "ids": ids,
                      "broken": broken}])[0]


@needs_node
def test_chosen_steps_are_kept_only_as_a_run_of_one_column():
    assert [s["id"] for s in chosen(["ask", "crop"])] == ["ask", "crop"]
    # in the order of the drawing, whatever the order of the choice
    assert [s["id"] for s in chosen(["sandbox", "crop", "ask"])] == [
        "ask", "crop", "sandbox"]
    assert [s["id"] for s in chosen(["loop"])] == ["loop"]
    assert [s["id"] for s in chosen(["a", "b"])] == ["a", "b"]
    assert chosen(["ask", "sandbox"]) is None            # a step between
    assert chosen(["a", "c"]) is None                    # two columns
    assert chosen(["question", "ask"]) is None           # two levels
    assert chosen([]) is None and chosen(["nothing"]) is None
    # broken by construction: a version that took the holes as well, and
    # one that kept the order of the choice, give other answers
    assert chosen(["ask", "sandbox"], "holes") is not None
    assert [s["id"] for s in chosen(["crop", "ask"], "chosen_order")] == [
        "crop", "ask"]


@needs_node
def test_the_steps_kept_are_a_copy():
    (got,) = run_node([{"what": "copy", "tree": TREE, "ids": ["crop"]}])
    assert got == {"same": False, "equal": True}


@needs_node
@pytest.mark.parametrize("label, name", [
    ("Unser Vergleich", "unser_vergleich"),
    ("Größe & Maß", "grosse_mass"),
    ("Café 2", "cafe_2"),
    ("2 Quellen", "template_2_quellen"),
    ("???", "template"),
])
def test_the_name_of_a_template_comes_from_its_label(label, name):
    (got,) = run_node([{"what": "name", "label": label}])
    assert got == name
    # and it is a name the server takes
    assert chatflow.NAME.match(got)


@needs_node
def test_a_form_says_what_is_missing():
    def problem(**form):
        return run_node([{"what": "form", "form": {
            "name": "n", "label": "l", "says": "s", **form}}])[0]
    assert problem() is None
    assert problem(label=" ") == "label"
    assert problem(says="") == "says"
    assert problem(name="1x") == "name"
    assert problem(name="a b") == "name"
    # broken by construction: a form with all three wrong names the first
    assert problem(label="", says="", name="") == "label"


def test_a_corrupt_templates_file_is_refused_not_overwritten(tmp_path, profile):
    app = make_app(tmp_path, profile)
    path = chatflow.templates_path(profile)
    path.write_bytes(b"not json")
    from docpipe.editor.chatpage import sha256
    _status, told = post(app, {"base": sha256(b"not json"),
                               "template": template()})
    assert told["saved"] is False and told["reason"] == "invalid"
    assert path.read_bytes() == b"not json"
