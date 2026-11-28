"""The Sources tab of `docpipe edit` and the data files of the profiles
(owner request 2026-11-27, points 5, 8, 9, 10 and 15 of the review of that
day: "Bau alles wie vorgeschlagen").

Each promise is held against a case that breaks it by construction:

1. (point 5) The Konvoi file-name prefixes and the English captions of the
   kwp graph are data files of the profile, kept by a person, with today's
   content, AND the code reads them: a file with another content changes what
   the code reads, AND a prefix or caption the file does not allow is refused.
2. (point 8) What a Save will write is said before the click: the check
   names the file and which entries are added, changed and removed, or that
   nothing is written, AND a check that refuses says so instead.
3. (point 9) Every message of a data file's check is a sentence of the
   page's catalogue in German that says what is allowed, AND a key states
   what it is in plain words, AND a JSON mistake names its line and column,
   AND the dimensions the spec asks reach the page.
4. (point 10) A Save of the tab writes every edited file, the sources file and
   each data file, AND removing a list names the dimensions that go with it
   and takes them, AND a refused click says why, AND a new dimension is chosen
   among the spec's dimensions that have no list yet.
5. (point 15) The MHPKG schema is shown as the classes and properties it
   holds with the date of the last fetch, AND the spellings of a region that
   stand in region_aliases.json are marked and no other.

The TypeScript modules are the page's own, run by node with their types
stripped; those tests are skipped where node cannot do that.

Author: Felix Vossel
"""
from __future__ import annotations

import json
import runpy
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from docpipe import sources as source_files
from docpipe.editor import datafiles, server, sourcespage
from docpipe.profile import load_profile
from test_editor_i18n import catalogue, german_check

ROOT = Path(__file__).resolve().parent.parent
DRIVER = ROOT / "tests" / "editor_sources_driver.mjs"
NODE = shutil.which("node")
KWP = load_profile("kwp")
SCENARIOS = load_profile("scenarios")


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


def read(path) -> bytes:
    return Path(path).read_bytes()


def named(profile, name) -> dict:
    return datafiles.find(profile, name)


# -- 1. the word lists are data files (point 5) -------------------------------------------

# the lists as they stood in the profile's code before they became files
TODAY_PREFIXES = {"waermeplan", "waermepaln", "wärmeplan", "energiekonzept",
                  "kwp"}
TODAY_SCENARIO = {"status_quo": "baseline inventory",
                  "trend": "trend scenario", "target": "target scenario"}
TODAY_OUT = {
    "out:generation": "generation/supply",
    "out:useful_energy": "useful energy", "out:saving": "saving",
    "out:share": "share",
    "out:specific": "specific value (per area, head or building)",
    "out:other": "other", "out:cumulative": "cumulative amount",
    "out:avoided": "avoided amount", "out:captured": "captured amount",
    "out:factor": "emission factor", "out:electric": "electrical power",
    "out:seasonal": "seasonal power", "out:total": "sum",
    "out:variant": "variant",
}


def test_the_kwp_word_lists_are_kept_files_with_todays_content():
    from profiles.kwp import kg, wordlists
    for name in ("konvoi_prefixes.json", "graph_labels_en.json"):
        one = named(KWP, name)
        assert one["kept"] and one["path"].is_file()
        assert one["about"] and one["key"] and one["value"] is not None
        assert one["key_about"], name
        entries = json.loads(read(one["path"]))
        assert datafiles.problems(one, entries) == [], name
    assert set(wordlists.KONVOI_DROP_PREFIX) == TODAY_PREFIXES
    assert wordlists.SCENARIO_LABEL_EN == TODAY_SCENARIO
    assert wordlists.OUT_LABEL_EN == TODAY_OUT
    # the graph takes its captions from there
    assert kg.SCENARIO_LABEL_EN is wordlists.SCENARIO_LABEL_EN
    assert kg._english_label("out:share") == "share"


