"""
completion.py: What a publication's own text leaves open of its identity,
looked up in an open catalogue (owner decisions 2026-11-04).

A paper's PDF is often the authors' manuscript: it prints its title and its
authors, and neither its DOI nor its year. After a document's fold a program
asks OpenAlex, whose records are CC0, for the publication's record and fills
the parameters its front pages do not give: the DOI, the year and, where
they name no author, the authors. The year is the value, as the parameter
defines it, and the record keeps the full date.

Where a DOI the publication carries itself finds the record (the one the corpus
index holds, or one read on its front pages), the fields of the graph rule
`catalogue_first_fields` (the title, the authors, the year and the DOI) come
from it whatever the front pages print, and the graph takes them first (owner
decisions 2026-11-24: a list of authors read off a title page joined people in
one node, split one into two and kept footnote marks; what the catalogue can
give is preferred). The record's title is told without markup. Every author the
record gives carries its OpenAlex id and its ORCID, which the graph compares a
person of the OEKG with (`known.py`).

A value looked up is a statement about this publication: the record was found
by its own DOI or title, so the row's work is this publication whatever work
the row it was found with was read for. A document that prints no title is
asked by its DOI, where one is known, and its rows stand on the DOI row read,
else on a row made of the document alone.

The record is the first one these keys find, in this order: the DOI the corpus
index holds for the document (`DocumentMeta.doi` in the run's database), the
DOI the harvest read, the title the harvest read. The index's DOI goes first
because it belongs to this very file, while a DOI read off the page can be one
the paper cites, such as a dataset's: a DOI read is a key only where its row is
about this publication, and what its record gives goes first only where it was
read on a front page. A DOI names one publication, so its record is taken as it
is; a record the title finds counts only where at least two of its authors'
family names stand among the authors the harvest read, those of the front pages
where it read any there, or one where either side names one author.

Such a row is built like a computed one: its quote and its passage are those
of the read value the record was found with, the printed DOI, else the
title (a title row of this publication where there is one); the record
stands beside it (`catalogue`), and the flag `catalogue`
makes it a D (`trust.FLAG_REASONS`). A value the document prints on its
front pages goes first: a parameter read there, or looked up already, is not
looked up. One read only elsewhere is, since a chapter on other studies and
a reference list print other works' values, and the graph takes the record's
value before such a reading (owner decision 2026-11-05, `front.py`). The
title and the DOI the record is found with are those of the front pages
where they were read there. No model is asked.

The first time the catalogue cannot be reached at all, the run asks it no
more (`OFFLINE`, rule `catalogue_stop_when_offline`): each later document of
that run says so at once instead of waiting out the timeout. The state is the
run's, not the process's: a run that starts afterwards asks again.

Every value here is a rule read when the catalogue is asked (`rules.json`
beside `rules.py`): its address, the waiting time, the name the run gives it,
the keys and their order, the hits looked at, what a hit has to agree in, the
values it fills in and the flags a looked-up row shares with its anchor.

Author: Felix Vossel
"""
from __future__ import annotations

import html
import json
import re
import sqlite3
import threading
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from typing import Callable, Optional

from docpipe import rules
from docpipe.extraction import fields
from docpipe.extraction.addressed import THIS_PUBLICATION
from docpipe.extraction.trust import CATALOGUE
from docpipe.extraction.verify import TIER_TEXT
from docpipe.store.schema import readonly_uri
from profiles.scenarios.front import (front_pages, in_order, looked_up,
                                      read_in_front)



def works() -> str:
    """Where the catalogue answers (rule `catalogue_address`)."""
    return rules.get("catalogue_address", "scenarios")


# A generic client name where the rule `catalogue_user_agent` names none: the
# catalogue asks nothing more of a client.
GENERIC_CLIENT = "docpipe"
FIELDS = "id,doi,display_name,publication_date,publication_year,authorships"

TITLE = "publication_title"
AUTHOR = "publication_author"
DOI = "publication_doi"
ORGANISATION = "study_organisation"
# The coordinate that says which work a value is about; a looked-up value
# is about the publication itself (`addressed.THIS_PUBLICATION`).
WORK = "work"
SOURCE = "OpenAlex"

