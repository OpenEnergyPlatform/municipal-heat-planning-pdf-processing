"""
blocks.py: What only scenario papers ask (owner decisions 2026-11-12: the
plan of the general blocks, point 8, and in the evening every question is
"Ask the model" with a preset): the works a publication presents, compares
or cites, the work of a value, and the entry of a scenario's name in the
document's list. The page offers the presets beside the general ones where
this profile is open (`blocks.offered`), and a flow of another profile
cannot take them.

Author: Felix Vossel
"""
from docpipe.extraction.choices import CHOOSE, RUN_ORDER, fields_setting
from docpipe.extraction.presets import VALUE_PLACE, Preset, i
from docpipe.extraction.targets import Target
from profiles.scenarios.choices import FIELDS


def works(ask, counts, details: bool = True, each=None):
    """The works the document presents, compares or cites beside itself
    (owner decisions 2026-11-08, h, and 2026-11-09): every piece asked once
    which of its lines speak of another work and which line shows the rest
    are this publication's own, kept for the values found in it
    (`Plan.works_of`, `inherit_work`); each name of a work asked against
    the document's list of works, piece by piece in the plan's order, and
    each new work asked at its line for what the profile asks of a work
    (the questions of the spec's `works.fields`, such as its title, its
    organisation, its year; none where it lists none), side by side:
    values of that work, never of this publication, which the graph does
    not take. Without *details* only the list and the works of the pieces
    are built, as a pass needs them for the work of its values; *each* runs
    the pieces' requests side by side, the reader's way where None."""
    from docpipe.extraction.addressed import PieceWork
    from docpipe.extraction.pipeline import Batch, WorkItem
    from docpipe.extraction.reading import Read
    reader, plan = ask.reader, ask.plan
    doc = ask.doc
    if reader.works_field is None or "work" not in plan.names \
            or not ask.asks():
        return None
    field_ = reader.works_field or {}
    shown_field = {"name": field_.get("name", "work"),
                   "means": field_.get("means", "")}
    chunks = list(plan.pieces(False))
    asked = (each or reader.each)(chunks, lambda chunk: _piece(
        ask, shown_field, chunk, counts))
    names = plan.names["work"]
    new: list = []
    for chunk, got in zip(chunks, asked):
        if got is None:
            continue
        shown, held, own = got
        finds = []
        for one in held:
            before = len(names.entries)
            picked = reader.name_of(plan, "work", one.words, one, counts)
            if not picked:
                continue
            number = picked[0][1]
            if number > before:
                new.append((number, one, chunk))
            finds.append((reader.covered(chunk, one), number, one))
        plan.works_of[chunk.key] = PieceWork(finds, own, shown.evidence())
    plan.works_built = True
    if not details:
        reader._traced("works", plan.document_id,
                       works=len(names.entries), new=len(new))
        return None
    jobs = [(number, one, uri, question, chunk)
            for number, one, chunk in new
            for uri, question in (field_.get("fields") or {}).items()
            if reader.spec.by_uri.get(uri) is not None]
    made = reader.each(jobs, lambda job: _detail(
        ask, reader.spec.by_uri[job[2]], job[3], job[1],
        names.entries[job[0] - 1].label, counts, job[4]))
    reads: dict = {}
    for job, got in zip(jobs, made):
        if got is None:
            continue
        claim, source = got
        parameter = reader.spec.by_uri[job[2]]
        key = (parameter.uri, source.owner_kind, source.owner_id,
               source.text if claim.get("at") is None else None)
        read = reads.get(key)
        if read is None:
            read = reads[key] = Read(Batch(
                plan.document_id, parameter,
                [WorkItem(plan.document_id, parameter, source)],
                spec=reader.spec), [])
        read.claims.append(claim)
    reader._traced("works", plan.document_id,
                   works=len(names.entries), new=len(new))
    doc.reads.extend(reads.values())
    return None