def test_the_code_reads_the_files(tmp_path):
    from profiles.kwp import catalog, kg, wordlists
    source = Path(wordlists.__file__)
    shutil.copy(source, tmp_path / "wordlists.py")
    (tmp_path / "konvoi_prefixes.json").write_text('{"klimaplan": {}}')
    (tmp_path / "graph_labels_en.json").write_text(
        '{"out:share": "part of the whole", "trend": "trend"}')
    made = runpy.run_path(str(tmp_path / "wordlists.py"))
    # a file with another content is another list ...
    assert set(made["KONVOI_DROP_PREFIX"]) == {"klimaplan"}
    assert made["OUT_LABEL_EN"] == {"out:share": "part of the whole"}
    assert made["SCENARIO_LABEL_EN"] == {"trend": "trend"}
    # ... and the code that reads the list takes its words from it
    name = "klimaplan_konvoi_hessigheim_20260401.pdf"
    assert catalog._konvoi_lead(name) == "Klimaplan Hessigheim"
    assert catalog._konvoi_lead("waermeplan_konvoi_hessigheim_20260401.pdf") \
        == "Hessigheim"
    try:
        saved = catalog._KONVOI_DROP_PREFIX
        catalog._KONVOI_DROP_PREFIX = made["KONVOI_DROP_PREFIX"]
        assert catalog._konvoi_lead(name) == "Hessigheim"
        # the failure by construction: the old list does not drop it
        assert catalog._konvoi_lead(
            "waermeplan_konvoi_hessigheim_20260401.pdf") == "Waermeplan Hessigheim"
    finally:
        catalog._KONVOI_DROP_PREFIX = saved
    try:
        saved = kg.OUT_LABEL_EN
        kg.OUT_LABEL_EN = made["OUT_LABEL_EN"]
        assert kg._english_label("out:share") == "part of the whole"
        assert kg._english_label("out:saving") == "saving"      # bare id
    finally:
        kg.OUT_LABEL_EN = saved


def test_a_prefix_or_caption_the_file_does_not_allow_is_refused():
    prefixes, labels = (named(KWP, "konvoi_prefixes.json"),
                        named(KWP, "graph_labels_en.json"))
    assert datafiles.problems(prefixes, {"klimaplan": {}}) == []
    for key in ("Klimaplan", "klima plan", "klima_plan"):
        assert datafiles.problems(prefixes, {key: {}}), key
    assert datafiles.problems(labels, {"out:share": "a part"}) == []
    for broken in ({"OUT:Share": "x"}, {"out:share": ""}, {"out:share": 3},
                   {"out share": "x"}):
        assert datafiles.problems(labels, broken), broken


# -- 2. what a Save will write is said before the click (point 8) -------------------------

FIXTURE = (
    {"file": "kept.json", "kept": True, "about": "kept", "key": r"^\d{7,8}$",
     "key_about": "seven or eight digits",
     "value": {"type": "object", "required": ["file"],
               "properties": {"file": {"type": "string", "minLength": 1},
                              "n": {"type": "integer", "maximum": 3}},
               "additionalProperties": False}},
    {"file": "fetched.json", "kept": False, "about": "fetched",
     "marks": "kept.json"},
)


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "kept.json").write_text(json.dumps(
        {"1051011": {"file": "b.pdf"}, "1001000": {"file": "a.pdf"}},
        indent=1) + "\n")
    (tmp_path / "fetched.json").write_text(json.dumps(
        {"1051011": ["b.pdf", "other.pdf"], "9": 1}, indent=1) + "\n")
    return SimpleNamespace(package_dir=tmp_path,
                           own=lambda module, attr: FIXTURE
                           if (module, attr) == ("profile", "DATA_FILES")
                           else None)


def test_the_check_names_the_file_and_what_a_save_adds_changes_and_removes(
        folder):
    entries = datafiles.detail(folder, "kept.json", read)["entries"]
    same = datafiles.judge(folder, "kept.json", entries, read)
    assert same["ok"] and same["file"] == "kept.json"
    assert not same["changed"]                      # "writes nothing"
    entries["1051011"] = {"file": "c.pdf"}
    del entries["1001000"]
    entries["2002000"] = {"file": "d.pdf"}
    report = datafiles.judge(folder, "kept.json", entries, read)
    assert report["changed"] is True
    assert (len(report["added"]), len(report["edited"]),
            len(report["removed"])) == (1, 1, 1)
    # the failure by construction: a refused edit has no counts to say
    report = datafiles.judge(folder, "kept.json",
                             {**entries, "x": {"file": "q"}}, read)
    assert report["ok"] is False and report["problems"]
    assert report["added"] == [] and report["text"] is None