# The keys a record is found by, in the order the rule `catalogue_key_order`
# says (index DOI, read DOI, title).
BY_INDEX_DOI = "index_doi"
BY_READ_DOI = "doi"
BY_TITLE = "title"

# Set the first time the catalogue cannot be reached, and meant for the run
# that found it down: `offline` says so only while the rules that run took
# are the ones in effect (`docpipe.rules.use`), so a later run asks again.
OFFLINE = threading.Event()
_offline_for: list = [None]


def offline() -> bool:
    """Whether the catalogue was found unreachable by the run that goes on
    (rule `catalogue_stop_when_offline`)."""
    return (bool(rules.get("catalogue_stop_when_offline", "scenarios"))
            and OFFLINE.is_set()
            and (_offline_for[0] is None
                 or _offline_for[0] is rules.current()))


def went_offline() -> None:
    """Note that the catalogue could not be reached, for this run."""
    if rules.get("catalogue_stop_when_offline", "scenarios"):
        _offline_for[0] = rules.current()
        OFFLINE.set()


def _get(url: str) -> dict:
    request = urllib.request.Request(url, headers={
        "User-Agent": (rules.get("catalogue_user_agent", "scenarios")
                       or GENERIC_CLIENT)})
    with urllib.request.urlopen(
            request, timeout=rules.get("catalogue_timeout_s", "scenarios")) as response:
        return json.loads(response.read().decode("utf-8"))


def search_hits(title: str) -> list:
    """The records OpenAlex finds for *title*, as many as the rule
    `catalogue_hits_taken` says, best first."""
    query = urllib.parse.urlencode({
        "search": title, "select": FIELDS,
        "per_page": rules.get("catalogue_hits_taken", "scenarios")})
    return _get(f"{works()}?{query}").get("results") or []


def search(title: str) -> Optional[dict]:
    """The first record OpenAlex finds for *title*, or None."""
    results = search_hits(title)
    return results[0] if results else None


def by_doi(doi: str) -> Optional[dict]:
    """The record OpenAlex holds under *doi*, or None where it holds none."""
    query = urllib.parse.urlencode({"select": FIELDS})
    try:
        return _get(f"{works()}/doi:{urllib.parse.quote(doi, safe='/')}"
                    f"?{query}")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def record_by_doi(doi) -> Optional[dict]:
    """The record the catalogue holds under *doi*, None where it holds none
    or does not answer, as `complete` takes it: an answer with an error is
    none, a catalogue that cannot be reached is down for the run
    (`went_offline`). What a step that reads before the catalogue's step
    looks up with (`profiles/scenarios/blocks.publication_title`), handed
    to it by the run (`addressed.Reader.catalogue`)."""
    doi = bare_doi(doi) if doi else None
    if not doi or offline():
        return None
    try:
        return by_doi(doi)
    except urllib.error.HTTPError:          # it answered, with an error
        return None
    except OSError:                         # it could not be reached
        went_offline()
        return None
    except ValueError:                      # its reply was no record
        return None


def _name_word() -> str:
    """What a word of a name looks like: letters, at least as many as the
    rule `name_word_least_letters` says."""
    least = rules.get("name_word_least_letters", "scenarios")
    return r"[^\W\d_]{%d,}" % least


def words(name) -> set:
    """The words of a person's name as two lists can share them: without
    accents, marks, digits and case ("Keywan Riahi1,2*" -> keywan, riahi)."""
    plain = unicodedata.normalize("NFKD", str(name or ""))
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return {word.casefold() for word in re.findall(_name_word(), plain)}


def family(name) -> str:
    """The family name of a catalogue's author, the last word of the name
    it displays ("Jingyu Liu" -> liu)."""
    plain = unicodedata.normalize("NFKD", str(name or ""))
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    found = re.findall(_name_word(), plain)
    return found[-1].casefold() if found else ""


def authors_of(record: dict) -> list:
    return [(entry.get("author") or {}).get("display_name") or ""
            for entry in record.get("authorships") or ()]