def _piece(ask, shown_field: dict, chunk, counts):
    """(shown, [Found] of other works, the line of this publication's own
    or None) of one piece's request: the piece with the headings up to it
    and the title page; what does not hold is asked again with its reason
    (as often as the flow says). None where no answer came."""
    from docpipe.extraction import forms
    from docpipe.extraction.addressed import refusals
    from docpipe.extraction.addressed import joined
    reader, plan = ask.reader, ask.plan
    req = ask.request({"chunk": chunk, "works_field": shown_field})
    shape, example = forms.of(ask.reply, req)
    noted = {"parameter": "work", "kind": chunk.passage.kind,
             "owner": chunk.passage.source.owner_id, "chunk": chunk.index}
    reply = ask.ask(req, shape, example, counts, **noted)
    if not isinstance(reply, dict):
        return None
    held, refused = reader._finds(plan, req.shown, reply)
    own, why = reader.own_line(plan, req.shown, chunk, reply.get("own"))
    if why is not None:
        refused.append((reply.get("own"), why))
    for _, reason in refused:
        counts.fail(reason)
    for _ in range(reader.follow_ups()):
        if not refused:
            break
        reply = ask.follow(req, shape, example, reply, refusals(refused),
                           counts, **noted)
        if not isinstance(reply, dict):
            break
        more, refused = reader._finds(plan, req.shown, reply)
        held = joined(held, more)
        if own is None:
            own, why = reader.own_line(plan, req.shown, chunk,
                                       reply.get("own"))
            if why is not None:
                refused.append((reply.get("own"), why))
    return req.shown, held, own


def _detail(ask, parameter, question: str, one, label: str, counts, chunk):
    """One detail of a work, asked with the piece that names it, as the
    step "Ask a detail of a cited work" says (`work_detail`): (the claim of
    a value of *parameter* whose work is that work, with the line as its
    quote, the passage it is checked against); None where no line gives
    it. A heading is quoted as it is shown, and checked against itself.
    Where the piece names the work in short ("(Prognos 2021)", "[12]"),
    the reply may fetch the place that says it in full, such as the entry
    of the list of references, and the detail is asked again with it
    (owner decision 2026-11-12); its line is then the quote."""
    from docpipe.extraction import fields, forms
    from docpipe.extraction.addressed import (ANOTHER_WORK, field_shown,
                                              resolve)
    from docpipe.extraction.fields import READ
    from docpipe.extraction.general import nested
    from docpipe.extraction.units import letter_headings
    from docpipe.extraction.verify import flat
    reader, plan = ask.reader, ask.plan
    sub = nested(reader, "work_detail", plan, {
        "chunk": chunk, "detail_field": field_shown(parameter),
        "work": label, "question": question})
    req = sub.request()
    shape, example = forms.of(sub.reply, req, several=False,
                              more=sub.fetch)
    noted = {"parameter": parameter.uri, "coordinate": "work"}
    reply = sub.ask(req, shape, example, counts, **noted)
    with sub.prompting():
        reply, _payload, shown = reader.asked_with_fetched(
            sub.kind, plan, req.payload, reply, shape, example, counts,
            noted, [chunk] if chunk is not None
            else reader.anchor_of(plan, one), req.shown)
    finds = reader.coord_finds(reply)
    if not finds:
        return None
    got = resolve(shown, finds[0], plan.passages)
    if got.why is not None or got.passage is None:
        return None
    if got.letter == letter_headings():
        claim = {"source": "Q1", "value": got.words, "quote": got.quote}
        source = got.source
    else:
        claim = reader.claim(plan, parameter, got, counts)
        source = got.passage.source
    work = next((s for s in fields.axis_slots(parameter)
                 if s.name == "work"), None)
    if claim is None or work is None:
        return (claim, source) if claim is not None else None
    option = next((o.label for o in work.options
                   if o.uri == ANOTHER_WORK), ANOTHER_WORK)
    named = one.words if flat(one.words).casefold() \
        in flat(one.quote).casefold() else label
    claim.update({"work": option, "work_state": READ,
                  "work_raw": named, "work_quote": one.quote,
                  "work_source": [one.source.owner_kind,
                                  one.source.owner_id],
                  "work_window": ["piece", 1], "work_means": [label]})
    return claim, source


def works_for_pass(ask, counts) -> None:
    """The works of the pieces where their step did not run, as in a pass
    over the places an earlier harvest found, the passages nobody read, or
    a coordinate asked again (owner decision 2026-11-13, point 10): asked
    once, for the first value that asks its work, as the drawing's step
    asks them, without the details of new works; not where the drawing has
    no such step or it is off. The values that wait for them hold the
    run's threads, so the pieces are asked on threads of their own
    (`apart`)."""
    from docpipe.extraction import blocks
    from docpipe.extraction import flow as flow_map
    from docpipe.extraction.general import nested
    reader, plan = ask.reader, ask.plan
    with plan.key_lock(("works",)):
        if plan.works_built:
            return
        node = next((n for n, _frames in flow_map.on(reader.engine.tree)
                     if blocks.target_of(n) == "works"), None)
        if node is not None:
            works(nested(reader, "works", plan, {}, node=node), counts,
                  details=False, each=apart)
        plan.works_built = True