@needs_node
def test_the_line_under_the_button_says_what_the_check_found():
    written = {"ok": True, "changed": True, "problems": [],
               "added": ["a", "b"], "edited": ["c"], "removed": []}
    nothing = {"ok": True, "changed": False, "problems": [], "added": [],
               "edited": [], "removed": []}
    refused = {"ok": False, "changed": False, "problems": ["x", "y"]}
    jobs = [{"op": "lines", "of": "data",
             "reports": [written, nothing, refused]}]
    got = run_node(jobs)[0]
    assert got == [{"kind": "writes", "added": 2, "edited": 1, "removed": 0},
                   {"kind": "nothing"},
                   {"kind": "blocked", "problems": 2}]
    for broken in ("always_writes", "ignore_problems"):
        assert run_node([{**jobs[0], "broken": broken}])[0] != got, broken
    # the sources file: its counts are against the saved entries
    before = {"sources": {"a": {"kind": "url"}, "b": {"kind": "url"}},
              "lists": {}, "axis_lists": {"sector": "s"}}
    after = {"sources": {"a": {"kind": "sparql"}, "c": {"kind": "url"}},
             "lists": {"s": {"kind": "class"}}, "axis_lists": {}}
    counts = run_node([{"op": "counts", "before": before,
                        "after": after}])[0]
    assert counts == {"added": 2, "edited": 1, "removed": 2}
    sources = {"op": "lines", "of": "sources", "before": before,
               "after": after,
               "reports": [{"ok": True, "errors": [], "writes": "changed"},
                           {"ok": True, "errors": [], "writes": "unchanged"},
                           {"ok": False, "errors": ["no root"],
                            "writes": "changed"}]}
    assert run_node([sources])[0] == [
        {"kind": "writes", "added": 2, "edited": 1, "removed": 2},
        {"kind": "nothing"}, {"kind": "blocked", "problems": 1}]


# -- 3. plain German messages, and where a JSON mistake is (point 9) ----------------------

def german_of(text: str) -> str:
    return german_check(text, catalogue())


def test_every_message_of_a_data_file_check_is_german_and_says_what_is_allowed():
    overrides = named(KWP, "pdf_overrides.json")
    aliases = named(SCENARIOS, "region_aliases.json")
    owners = named(KWP, "shared_file_owners.json")
    cases = [
        (overrides, {"abc": {"file": "x.pdf"}}, "bad_key",
         "abc: the key is not allowed. A key is "
         + overrides["key_about"] + "."),
        (overrides, {"1234567": {}}, "lacks",
         "1234567: the entry lacks the field file."),
        (overrides, {"1234567": {"file": "x", "more": 1}}, "extra",
         "1234567: the entry has a field that is not allowed: more. "
         "Allowed are file, place, why."),
        (overrides, {"1234567": {"file": 3}}, "type_at",
         "1234567: the field file must be a text."),
        (overrides, {"1234567": {"file": ""}}, "empty_at",
         "1234567: the field file must not be empty."),
        (overrides, {"1234567": 5}, "type_of",
         "1234567: the entry must be an object."),
        (aliases, {"http://x": []}, "empty_of",
         "http://x: the entry must not be empty."),
        (owners, {"a.pdf": {"owner": "x"}}, "type_at",
         "a.pdf: the field owner must be a whole number."),
        (named(KWP, "konvoi_prefixes.json"), {"ok": {"why": 1}}, "type_at",
         "ok: the field why must be a text."),
    ]
    seen = set()
    for one, entries, kind, expected in cases:
        said = datafiles.problems(one, entries)
        assert said == [expected], (kind, said)
        seen.add(kind)
        german = german_of(said[0])
        assert "{" not in german and german != said[0], (kind, german)
        assert not any(word in german for word in (
            " the ", " must ", " is not ", " lacks ")), german
    # the key says in German what it is, from what the file declares
    said = datafiles.problems(overrides, {"abc": {"file": "x.pdf"}})[0]
    assert overrides["key_about"] in said
    assert german_of(overrides["key_about"]) != overrides["key_about"]
    assert "Gemeindeschlüssel" in german_of(said)
    # what is allowed is named for a field that is not
    extra = datafiles.problems(overrides,
                               {"1234567": {"file": "x", "q": 1}})[0]
    assert "q. Allowed are file, place, why" in extra
    assert seen >= {"bad_key", "lacks", "extra", "type_at", "type_of",
                    "empty_at", "empty_of"}
    # the failure by construction: the raw message of the schema library, as
    # the check gave it before, has no German
    assert german_of("'file' is a required property") \
        == "'file' is a required property"


