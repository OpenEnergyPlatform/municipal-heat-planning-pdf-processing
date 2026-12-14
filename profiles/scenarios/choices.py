"""
choices.py: What a scenario paper is asked once it is read (owner decisions
2026-11-25, on the OEKG's review of a bundle).

A reading asks each value at its own line. Four things only show once the
whole publication is read, and each is a question of its own to the model,
a step of the flow (`docpipe/extraction/choices.py`, presets in
`blocks.py`):

- `name_forms`: a scenario the publication prints under several forms
  ("SSP1", "SSP1 (Sustainability)") has a name and a short name; the model
  says which printed form is which.
- `description`: of the sentences read as the description of one scenario,
  the model chooses the one that says what the scenario assumes; the graph
  writes that one.
- `region_place`: words read as a region outside the list ("industrialized
  countries") are a study region of their own only where the model says
  they name a place.
- `same_names`: of the organisations, and of the funders, read under
  several names ("IIASA", "International Institute for Applied Systems
  Analysis"), the model says which name one of them; the graph writes one
  node for them, under the catalogue's name where the catalogue knows it.

Each answer marks rows and takes nothing away: `value_long` and
`value_short` on the rows of a scenario's name, `value_chosen` on the row
of a description (the scenarios it was chosen for), `value_place` on a
region row, `value_same` on the row of an organisation or a funder (the
name its group goes by). A question nobody answered marks nothing, and the
graph then writes what it wrote before these questions were asked.

Author: Felix Vossel
"""
from __future__ import annotations

from typing import Callable, Optional

from docpipe.extraction.choices import Question, not_shown, numbers

LABEL = "scenario_label"
ABSTRACT = "scenario_abstract"
REGION = "scenario_region"
ORGANISATION = "study_organisation"
FUNDER = "study_funder"
# The fields whose values name a thing that may be read under several
# names, each asked by itself.
NAMED = (ORGANISATION, FUNDER)

# What an answer writes on a row.
LONG = "value_long"
SHORT = "value_short"
CHOSEN = "value_chosen"
PLACE = "value_place"
SAME = "value_same"


def _rows(report, uri: str) -> list:
    """The rows of *uri* with a value in words, in the order they were
    read."""
    return [row for row in report.tuples
            if row.get("parameter") == uri
            and isinstance(row.get("value"), str) and row["value"].strip()]


def _rows_of(report, fields) -> list:
    """The rows of the *fields* with a value in words, field after field."""
    return [row for uri in fields for row in _rows(report, uri)]


def _line(row: dict) -> str:
    """The line a row was read in, on one line."""
    return " ".join(str(row.get("quote") or "").split())


def _distinct(rows: list, key: str = "value") -> list:
    """[(what *key* holds, the first row that holds it)] of *rows*, each
    once, in the order they were read."""
    seen: dict = {}
    for row in rows:
        text = str(row.get(key) or "").strip()
        if text:
            seen.setdefault(text, row)
    return list(seen.items())


def _by_scenario(rows: list, report=None, spec=None) -> dict:
    """{scenario: [rows]} of *rows*, each row under every scenario it
    belongs to as the graph names them (`kg.scenarios_of`); a row of no
    scenario under none. The scenarios of this publication are those of
    the rows of *report* (`kg.own_scenarios`), so that no question is asked
    about a scenario the graph writes none of."""
    from profiles.scenarios import kg
    own = kg.own_scenarios(
        report.tuples, spec,
        bool(kg.names_settings().get("name_in_quote", True))) \
        if report is not None else None
    out: dict = {}
    for row in rows:
        for name in kg.scenarios_of(row, own):
            out.setdefault(name, []).append(row)
    return out


def _again(under: str) -> Callable:
    """Why an answer is asked again: it names a number *under* does not
    show."""
    return lambda reply: not_shown(reply, under)


# -- the name and the short name of a scenario --------------------------------

def name_forms(report, spec, fields=None) -> list:
    """One question for each scenario the publication prints under more
    than one form: which form is its name and which its short name. The
    forms are the values of the scenario's name the rows read (the fields
    the step reads, `LABEL` where it names none), each with the line it was
    first read in."""
    out = []
    for scenario, rows in _by_scenario(
            _rows_of(report, fields or (LABEL,)), report, spec).items():
        forms = _distinct(rows)
        if len(forms) < 2:
            continue

        def read(reply, size=len(forms)) -> Optional[tuple]:
            name = numbers(reply.get("name"), size)
            short = numbers(reply.get("short"), size, least=0)
            if not name or short is None or len(name) != 1 \
                    or len(short) != 1:
                return None
            return name[0], short[0]

        def take(answer, forms=forms, rows=rows) -> None:
            name, short = answer
            for row in rows:
                if row["value"].strip() == forms[name - 1][0]:
                    row[LONG] = True
                if short and row["value"].strip() == forms[short - 1][0]:
                    row[SHORT] = True

        out.append(Question(
            shown={"forms": [
                {"number": number, "form": text, "line": _line(row)}
                for number, (text, row) in enumerate(forms, start=1)]},
            read=read, take=take, options={"size": len(forms)},
            why=_again("forms"),
            noted={"value": scenario}))
    return out