def apart(jobs: list, run) -> list:
    """*run(job)* for each of *jobs* on threads of their own, the results
    in the order of the jobs (as `runner.run_each`, which runs them on the
    run's threads): work that jobs on the run's threads wait for cannot
    wait for those threads itself. The requests still go through the run's
    one queue."""
    import concurrent.futures
    import contextvars
    from docpipe.extraction import runner
    jobs = list(jobs)
    if runner.AHEAD is None or runner.LIMIT is None or len(jobs) < 2:
        return [run(job) for job in jobs]
    with concurrent.futures.ThreadPoolExecutor(
            max_workers=max(1, int(runner.LIMIT.maximum)),
            thread_name_prefix="works") as pool:
        futures = [pool.submit(contextvars.copy_context().run, run, job)
                   for job in jobs]
        try:
            return [future.result() for future in futures]
        except BaseException:
            for future in futures:
                future.cancel()
            raise


def work_of_value(ask, counts):
    """The work of one value (owner decisions 2026-11-09): the work of the
    line it stands in where its piece's work request named one
    (`inherit_work`), else asked as an entry of the document's list of
    works with the value's line, the headings and the title page, the
    answer the entry and the line that shows it; 0 leaves it `unstated`,
    and it is never searched. What does not hold is asked again with its
    reason (as often as the flow says), then stays `unbacked`."""
    from docpipe.extraction import forms, shows
    from docpipe.extraction.engine import Answer
    from docpipe.extraction.fields import UNBACKED
    from docpipe.extraction.targets import coord_notes
    reader, plan = ask.reader, ask.plan
    coord = ask.scope.get("coord")
    row, slot = coord.row, coord.slot
    if "work" not in plan.names:
        return None
    if not plan.works_built:
        works_for_pass(ask, counts)
    if reader.inherit_work(plan, row, slot) \
            or not shows.has_place(plan, row.claim):
        return Answer(True)
    names = plan.names["work"]
    req = ask.request({"options": [f"{number} {text}"
                                   for number, text in names.shown()]})
    shape, example = forms.of(ask.reply, req)
    noted = coord_notes(coord)
    reply = ask.ask(req, shape, example, counts, **noted)
    if not isinstance(reply, dict):
        return Answer(True)
    failed = reader.read_work(plan, row, slot, req.shown, reply)
    if failed:
        for _ in range(reader.follow_ups()):
            reply = ask.follow(req, shape, example, reply, failed, counts,
                               **noted)
            if not isinstance(reply, dict):
                break
            failed = reader.read_work(plan, row, slot, req.shown, reply)
            if not failed:
                break
        if failed:
            row.claim[f"{slot.name}_state"] = UNBACKED
    return Answer(True)


def value_names(ask, counts):
    """The entry of the document's list each row of a value names, a new
    one where it is not on the list yet (`addressed.Reader.named_value`),
    asked as this step says."""
    value = ask.scope.get("value")
    plan = ask.plan
    parameter = value.read.batch.parameter
    merged = getattr(parameter, "merged", None)
    if not merged or merged not in plan.names:
        return None
    for one in value.rows:
        ask.reader.named_value(plan, parameter, one, counts, node=ask.node)
    return None


# The fields a publication says of itself on its first pages, read before
# its list of works is used (owner decision 2026-12-14).
TITLE = "publication_title"
DOI = "publication_doi"