def people_of(record: dict) -> list:
    """(name, who the catalogue says it is) for every author of the record
    that has a name, in the record's order: the OpenAlex id and the ORCID of
    its own entry, where it has them, what a node of the OEKG is compared
    with before it is taken for the same person (`known.py`). Each from its
    own entry, so that two authors of one name keep their own."""
    out = []
    for entry in record.get("authorships") or ():
        author = entry.get("author") or {}
        name = author.get("display_name") or ""
        if words(name):
            out.append((name, {key: author[key] for key in ("id", "orcid")
                               if author.get(key)}))
    return out


def institutions_of(record: dict) -> list:
    """(name, which institution the catalogue says it is) for every
    institution the record's authors belong to, each once, in the record's
    order: its OpenAlex id and its ROR, where it has them (owner decision
    2026-11-25, on the OEKG's review of a bundle: one organisation stood
    three times under three printed names; the catalogue's name is the one
    the names of one organisation go by, `choices.same_names`). Each from
    its own entry, so that two institutions of one name keep their own."""
    out: list = []
    seen: set = set()
    for entry in record.get("authorships") or ():
        for institution in entry.get("institutions") or ():
            name = (institution or {}).get("display_name") or ""
            who = {key: institution[key] for key in ("id", "ror")
                   if institution.get(key)}
            key = who.get("id") or who.get("ror") or name
            if words(name) and key not in seen:
                seen.add(key)
                out.append((name, who))
    return out


def first_fields() -> tuple:
    """The fields whose values the catalogue's record gives first where a
    DOI of the publication found it (graph rule `catalogue_first_fields`),
    asked for even where the front pages print them."""
    from docpipe import graphfile
    return tuple(graphfile.get("catalogue_first_fields", "scenarios") or ())


def matched(record: dict, read: list) -> list:
    """The family names of the record's authors that stand among the words
    of the authors the harvest read, each once, in the record's order."""
    said = set().union(*(words(name) for name in read)) if read else set()
    out: list = []
    for name in authors_of(record):
        name = family(name)
        if name and name in said and name not in out:
            out.append(name)
    return out


def accepted(record: dict, read: list) -> bool:
    """Whether the record a title found is the document: as many of its
    family names among the authors read as the rule `catalogue_family_names`
    says. Where a side names fewer authors than that, all of its authors
    have to agree, unless the rule `catalogue_fewer_authors_suffice` is off:
    then the number is kept as it is, and a record or a paper with fewer
    authors is never accepted by its title."""
    families = {family(name) for name in authors_of(record)} - {""}
    named = [name for name in read if words(name)]
    needed = rules.get("catalogue_family_names", "scenarios")
    if rules.get("catalogue_fewer_authors_suffice", "scenarios"):
        needed = min(needed, len(families), len(named))
    elif len(families) < needed or len(named) < needed:
        return False
    return needed >= 1 and len(matched(record, read)) >= needed


def bare_doi(text) -> Optional[str]:
    """A DOI alone, without the resolver or the "doi:" before it."""
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)\s*", "",
                 str(text or "").strip(), flags=re.I)
    return doi or None


def index_doi(conn, document_id) -> Optional[str]:
    """The DOI the corpus index holds for the document (`DocumentMeta.doi`),
    without its resolver, or None where it holds none."""
    try:
        row = conn.execute("SELECT doi FROM DocumentMeta WHERE document = ?",
                           (document_id,)).fetchone()
    except sqlite3.Error:
        return None
    return bare_doi(row[0]) if row and row[0] else None


def _index_doi_in(db, document_id) -> Optional[str]:
    try:
        conn = sqlite3.connect(readonly_uri(db), uri=True)
    except sqlite3.Error:
        return None
    try:
        return index_doi(conn, document_id)
    finally:
        conn.close()


def doi_of(record: dict) -> Optional[str]:
    return bare_doi(record.get("doi"))