def test_a_message_of_the_check_other_than_a_key_or_a_type_is_german_too():
    custom = {"file": "c.json", "kept": True, "about": "", "key": None,
              "key_about": "", "value": {"type": "integer", "maximum": 3}}
    said = datafiles.problems(custom, {"a": 9})
    assert said == [datafiles.SAID["other_of"].format(key="a")]
    assert german_of(said[0]) == "a: Der Eintrag passt nicht zu dem, was die " \
        "Datei erlaubt."
    # a file without a description of its key falls back to its pattern
    plain = {**custom, "key": r"^\d+$", "value": None}
    assert datafiles.problems(plain, {"x": 1}) == [
        datafiles.SAID["bad_key_pattern"].format(key="x", pattern=r"^\d+$")]
    assert german_of(datafiles.problems(plain, {"x": 1})[0]).startswith(
        "x: Der Schlüssel passt nicht")
    assert datafiles.problems(custom, [1]) == [datafiles.SAID["not_object"]]
    assert german_of(datafiles.SAID["not_object"]).startswith("Die Einträge")


def test_every_kept_file_of_a_profile_says_what_its_key_is():
    for profile in (KWP, SCENARIOS):
        for one in datafiles.declared(profile):
            if one["kept"]:
                assert one["key_about"], one["name"]
                assert german_of(one["key_about"]) != one["key_about"], \
                    one["name"]
            assert german_of(one["about"]) != one["about"], one["name"]
    # the failure by construction: a file with a key and no word for it
    assert not datafiles.declared(SimpleNamespace(
        package_dir=Path("."),
        own=lambda m, a: ({"file": "x.json", "kept": True, "about": "x",
                           "key": "^a$"},)))[0]["key_about"]


@needs_node
def test_a_json_mistake_names_its_line_and_column():
    good = ['{"a": 1}', '[1, 2.5e3, "x\\n", true, false, null]', '  {}  ',
            '"text"', '{"a": {"b": [ ]}}']
    bad = [('{"a": 1,}', 1, 9), ('{"a": 1\n "b" 2}', 2, 2),
           ('[1, 2', 1, 6), ('', 1, 1), ('{"a": tru}', 1, 7),
           ('{"a": 1} x', 1, 10), ('"abc', 1, 5), ("{'a': 1}", 1, 2),
           ('[1,\n2,\n  ]', 3, 3), ('{"a": 01}', 1, 8)]
    job = {"op": "syntax", "texts": good + [text for text, _, _ in bad]}
    got = run_node([job])[0]
    assert got[:len(good)] == [None] * len(good)
    assert got[len(good):] == [{"line": line, "column": column}
                               for _, line, column in bad]
    for broken in ("zero_based", "accept"):
        assert run_node([{**job, "broken": broken}])[0] != got, broken
    # every text node's own parser accepts is accepted here, and every one
    # it refuses is refused here
    texts = good + [text for text, _, _ in bad] + ['{"a":1 "b":2}', '[,]']
    judged = subprocess.run(
        [NODE, "-e", "const t=JSON.parse(require('fs').readFileSync(0,'utf8'));"
         "console.log(JSON.stringify(t.map(x=>{try{JSON.parse(x);return true}"
         "catch{return false}})))"],
        input=json.dumps(texts), capture_output=True, text=True,
        encoding="utf-8", timeout=60)
    mine = run_node([{"op": "syntax", "texts": texts}])[0]
    assert json.loads(judged.stdout) == [one is None for one in mine]