def publication_title(ask, counts):
    """What the publication is called, before its list of works is used
    (owner decision 2026-12-14): the title of its record in the catalogue
    where the DOI the corpus index holds finds one, and the catalogue step
    then gives it as the value of the title; else read on its title page
    and the pages put in front of it (Covers), first its DOI, then its
    title, each a value of its field and checked as every value is, the
    title of the record the DOI read finds going before the title read.
    The first entry of the list of works describes this publication with
    it, "this publication" alone where there is none. A field so given is
    not asked again by the steps after it (`Plan.given`)."""
    from docpipe.extraction import flow as flow_map
    from docpipe.extraction.units import passage_of
    from profiles.scenarios import completion
    reader, plan, doc = ask.reader, ask.plan, ask.doc
    if reader.works_field is None or plan is None or doc is None:
        return None
    front = dict(reader.front(plan.document_id) or {})
    covers = [one for one in (passage_of(source, None)
                              for source in front.get("cover") or ())
              if one.lines]
    plan.cover_passages = {one.owner: one for one in covers}
    plan.cover = [(line, one.source) for one in covers for line in one.lines]
    spec = reader.spec
    title_field, doi_field = spec.by_uri.get(TITLE), spec.by_uri.get(DOI)
    looks_up = flow_map.box_on(reader.engine.tree, "catalogue")
    title, how = None, "none"
    record = reader.catalogue(front.get("doi")) \
        if looks_up and front.get("doi") else None
    if record is not None:
        title = completion.title_of(record)
        if title and title_field is not None:
            plan.given.add(TITLE)
            how = "catalogue"
    if title is None:
        if doi_field is not None:
            found = _first_pages_values(ask, doi_field, counts)
            if found:
                plan.given.add(DOI)
                doi = completion.bare_doi(found[0].get("value"))
                record = reader.catalogue(doi) if looks_up and doi else None
                title = completion.title_of(record) if record else None
                how = "catalogue by the doi read" if title else how
        if title_field is not None:
            found = _first_pages_values(ask, title_field, counts)
            if found:
                plan.given.add(TITLE)
                if title is None:
                    title, how = str(found[0].get("value") or ""), "read"
    reader.titled(plan, title)
    reader._traced("publication_title", plan.document_id, title=title,
                   way=how, covers=len(covers),
                   given=sorted(plan.given))
    return None


def _first_pages_values(ask, parameter, counts) -> list:
    """The values of *parameter* one request finds on the title page and
    the pages put in front of the publication, each a claim checked as
    every value is (the line its address names was shown, its words stand
    in that line), what did not hold asked again with why; kept in the read
    of the passage it stands in, its work this publication, decided by the
    question (`DERIVED`) as the catalogue's values are."""
    from docpipe.extraction import fields, forms
    from docpipe.extraction.addressed import (THIS_PUBLICATION, joined,
                                              refusals)
    from docpipe.extraction.engine import FieldItem
    from docpipe.extraction.fields import DERIVED
    from docpipe.extraction.pipeline import Batch, WorkItem
    from docpipe.extraction.reading import Read
    reader, plan, doc = ask.reader, ask.plan, ask.doc
    listed = reader.listed(parameter)
    item = FieldItem(parameter.uri, None, None, parameter.is_numeric,
                     listed, parameter)
    slot = next((one for one in fields.axis_slots(parameter)
                 if one.name == "work"), None)
    work = next((option.label for option in slot.options
                 if option.uri == THIS_PUBLICATION), None) \
        if slot is not None else None
    req = ask.request({"fact": item})
    if not req.shown.blocks:
        return []
    shape, example = forms.of(ask.reply, req, closed=listed is not None,
                              at=ask.setting("example_at"))
    noted = {"parameter": parameter.uri}
    passages = {**plan.passages, **plan.cover_passages}
    reply = ask.ask(req, shape, example, counts, **noted)
    if not isinstance(reply, dict):
        return []
    held, refused = reader._finds(plan, req.shown, reply, listed,
                                  parameter.is_numeric, passages)
    for _, why in refused:
        counts.fail(why)
    for _ in range(reader.follow_ups()):
        if not refused:
            break
        reply = ask.follow(req, shape, example, reply, refusals(refused),
                           counts, **noted)
        if not isinstance(reply, dict):
            break
        more, refused = reader._finds(plan, req.shown, reply, listed,
                                      parameter.is_numeric, passages)
        held = joined(held, more)
    claims = []
    reads: dict = {}
    for got in held:
        claim = reader.claim(plan, parameter, got, counts)
        if claim is None:
            continue
        # Asked as a value of this publication: its work is this one.
        if work is not None:
            claim.update({"work": work, "work_state": DERIVED})
        source = got.passage.source
        read = reads.get((source.owner_kind, source.owner_id))
        if read is None:
            read = reads[(source.owner_kind, source.owner_id)] = Read(Batch(
                plan.document_id, parameter,
                [WorkItem(plan.document_id, parameter, source)],
                spec=reader.spec), [])
        read.claims.append(claim)
        claims.append(claim)
    # Beside the reads of the fields, as the details of a work are: its
    # work is decided by the question, which no later step asks again.
    doc.reads.extend(reads.values())
    return claims