# -- the description of a scenario --------------------------------------------

def description(report, spec, fields=None) -> list:
    """One question for each scenario more than one sentence was read as
    the description of: which of them says what the scenario assumes. A
    sentence read for several scenarios is offered for each of them, and
    chosen for each by itself. The sentences are the values of the fields
    the step reads, `ABSTRACT` where it names none."""
    out = []
    for scenario, rows in _by_scenario(
            _rows_of(report, fields or (ABSTRACT,)), report, spec).items():
        sentences = _distinct(rows)
        if len(sentences) < 2:
            continue

        def read(reply, size=len(sentences)) -> Optional[int]:
            picked = numbers(reply.get("sentence"), size)
            return picked[0] if picked and len(picked) == 1 else None

        def take(answer, sentences=sentences, rows=rows,
                 scenario=scenario) -> None:
            for row in rows:
                if row["value"].strip() == sentences[answer - 1][0]:
                    marked = row.setdefault(CHOSEN, [])
                    if scenario not in marked:
                        marked.append(scenario)

        out.append(Question(
            shown={"scenario": scenario, "sentences": [
                {"number": number, "sentence": text}
                for number, (text, _row) in enumerate(sentences, start=1)]},
            read=read, take=take, options={"size": len(sentences)},
            why=_again("sentences"),
            noted={"value": scenario}))
    return out


# -- whether the words of a region outside the list name a place --------------

def region_place(report, spec, fields=None) -> list:
    """One question for each wording a region outside the list was read
    with (`kg.UNLISTED_REGION`): whether the words name a place. Asked once
    for a wording, whatever rows carry it. The regions are the values of
    the fields the step reads, `REGION` where it names none."""
    from profiles.scenarios import kg
    rows = [row for row in _rows_of(report, fields or (REGION,))
            if row.get("value_uri") in kg.UNLISTED_REGION
            and str(row.get("value_raw") or "").strip()]
    out = []
    for words, first in _distinct(rows, "value_raw"):

        def read(reply) -> Optional[bool]:
            said = str(reply.get("place") or "").strip().lower()
            return {"yes": True, "no": False}.get(said)

        def take(answer, words=words) -> None:
            for row in rows:
                if str(row.get("value_raw") or "").strip() == words:
                    row[PLACE] = bool(answer)

        out.append(Question(
            shown={"words": words, "line": _line(first)},
            read=read, take=take, why=_again("place"),
            noted={"value": words}))
    return out


# -- the names of one organisation --------------------------------------------

def catalogued(row: dict) -> bool:
    """Whether a row's value is the catalogue's and not printed."""
    return isinstance(row.get("catalogue"), dict)


def same_names(report, spec, fields=None) -> list:
    """One question for each field the step reads (`NAMED` where it names
    none) the publication gives more than one name of: which of the names are one organisation (one funder).
    The names are those the catalogue gave, then those the rows read, each
    once; a read name with its line. The rows of the names of one thing go
    by one name afterwards (`value_same`): the catalogue's where one of
    them is the catalogue's, else the first read."""
    from docpipe.extraction.addressed import field_shown
    out = []
    for uri in fields or NAMED:
        field = getattr(spec, "by_uri", {}).get(uri)
        rows = _rows(report, uri)
        printed = dict(_distinct([row for row in rows
                                  if not catalogued(row)]))
        # The catalogue's names first: the first name of a group is the one
        # the group goes by.
        names = _distinct([row for row in rows if catalogued(row)]
                          + [row for row in rows if not catalogued(row)])
        if field is None or len(names) < 2:
            continue

        def read(reply, size=len(names)) -> Optional[list]:
            groups = reply.get("same")
            if not isinstance(groups, list):
                return None
            taken: list = []
            for group in groups:
                picked = numbers(group, size) if isinstance(group, list) \
                    else None
                if picked is None or len(picked) < 2 or set(picked) & {
                        number for one in taken for number in one}:
                    return None
                taken.append(sorted(picked))
            return taken

        def take(answer, names=names, rows=rows) -> None:
            for group in answer:
                members = [names[number - 1][0] for number in group]
                for row in rows:
                    if row["value"].strip() in members:
                        row[SAME] = members[0]

        out.append(Question(
            shown={"field": field_shown(field), "names": [
                {"number": number, "name": text,
                 **({"from": "catalogue"} if catalogued(row) else {}),
                 **({"line": _line(printed[text])} if text in printed
                    else {})}
                for number, (text, row) in enumerate(names, start=1)]},
            read=read, take=take, options={"size": len(names)},
            why=_again("names"),
            noted={"parameter": uri}))
    return out


# {the preset of a step: the questions it asks of a document}; a step's
# setting `fields` is handed to the function as `fields`, and the step's
# default of it is the module's constant above (`FIELDS`).
QUESTIONS = {"name_forms": name_forms, "description": description,
             "region_place": region_place, "same_names": same_names}

# The fields each step reads where its setting `fields` says nothing else
# (setting of the presets in `blocks.py`, several separated by commas).
FIELDS = {"name_forms": LABEL, "description": ABSTRACT,
          "region_place": REGION, "same_names": ", ".join(NAMED)}