def test_the_page_gets_the_dimensions_the_spec_asks():
    spec = json.loads(read(KWP.package_dir / "extraction_spec.json"))
    got = sourcespage.dimensions(spec)
    assert len(got) == len(set(got)) and {"carrier", "sector", "year"} <= \
        set(got)
    # a dimension a field asks is there once, whichever fields ask it
    assert got.count("sector") == 1
    # the failure by construction: no spec, no dimensions
    assert sourcespage.dimensions(None) == []
    status, shown = server.App(KWP, None, ROOT).call("GET", "/api/sources",
                                                     {}, None)
    assert status == 200 and "dimensions" in shown


def test_every_kind_of_source_of_list_and_of_difference_has_a_name_in_words():
    page = (ROOT / "docpipe" / "editor" / "ui" / "src" / "tabs"
            / "SourcesTab.tsx").read_text(encoding="utf-8")
    block = page[page.index("const KIND_NAMES"):page.index("const diffName")]
    for kind in (*source_files.KEYS, *sourcespage.ACTIONS,
                 *source_files.LIST_KINDS):
        if kind != "not_asked":
            assert f"{kind}:" in block, kind
    assert "made_up_kind:" not in block


# -- 4. a Save of the tab, a removal, a refused click (point 10) ---------------------------

CUR = {"sources": {"oeo": {"kind": "url"}},
       "lists": {"sector": {"kind": "class", "root": "r"},
                 "carrier": {"kind": "class", "root": "c"}},
       "axis_lists": {"sector": "sector", "branch": "sector",
                      "carrier": "carrier"}}


@needs_node
def test_a_save_of_the_tab_writes_every_edited_file():
    cases = [[True, []], [False, ["a.json"]], [True, ["a.json", "b.json"]],
             [False, []]]
    job = {"op": "plans", "cases": cases}
    got = run_node([job])[0]
    assert got == [{"sources": True, "files": []},
                   {"sources": False, "files": ["a.json"]},
                   {"sources": True, "files": ["a.json", "b.json"]}, None]
    assert run_node([{**job, "broken": "sources_only"}])[0] != got


@needs_node
def test_removing_a_list_names_and_takes_its_dimensions():
    job = {"op": "edits", "cur": CUR, "spec": ["sector", "year", "carrier"],
           "steps": [{"op": "dimensionsOfList", "name": "sector"},
                     {"op": "removeList", "name": "sector"},
                     {"op": "removeList", "name": "carrier"}]}
    got = run_node([job])[0]
    assert got["said"][0] == ["sector", "branch"]
    assert got["said"][1] == ["sector", "branch"]
    assert got["said"][2] == ["carrier"]
    assert got["cur"]["lists"] == {} and got["cur"]["axis_lists"] == {}
    # a list nothing answers from takes nothing
    only = run_node([{**job, "cur": {**CUR, "axis_lists": {}},
                      "steps": [{"op": "removeList", "name": "sector"}]}])[0]
    assert only["said"] == [[]] and list(only["cur"]["lists"]) == ["carrier"]
    assert run_node([{**job, "broken": "keep_dimensions"}])[0] != got


@needs_node
def test_a_refused_click_says_why_and_a_dimension_is_chosen_from_the_spec():
    steps = [{"op": "addSource", "name": "oeo"},
             {"op": "addSource", "name": "mhpo"},
             {"op": "addList", "name": "sector"},
             {"op": "addList", "name": "unit"},
             {"op": "addDimension", "name": "sector"},
             {"op": "addDimension", "name": "year"}]
    got = run_node([{"op": "edits", "cur": CUR,
                     "spec": ["sector", "year", "carrier", "scenario"],
                     "steps": steps}])[0]
    assert got["said"] == ["exists", None, "exists", None, "taken", None]
    assert got["cur"]["axis_lists"]["year"] == "sector"      # the first list
    assert "mhpo" in got["cur"]["sources"] and "unit" in got["cur"]["lists"]
    # the dimensions of the spec with no list yet, in the spec's order
    assert got["choices"] == ["scenario"]
    # no list at all: a dimension is refused, with the reason
    empty = run_node([{"op": "edits", "spec": ["year"],
                       "cur": {"sources": {}, "lists": {}, "axis_lists": {}},
                       "steps": [{"op": "addDimension", "name": "year"}]}])[0]
    assert empty["said"] == ["no_list"] and empty["cur"]["axis_lists"] == {}
    assert empty["choices"] == ["year"]
    broken = run_node([{"op": "edits", "cur": CUR, "steps": [],
                        "spec": ["sector", "year"], "broken": "all_choices"}])
    assert broken[0]["choices"] == ["sector", "year"] != \
        run_node([{"op": "edits", "cur": CUR, "steps": [],
                   "spec": ["sector", "year"]}])[0]["choices"]