TARGETS = (
    Target("publication_title", "the title of the publication",
           "The publication's title before its list of works is used: "
           "from the catalogue where the DOI the corpus index holds finds "
           "its record, else read on its title page and the pages put in "
           "front of it, first its DOI, then its title, each a value of its "
           "field; the first entry of the list of works describes this "
           "publication with it.", publication_title,
           gives=("fact",), forms=("finds",), outputs=("values",)),
    Target("works", "the works of the document",
           "Every chunk asked which of its lines name another work and "
           "which line shows the rest are this publication's own; each "
           "named work looked up in the document's list of works, each new "
           "one asked for its details.", works,
           gives=("chunk", "works_field"), forms=("works",),
           outputs=("values", "lists")),
    Target("work_detail", "a detail of a cited work",
           "A detail of a new work (its title, organisation, year) read at "
           "the line of the chunk that names it.", nested=True,
           gives=("chunk", "detail_field", "work", "question"),
           forms=("place",)),
    Target("work_of_value", "the work of a value",
           "The work a value belongs to: the work of its line where its "
           "chunk named one, else the entry of the document's list of works "
           "the model chooses, with the line that shows it; 0 is not "
           "stated.", work_of_value, gives=("options",),
           forms=("work_choice",)),
    Target("value_name", "the entry of a value's name",
           "The entry of the document's list of names each row of a value "
           "names, a new one where it is not on the list yet.", value_names,
           gives=("words", "find", "work", "holds", "options"),
           forms=("name",),
           outputs=("values",)),
)

# The question inside the works' answers that asks a new work's details.
NESTED_PRESETS = {"work_detail": "work_detail"}


# -- the forms of the answers that choose among what was read -----------------
#
# Each asks for numbers of the things its request shows (owner decisions
# 2026-11-25); what an answer does to the rows is `choices.py`.

def _reply(name: str, properties: dict) -> dict:
    from docpipe.extraction.addressed import _format
    return _format(name, {"type": "object", "properties": properties,
                          "required": list(properties),
                          "additionalProperties": False})


def name_forms_reply(req, size: int = 2) -> tuple:
    """Which printed form of a scenario is its name and which its short
    name, each by its number; 0 where the forms hold no short name."""
    return (_reply("name_forms_reply", {"name": {"type": "integer"},
                                        "short": {"type": "integer"}}),
            {"name": 1, "short": min(2, size)})


def sentence_reply(req, size: int = 2) -> tuple:
    """The number of the sentence that says what the scenario assumes."""
    return (_reply("sentence_reply", {"sentence": {"type": "integer"}}),
            {"sentence": 1})


def place_reply(req) -> tuple:
    """Whether the words name a place: yes or no."""
    return (_reply("place_reply", {"place": {"enum": ["yes", "no"]}}),
            {"place": "yes"})


def same_names_reply(req, size: int = 2) -> tuple:
    """The names that are one thing, each group a list of their numbers; an
    empty list where no two are."""
    return (_reply("same_names_reply", {"same": {
        "type": "array", "items": {"type": "array",
                                   "items": {"type": "integer"}}}}),
            {"same": [[1, min(2, size)]]})


FORMS = (
    ("name_forms", "a name and a short name",
     "The number of the printed form that is the name in full, and the "
     "number of the one that is the short name, 0 where there is none.",
     name_forms_reply),
    ("sentence_choice", "one of the sentences shown",
     "The number of the sentence that answers the question.",
     sentence_reply),
    ("names_a_place", "a place or not",
     "\"yes\" where the words name a place, else \"no\".", place_reply),
    ("same_names", "the names of one thing",
     "The names that are one thing, each group as a list of their "
     "numbers; an empty list where no two are.", same_names_reply),
)