def year_of(record: dict) -> Optional[str]:
    year = str(record.get("publication_year") or "")
    if not re.fullmatch(r"\d{4}", year):
        year = str(record.get("publication_date") or "")[:4]
    return year if re.fullmatch(r"\d{4}", year) else None


def _one(value) -> list:
    return [value] if value else []


# A tag of the markup a catalogue writes a title with, by its form: a name
# right after "<" or "</", attributes only as name="value", closed by ">" or
# "/>". "x<y and y>z" and "1 < 2" are no tags; a pair of signs that encloses
# exactly this form ("a<b>c") reads as one.
_TAG = re.compile(
    r"""</?([A-Za-z][\w:.-]*)"""
    r"""(?:\s+[\w:.-]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'<>=]+))*\s*/?>""")
# The tags that break a line: a space stands for them, nothing for the others
# (CO<sub>2</sub> is CO2).
_BREAKS = ("br", "p", "div", "li", "tr", "td", "th")


def title_of(record: dict) -> Optional[str]:
    """The record's title as text: its HTML entities unescaped, then its
    markup tags removed (`_TAG`; a tag that breaks a line leaves a space),
    and every run of space one space. Unescaped first, so that markup the
    catalogue holds escaped goes as well. None where it has none."""
    text = html.unescape(str(record.get("display_name") or ""))
    text = _TAG.sub(
        lambda tag: " " if tag.group(1).lower() in _BREAKS else "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


# The parameters a record can fill, each with the values it takes from it;
# the rule `catalogue_fills` says which of them it does.
FILLED = {TITLE: lambda record: _one(title_of(record)),
          DOI: lambda record: _one(doi_of(record)),
          "publication_date": lambda record: _one(year_of(record)),
          AUTHOR: lambda record: [name for name in authors_of(record)
                                  if words(name)],
          ORGANISATION: lambda record: [name for name, _who
                                        in institutions_of(record)]}
# Who a looked-up value is, by the field it is of: (the values with what
# the catalogue says each is, the key of the row's record it stands under).
IDENTIFIED = {AUTHOR: (people_of, "person"),
              ORGANISATION: (institutions_of, "institution")}


def evidence(record: dict, key: tuple, hit: list) -> dict:
    """The record a looked-up value stands on, as the row carries it."""
    return {"source": SOURCE, "id": record.get("id"),
            "key": key[0], "searched": key[1],
            "title": record.get("display_name"),
            "authors": authors_of(record), "matched": hit,
            "doi": doi_of(record),
            "publication_date": record.get("publication_date")}


def row_of(anchor: dict, uri: str, value: str, record: dict, key: tuple,
           hit: list) -> dict:
    """A looked-up value in the shape of the read row it was found with:
    its quote and its passage, the record beside it. The row is about this
    publication whatever work the anchor was read for, since the record was
    found by this publication's own key: its work is this publication, a
    coordinate decided by rule, and carries none of the anchor's evidence for
    its work."""
    row = dict(anchor)
    for name in [name for name in row
                 if name == WORK or name.startswith(f"{WORK}_")]:
        del row[name]
    row[WORK] = THIS_PUBLICATION
    row[f"{WORK}_state"] = fields.DERIVED
    row.update(parameter=uri, value=value, value_raw=value,
               flags=[flag for flag in anchor.get("flags") or ()
                      if flag in rules.get("catalogue_inherited_flags",
                                           "scenarios")] + [CATALOGUE],
               catalogue=evidence(record, key, hit))
    row["provenance"] = {**(anchor.get("provenance") or {}), "via": CATALOGUE}
    return row


def _most_read(rows: list) -> Optional[dict]:
    """The row of the value most of *rows* read, as the graph takes it."""
    if not rows:
        return None
    value = Counter(row["value"] for row in rows).most_common(1)[0][0]
    return next(row for row in rows if row["value"] == value)


def _by_title(title: str, read: list,
              fetch: Optional[Callable] = None) -> Optional[dict]:
    """The record the title finds: the first hit, or where the rule
    `catalogue_hits_taken` looks at more, the first of them the authors
    agree with, else the first."""
    if fetch is not None:
        return fetch(title)
    if rules.get("catalogue_hits_taken", "scenarios") == 1:
        return search(title)
    hits = search_hits(title)
    return next((hit for hit in hits if accepted(hit, read)),
                hits[0] if hits else None)


def complete(report, spec, *, fetch: Optional[Callable] = None,
             fetch_doi: Optional[Callable] = None,
             catalogue_doi: Optional[str] = None,
             db=None) -> Optional[dict]:
    """Fill what the document's front pages leave open of DOI, year and
    authors from its catalogue record, and give the fields of the graph rule
    `catalogue_first_fields` from it whatever the front pages print, where
    a DOI of the publication finds it (the one the corpus index holds, or
    one read on a front page); an author so given carries who the catalogue
    says it is (`people_of`). From the record that is taken, the one the
    title finds where no DOI finds one, it adds the values of the fields
    of the rule `catalogue_adds` beside the ones the publication prints:
    the institutions of its authors, each with which institution the
    catalogue says it is (`institutions_of`). *catalogue_doi* is the DOI
    the corpus index holds for the document; where it is not given, it is
    read from *db*, the run's database. What it came to, for the trace, or
    None where nothing was open."""
    known = {parameter.uri for parameter in spec.parameters}
    front = front_pages([row for row in report.tuples
                         if row.get("parameter") == TITLE
                         and not looked_up(row)])

    def given(uri: str) -> bool:
        """Whether a front page gave *uri*, or the catalogue was asked."""
        rows = [row for row in report.tuples if row.get("parameter") == uri]
        return bool(read_in_front(rows, front)) \
            or any(looked_up(row) for row in rows)
    wanted = [uri for uri in rules.get("catalogue_fills", "scenarios")
              if uri in FILLED and uri in known and not given(uri)]
    # Asked for even where a front page printed them, once: only where the
    # catalogue was not asked for them already (owner decision 2026-11-24).
    first = [uri for uri in first_fields()
             if uri in FILLED and uri in known and uri not in wanted
             and not any(looked_up(row) for row in report.tuples
                         if row.get("parameter") == uri)]
    # Added beside what the publication prints, once (owner decisions
    # 2026-11-25): not where a record has given a value already, whose
    # institutions were added then, or it names none.
    asked_before = any(looked_up(row) for row in report.tuples)
    adds = [] if asked_before else [
        uri for uri in rules.get("catalogue_adds", "scenarios")
        if uri in FILLED and uri in known
        and uri not in wanted and uri not in first]
    if not wanted and not first and not adds:
        return None

    def rows_of(uri: str) -> list:
        return [row for row in report.tuples if row.get("parameter") == uri
                and isinstance(row.get("value"), str) and row["value"].strip()]

    def own(uri: str, rows: list) -> list:
        """The rows of *rows* that are about this publication, as the graph
        takes them (`fields.in_parameter`, which knows the entry by its
        name as a reading writes it and by its key)."""
        field = spec.by_uri.get(uri)
        return [row for row in rows
                if field is not None and fields.in_parameter(field, row)]

    # The title the catalogue gave is no title read, and none to anchor on.
    titles = [row for row in rows_of(TITLE) if not looked_up(row)]
    # A row about another work is no anchor of this publication's values,
    # where one is about it.
    title_row = _most_read(in_order(own(TITLE, titles) or titles, front))
    if catalogue_doi is None and db is not None:
        catalogue_doi = _index_doi_in(db, report.document_id)
    # A key to the record is a DOI of this publication: never one read for
    # a work it cites, whose record would be taken for its own; and not one
    # the catalogue gave, whose record was found by the title and asked by
    # that DOI would count as found by one.
    doi_row = _most_read(in_order(own(DOI, [
        row for row in rows_of(DOI)
        if bare_doi(row["value"]) and not looked_up(row)]), front))
    index_doi = bare_doi(catalogue_doi)
    # Without a title the graph has no node to put a value on, unless a DOI
    # finds the record that gives it one.
    if title_row is None and not index_doi and doi_row is None:
        return {"outcome": "no_title", "open": wanted}
    if offline():
        return {"outcome": "offline", "open": wanted}
    # The row a looked-up value stands on: the title read; else the DOI read;
    # else a row made of the document alone.
    anchor_row = title_row if title_row is not None else (
        doi_row if doi_row is not None else
        {"tier": TIER_TEXT, "provenance": {"document_id": report.document_id}})
    offered = {BY_INDEX_DOI: ((index_doi, anchor_row) if index_doi else None),
               BY_READ_DOI: ((bare_doi(doi_row["value"]), doi_row)
                             if doi_row is not None else None),
               BY_TITLE: ((title_row["value"], title_row)
                          if title_row is not None else None)}
    keys = []
    for kind in rules.get("catalogue_key_order", "scenarios"):
        if offered.get(kind) is None:
            continue
        value, row = offered[kind]
        # One DOI is asked once, whichever of the two keys names it.
        if kind != BY_TITLE and any(k[1].casefold() == value.casefold()
                                    for k in keys if k[0] != BY_TITLE):
            continue
        keys.append((kind, value, row))
    def its_own(kind: str, row: dict) -> bool:
        """Whether a record this key finds is the publication's beyond
        doubt, so that what it gives goes first: found by the DOI the
        corpus index holds, or by a DOI of the publication read on one of
        its front pages. A title only narrows it down, and a DOI read
        further in may be one of a work the text cites."""
        return kind == BY_INDEX_DOI or (
            kind == BY_READ_DOI and bool(read_in_front([row], front)))

    # What a record gives first is its own record's alone; what it adds, any
    # record's that is taken: the one the title finds where no DOI finds
    # one (owner decision 2026-11-25: "wenn es das einzige ist, was wir
    # haben dann auch das").
    if not any(its_own(kind, row) for kind, _, row in keys):
        first = []
        if not wanted and not adds:
            return None
    # The authors a record the title finds is matched against are those of
    # this publication, where it names any.
    authors = [row for row in report.tuples
               if row.get("parameter") == AUTHOR]
    read = [row.get("value")
            for row in in_order(own(AUTHOR, authors) or authors, front)]

    record = key = anchor = None
    try:
        for kind, value, row in keys:
            found = (_by_title(value, read, fetch) if kind == BY_TITLE
                     else (fetch_doi or by_doi)(value))
            if found:
                record, key, anchor = found, (kind, value), row
                break
    except urllib.error.HTTPError as exc:   # it answered, with an error
        return {"outcome": "error", "open": wanted,
                "detail": f"HTTP {exc.code}"}
    except OSError as exc:                  # it could not be reached
        went_offline()
        return {"outcome": "offline", "open": wanted,
                "detail": str(exc)[:200]}
    except ValueError as exc:               # its reply was no record
        return {"outcome": "error", "open": wanted, "detail": str(exc)[:200]}
    if record is None:
        return {"outcome": "no_hit", "open": wanted}
    hit = matched(record, read)
    if (key[0] == BY_TITLE
            and rules.get("catalogue_title_hit_needs_authors", "scenarios")
            and not accepted(record, read)):
        return {"outcome": "authors", "open": wanted, "id": record.get("id"),
                "matched": hit}
    if not its_own(key[0], anchor):
        first = []
    taken = []
    for uri in wanted + first + adds:
        who_of, under = IDENTIFIED.get(uri, (None, None))
        given = (who_of(record) if who_of is not None
                 else [(value, None) for value in FILLED[uri](record)])
        for value, who in given:
            row = row_of(anchor, uri, value, record, key, hit)
            if who is not None:
                row["catalogue"][under] = who
            report.tuples.append(row)
        if given:
            taken.append(uri)
    # Open is what the front pages left open and the record did not give; a
    # field the catalogue only went first for, or added to, was never open.
    return {"outcome": "taken" if taken else "empty", "filled": taken,
            "open": [uri for uri in wanted if uri not in taken],
            "first": [uri for uri in first if uri in taken],
            "added": [uri for uri in adds if uri in taken],
            "id": record.get("id"), "key": key[0], "matched": hit}