# -- 5. the MHPKG schema and the marked spellings (point 15) -------------------------------

def test_the_schema_is_shown_as_its_classes_and_properties():
    import yaml
    one = named(KWP, "mhpkg_schema.yaml")
    assert one["kept"] is False and one["view"] == "schema"
    raw = yaml.safe_load(read(one["path"]))
    tree = datafiles.schema_tree(read(one["path"]).decode("utf-8"))
    assert [c["name"] for c in tree["classes"]] == list(raw["classes"])
    assert [s["name"] for s in tree["slots"]] == list(raw["slots"])
    cls = tree["classes"][0]
    assert cls["uri"] == raw["classes"][cls["name"]]["class_uri"]
    assert [s["name"] for s in cls["slots"]] \
        == raw["classes"][cls["name"]]["slots"]
    assert any(s["uri"] == raw["slots"]["has_part"]["slot_uri"]
               for s in cls["slots"])
    # the listing counts classes and properties, not the file's lines
    listed = {row["name"]: row for row in datafiles.listing(KWP, read)}
    assert listed["mhpkg_schema.yaml"]["entries"] \
        == len(raw["classes"]) + len(raw["slots"])
    assert listed["mhpkg_schema.yaml"]["view"] == "schema"
    # a schema with no class has none shown
    assert datafiles.schema_tree("id: x\n")["classes"] == []


def test_the_schema_comes_with_the_date_of_the_last_fetch(tmp_path):
    from docpipe import upstream
    app = server.App(KWP, None, ROOT, cache=tmp_path)
    status, shown = app.call("GET", "/api/data/file",
                             {"name": "mhpkg_schema.yaml"}, None)
    assert status == 200 and shown["schema"]["classes"]
    assert shown["entries"] == {} and shown["fetched_at"] is None
    upstream.lock_path(sourcespage.lock_name(KWP), tmp_path).write_text(
        json.dumps({"fetched_at": "2026-11-20T10:00:00"}))
    status, shown = app.call("GET", "/api/data/file",
                             {"name": "mhpkg_schema.yaml"}, None)
    assert shown["fetched_at"] == "2026-11-20T10:00:00"
    # a file that is no schema carries no date
    status, other = app.call("GET", "/api/data/file",
                             {"name": "pdf_overrides.json"}, None)
    assert "fetched_at" not in other and "schema" not in other


def test_the_spellings_that_stand_in_the_aliases_are_marked_and_no_other(
        folder):
    shown = datafiles.detail(folder, "fetched.json", read)
    marks = shown["marks"]
    assert marks["file"] == "kept.json"
    # "b.pdf" is in the entry of the same key of kept.json: kept.json's
    # entries are objects, so nothing of theirs is a spelling; a list is
    assert marks["spellings"] == {}
    (folder.package_dir / "kept.json").write_text(json.dumps(
        {"1051011": ["b.pdf"], "7": ["z"]}) + "\n")
    shown = datafiles.detail(folder, "fetched.json", read)
    assert shown["marks"]["spellings"] == {"1051011": ["b.pdf"]}
    # the failure by construction: a file that marks nothing has no marks
    assert datafiles.detail(folder, "kept.json", read)["marks"] is None
    # the real scenario file: the aliases come first and are marked
    got = datafiles.detail(SCENARIOS, "regions.json", read)
    aliases = json.loads(read(SCENARIOS.package_dir / "region_aliases.json"))
    iri = next(key for key, words in aliases.items()
               if len(words) > 1 and key in got["entries"])
    assert got["marks"]["file"] == "region_aliases.json"
    assert got["marks"]["spellings"][iri] == [
        word for word in got["entries"][iri] if word in aliases[iri]]
    assert got["marks"]["spellings"][iri]