PRESETS = (
    Preset(
        "publication_title", "Ask the publication's title first",
        "Before the list of works is used, the publication's title: where "
        "the DOI the corpus index holds finds its record in the catalogue, "
        "the record's title, which the catalogue step gives as the value; "
        "else one request for its DOI and one for its title over the title "
        "page and the pages the publisher, a repository or the download put "
        "in front of it, each answer a line and its words, checked as every "
        "value is, and the title of the record the DOI read finds before "
        "the title read. The first entry of the list of works is \"this "
        "publication: <title>\", \"this publication\" alone without one, "
        "and the step that asks the fields of the whole document does not "
        "ask a field this step gave. Example: \"this publication: Ratcheting "
        "ambition to limit warming to 1.5 °C\" where the first line of the "
        "first page was \"LETTER • OPEN ACCESS\". To change it: switch it "
        "off (the list then starts with \"this publication\" alone, and "
        "the fields are asked with the others); the inputs and the prompt "
        "`docfield` shape the questions.",
        "docfield",
        (i("field", "fact", "field"),
         i("example", "fact", "field_example"),
         i("title_page", "document", "title_page"),
         i("cover", "document", "cover")),
        "finds", {"to": "publication_title"},
        values={"example_at": "title_page"}, top=True,
        rules_as="docfield", decided="2026-12-14", spec="works"),
    Preset(
        "works", "Ask the works of each chunk",
        "For each chunk the model says which lines speak of another work, a "
        "study or plan that is presented, compared or cited, and which line "
        "shows that the remaining lines belong to this publication. Each "
        "named work is looked up in the document's list of works, and each "
        "new work is asked what the Spec lists for a work, nothing where it "
        "lists no question. Example: \"IEA (2021) Net Zero by 2050\" in a "
        "comparison table becomes a work, with its title, organisation and "
        "year where the Spec asks for them. To change it: the inputs, the "
        "follow-up questions and the answers in the wrong form; what is "
        "asked about a new work is set under the works in the Spec tab.",
        "work",
        (i("field", "works_field", "field"),
         i("headings", "chunk", "headings"),
         i("title_page", "document", "title_page"),
         i("passage", "chunk", "own_lines")),
        "works", {"to": "works"},
        top=True, decided="2026-11-09, 2026-11-12", spec="works"),
    Preset(
        "work_detail", "Ask a detail of a cited work",
        "A new work named in a chunk is asked at that chunk for each detail "
        "the Spec lists for a work, such as its title, its organisation or "
        "its year; a Spec that lists none asks nothing. "
        "Where the chunk names the work in short (\"(Prognos 2021)\", "
        "\"[12]\"), the answer may fetch the place that says it in full, "
        "such as the list of references. It stands after the step that asks "
        "the works; one asked where no such step stands is asked as its "
        "preset says. To change it: the inputs, what the model may ask to "
        "see (`fetches`, `fetch_rounds`) and the prompt `coord`.",
        "coord",
        (i("field", "detail_field", "field"),
         i("headings", "chunk", "headings"),
         i("title_page", "document", "title_page"),
         i("passage", "chunk", "own_lines"),
         i("work", "work", "always"),
         i("question", "question", "always")),
        "place", {"to": "work_detail"},
        values={"fetch": True}, attached=("work",),
        decided="2026-11-09, 2026-11-12", spec="works", rules_as="works"),
    Preset(
        "work_coordinate", "Ask a value's work",
        "Decides which work a value belongs to: where the value's line names "
        "a work, that is its work; otherwise the model chooses an entry of "
        "the document's list of works, and 0 means the work is not stated. It "
        "never searches the document. Example: a number in a row labelled "
        "\"IEA NZE\" belongs to that study, not to this publication. To "
        "change it: the inputs and the follow-up questions; the step needs "
        "the works in the Spec tab, and the prompt `coord` shapes the "
        "question.",
        "coord",
        VALUE_PLACE + (
            i("field", "field", "field"),
            i("question", "dimension", "question"),
            i("list", "options", "always")),
        "work_choice", {"to": "work_of_value"},
        needs=("coordinate",), decided="2026-11-09", spec="works"),
    Preset(
        "names", "Ask the list entry of a name",
        "Looks up a value that names a scenario in the document's list: the "
        "entry it is, or a new entry where the name is not on the list yet; "
        "the entry of words that name none keeps the value without an "
        "entry. The request says what the list "
        "holds, by the field whose values are such names and what it means. "
        "Words for several entries (\"all scenarios\") become one row per "
        "member where the field allows it. Example: \"NDC\" in a figure is "
        "the entry \"Nationally Determined Contributions\" named in chapter "
        "2; \"Asia\", the region of a value, names no scenario. To change it: "
        "the inputs, what the model may ask to see (`fetches`, "
        "`fetch_rounds`), and the keys `merged` and `takes_group` of the "
        "field in the Spec tab, which this step needs.",
        "names",
        (i("name", "words", "always"),
         i("lines", "find", "find_lines_if"),
         i("work", "work", "as_is"),
         i("holds", "holds", "as_is"),
         i("list", "options", "always")),
        "name", {"to": "value_name"},
        values={"fetch": True}, needs=("value",),
        decided="2026-11-08, 2026-11-12", spec="names"),
    # What is asked once a publication is read (`choices.py`): each a
    # request of its own for each thing it is asked of, standing after the
    # catalogue and before the writing.
    Preset(
        "name_forms", "Ask a scenario's name and short name",
        "Once the publication is read, each scenario it prints under "
        "several forms is asked once: the model sees the forms, each with "
        "the line it was first read in, and says which is the scenario's "
        "name in full and which its short name. The graph then writes the "
        "one as the name and the other as the short name. Example: of "
        "\"REF\" and \"Reference scenario (REF)\" the second is the name "
        "and the first the short name. A scenario printed under one form "
        "is not asked, and keeps that form as both. To change it: switch "
        "it off; the inputs and the prompt `name_forms` shape the "
        "question.",
        CHOOSE,
        (i("forms", "question", "question_part"),),
        "name_forms", {"to": "chosen"},
        group="end", top=True, rules_as=CHOOSE,
        settings=(fields_setting(FIELDS["name_forms"]), RUN_ORDER),
        prompt="extraction/name_forms", decided="2026-11-25, 2026-11-27",
        spec="names"),
    Preset(
        "description", "Ask which sentence describes a scenario",
        "Once the publication is read, each scenario more than one sentence "
        "was read for as its description is asked once: the model sees the "
        "sentences and chooses the one that says what the scenario assumes. "
        "The graph writes that sentence as the scenario's abstract; without "
        "this step it takes the sentence most places print, then the "
        "longer one. Example: \"The scenario assumes that current policies "
        "stay in force\" is chosen over a sentence that reports a result "
        "of the scenario. To change it: switch it off, or take `chosen` out "
        "of the rule `pick_one_order` in the Graph tab; the inputs and the "
        "prompt `description` shape the question.",
        CHOOSE,
        (i("scenario", "question", "question_part"),
         i("sentences", "question", "question_part")),
        "sentence_choice", {"to": "chosen"},
        group="end", top=True, rules_as=CHOOSE,
        settings=(fields_setting(FIELDS["description"]), RUN_ORDER),
        prompt="extraction/description", decided="2026-11-25, 2026-11-27"),
    Preset(
        "region_place", "Ask whether a region outside the list names a place",
        "Once the publication is read, each wording that was read as a "
        "region the list does not carry is asked once: the model sees the "
        "words and the line they stand in and says whether they name a "
        "place. Only words that name a place become a study region of "
        "their own in the graph (rule `region_outside_list` in the Graph "
        "tab). Example: \"Tibet\" names a place, \"industrialized "
        "countries\" does not. To change it: switch it off and set that "
        "rule to always; the inputs and the prompt `region_place` shape the "
        "question.",
        CHOOSE,
        (i("words", "question", "question_part"),
         i("line", "question", "question_part")),
        "names_a_place", {"to": "chosen"},
        group="end", top=True, rules_as=CHOOSE,
        settings=(fields_setting(FIELDS["region_place"]), RUN_ORDER),
        prompt="extraction/region_place", decided="2026-11-25, 2026-11-27"),
    Preset(
        "same_names", "Ask which names are one organisation",
        "Once the publication is read and looked up in the catalogue, the "
        "names of its organisations are asked once, and so are the names of "
        "its funders: the model sees every name, each with the line it was "
        "read in, the catalogue's institutions among them, and says which "
        "names are one organisation. The graph writes one node for them, "
        "under the catalogue's name where the catalogue knows it, else "
        "under the first name read. Example: \"IIASA\" and "
        "\"International Institute for Applied Systems Analysis\" are one "
        "organisation. To change it: switch it off; the inputs and the "
        "prompt `same_names` shape the question.",
        CHOOSE,
        (i("field", "question", "question_part"),
         i("names", "question", "question_part")),
        "same_names", {"to": "chosen"},
        group="end", top=True, rules_as=CHOOSE,
        settings=(fields_setting(FIELDS["same_names"]), RUN_ORDER),
        prompt="extraction/same_names", decided="2026-11-25, 2026-11-27"),
)
