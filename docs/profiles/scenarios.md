# The scenarios profile

## The scenario literature corpus

The scenarios profile targets a different corpus than the kwp profile: not
municipal heat plans but publications on climate and energy scenarios,
staged from a crawl over a list of publications, each entry's PDF placed by
hand (`profiles/scenarios/source.py`'s module docstring). Nothing is taken
from outside the papers about the scenarios a publication documents: what a
publication says about its scenarios is read from the publication alone.
`profiles/scenarios/profile.py` sets `document_noun` to `publication`
and two catalog facets a reader can filter by: publication year and venue.
It declares no language:
the language of a request and of an answer is that of the profile's
prompts and sentence files, which is English throughout, as are the
publications. `extraction_spec.json`'s `parameter_question` and every
parameter's label and description are English sentences, the spellings of
its closed lists are the ontology's English alternative labels
(`ALT_LABEL_LANGUAGE = "en"`), and the spec's `_comment` states
that `out:not_in_list`'s meaning is worded in the language of its prompts.
The labels are English because
the model copies a label it is offered as the document's wording, and a
German label never stands in an English quote.

The corpus's own schema carries this identity in one table, applied by
`profiles/scenarios/schema.sql` after the core schema. `DocumentMeta` holds
one row per document with `doi`, `title`, `year`, `venue` and `is_oa`,
filled from the crawl rather than from this profile's own extraction; the
graph stage's cross-check against these columns is covered below.

Trust is graded per document as in kwp: a document whose
`page_text_transcribed` in the database is above zero had pages a model
read because the PDF had no text there, and every value of it gets the
reason `page_transcribed` and at best level B
(`trust.transcribed_documents`, read once per serialization by
the graph writer, `docpipe/extraction/graph.py`). A database without the column, or a document
whose pages nobody looked at, has none. The graph stage's
account of scenario-scope tuples that could not be attached to any scenario
is at [../stages/graph.md](../stages/graph.md).

## What the profile contributes to each stage

Every attribute below is one seam `docpipe/` or a script asks a profile
for by name, described in general on [profiles](../profiles.md); this
table gives this profile's own answer.

Among the rules of its own `rules.json`, the profile switches on `context_sentence`
(the sentence of context before each table and figure in the index, see
[chunking](../stages/chunking.md)); the core's default is off.

| Stage | Module | Attribute | Contributes |
|---|---|---|---|
| File processing | `source.py`, `schema.sql`, `store.py` | `SOURCE`, `DocumentMeta` | the crawl as a `Source`, and the profile's table and upsert helper |
| Layout detection | `rules.json` | the rule `column_layout` | `"auto"`, a two-column journal or report page read column by column |
| Structure assembly | `rules.json` (the stage rules) | `hyphen_exceptions`, `caption_max_words`, `caption_opener_patterns`, `heading_excluded_prefixes`, `directory_figure_words`, `directory_title_words`, `bibliography_title_words`, `front_section_title`, `part_section_title` | English hyphenation, caption length, what opens a caption (a word, a number and a colon), heading and bibliography rules; `directory_title_words` is the same four words as the other profiles ("inhalt", "verzeichnis", "contents", "directory"), so no verdict moved |
| Preprocessing, refinement, visuals | `prompts/preprocessing`, `prompts/refinement`, `prompts/visuals` | 1, 3 and 6 prompt ids of its own | page transcription, English artefact repair, table and figure captioning; `visuals/caption_keep` is the built-in profile's, inherited byte for byte |
| Refinement, visuals, page transcription, the answer app | `prompts/reading/phrases.json` | thirteen sentences | the thirteen sentences these stages and the chat say to the model when its reply was not the one JSON object (`reading.REQUIRED`), in English, the language of the prompts of the first three; `prompts/extraction/phrases.json` is another file, the harvest's own |
| The picker (app) | `catalog.py`, `profile.py` | `CATALOG`, `facets` | publication labels and names (a name opens each line of the values index) and two filters |
| Extraction | `extraction.py`, `choices.py`, `prompts/extraction/*.md`, `prompts/extraction/phrases.json` | `SPEC_PATH`, `document_axes`, `document_context`, `PROMPT_CHECKS`, `shapes_files`, `ALT_LABEL_LANGUAGE`, `CONTRACT_LANGUAGE`, `QUESTIONS` (of `choices.py`), 19 prompt ids | the spec (18 parameters, four of them the bundle's tags; its `plan_fields` block holds what a publication settles for all its values, its `works` block the field that finds other works, and the key `beside` of `scenario_region` the entries the region list always has), the per-document region list (the regions a publication names), the sentences the stage writes to the model outside its prompts (39 in the file, the other 12 of the 51 the built-in profile's), the language (`"en"`) of the core's templates its parts files are put together with, the four questions asked once a publication is read (below), and the harvest's own questions |
| The graph | `graph.json`, `kg.py`, `oekg_api.py` | the drawing (`map`), `BRICKS`, `context`, `make_study_reader`, `dry_run` | OEKG Turtle (written by the core's program from the drawing), the trust wording, and a dry run of the platform's scenario-bundle API (below) |
| The answer app | `prompts/inference/*.md`, `prompts/inference/phrases.json` | 33 sentences, 11 prompt ids of its own | the English chat wording and the answer loop's own prompts (the words of the app's pages are the built-in profile's `prompts/chat/phrases.json`, which it inherits); the twelfth, `json_format`, is the built-in profile's, inherited byte for byte, so the text, its hash and the request are what the copy gave |

A run harvests a publication piece by piece (owner decisions 2026-11-04,
2026-11-08, see [extraction](../stages/extraction.md)): the spec's
`coordinates.order` names three coordinates, `work`, `year_kind` and `scenario`, and
English prompts serve it. The publication is cut into pieces of at most `piece_lines`
numbered lines (a number of the flow, which the profile inherits from the default), its figures are written once per run into a caption and numbers
(`extraction/transcribe`: the caption holds the title, one line for each axis with its scale, one for each legend entry and one for each other printed text, the numbers hold values of the data only; owner decision 2026-12-14, since in 53 of 162 figures of six publications of m9 legend names or the numbers along an axis stood under the numbers, where a field that reads names does not look), and every piece is read for every parameter, the
publication's own fields (title, authors, date) and its study or its own
scenarios included, in the order a reranker gives the pieces for each
parameter. `extraction/find` asks for all values of a parameter in a piece as
addresses and words, what the publication states for itself and not what it
attributes to other works unless the field asks for them;
`extraction/docfield` asks the fields a publication has once, the thirteen spec
parameters marked `once_per_document` (title, authors, date, DOI, abstract, the
study's organisation, funder, project name and acronym, and the four study fields:
descriptor, sector division, sector and technology), once per publication
with its title page and the best pieces of a budget (`search_pieces`, `listed_field_factor`
times that for a field with a list); and `extraction/coord` answers for each
value, in a request of its own and with no history, each coordinate: the work it
belongs to, the kind of year where it is one, and the scenario it refers to by
the name the publication prints, each as the address of the line that says it and
its words. What does not hold is asked again, as often as the flow says, in a request of its own
(`extraction/follow`, owner decision 2026-11-08). The value of `scenario_label`
and the `scenario` axis are `merged: "scenario"` in the spec (owner decisions
2026-11-06, see [extraction](../stages/extraction.md)): a scenario is read as
free text, the name as the publication prints it, and a value the publication
states for several scenarios is one row per name. Where the words name a group
without naming its scenarios, such as a study with several scenarios or all of
them, the `names` request answers the numbers of the scenarios of the
publication's list they stand for (below), and each is a row holding the words
under the entry "several scenarios" beside the names, with its scenario under
`scenario_means` (owner decision 2026-11-08, replacing that of 2026-11-07, by
which such a value went to no search, made no row per scenario and reached no
scenario of the graph). The reason of the first decision stays: on one paper 120
of 301 values ended "unstated", the publication's word that it does not say, and
each of 25 of them, drawn at random, was stated for such a group, while the
search walked the whole publication for each and found no single scenario (at
least 900 requests, 11.3 M prompt tokens). A field takes the members of a group
unless its spec says `"takes_group": false`, as `scenario_abstract` does. A
value is what its field asks for and never the answer of a coordinate, so a
scenario's description is what the publication says the scenario assumes, not the
scenario's name (owner decision 2026-11-04), and an author value is one author's
name: a person, or the institution where the publication names no person.
`extraction/search` looks for a coordinate the value's own place does not state,
first in the pieces beside the value's and then in the budget of pieces
(`search_pieces`, a number of the flow) a search finds for a sentence as the publication would print the answer, which
`extraction/phrase` writes in a request of its own; it ends `unstated` only after
every piece of the publication was shown, and `exhausted` where the budget ends
first. A find quoted from another passage than the value's own is checked first by
`extraction/check`, which asks whether the line is about this value (owner
decision 2026-11-07). No field of this profile holds numbers, so a table is read
by `find` and `coord` too, as a table is in every profile, and a field with a list
is asked with its list in the `find` and `docfield` requests and the reply names
the entry's number, or `""` with its wording in `value_raw`; a find that names a
group is asked in a list request of its own (`extraction/list`).

The profile has no number coordinates (no unit, `what`, `qualifier` and no
conversion), so a value is asked three coordinates at most. As in kwp (see
[extraction](../stages/extraction.md)), the spec's `plan_fields` block names what a publication
settles for all its values (the key `settings` only, no years), asked once per
publication as a field a document has once, and every request about a value shows
it under `F`; a value only a figure's image shows is read from the lines the
figure was written into (caption and numbers), trust level C. The spec's `works` block names the field that finds the
works a publication presents, compares or cites beside itself (below).

The search that orders a publication's pieces for a parameter ranks with a
sentence the model writes for this publication from the parameter and the
publication's title as the corpus index holds it (`document_context`,
`DocumentMeta.title`), for every parameter (owner decision 2026-11-09).
The abstract was left out in 132 of 164 publications and the date in 60
when they were only asked among all the other rows. Without a title the graph writer writes no
node for a publication: 17 of the 164 publications of the run of 2026-10-22
had none, 14 of them because refinement had dropped the title before the
harvest (a heading with no body, or the heading of a section the model
removed; see [refinement](../stages/refinement.md)), and one because the
model left it out of a crowded request.

Two of the 14 extraction prompts, `review` and `example`, are parts files (see
[profiles](../profiles.md), The extraction prompts): each names its template of
the core in its front matter, and `CONTRACT_LANGUAGE = "en"` in
`profiles/scenarios/extraction.py` says that the templates are the English ones.
What scenarios writes itself is its role (scientific publications on climate and
energy scenarios), its examples and the sentences about its own sources. It words
two blocks of the review prompt itself, where the template's sentence fits it
less well: `row_note` is its own note on the first reading and `field_unit` its
unit bullet. It leaves out `field_raw` of the review prompt, which it never had a
sentence for; the example prompt leaves out and words nothing. `python
scripts/render_prompts.py --what-if` shows each block it leaves out put back (see
[Running the pipeline](../running.md)).

The descriptions of the thirteen once-per-document fields of
`extraction_spec.json` are the plain OEO definitions ("An author is an agent that
creates or has created written work: whoever wrote this publication."), with no
rules of the profile's own; whether a value is this publication's or a cited work's
is the question of the coordinate `work` and of the prompt. Their examples show a
line as a publication prints it and its clean values, with invented names ("Jane
Q. Doe1,*, John Smith2 and Maria Garcia-Lopez1" gives three authors; an institute
and a university printed in one line are two entries). The `document_fields` step
shows that example as a part of its own beside the field (`example`, rule
`field_example`, owner decision 2026-11-24; kwp leaves it off on purpose), and
only such a request is told what it is. Since 2026-12-14 the request that
writes a field's search sentence shows it too (the input `example` of the preset
`sentences`, the rule on at the profile's step `sentences`, `flow.json`); it is
read with that step's values whichever step asks the sentence, so the sentence
of a field of the whole document shows it as well. Its prompt `extraction/phrase` asks for a line as the
publication itself prints such a value, a row of names for the authors, a
sentence of the results for a region, and never for a sentence about the
publication or for its title: in six publications of the harvest m9 the sentences
read "The author of the publication <title> is John Doe.", 1,494 of 1,657 held
the publication's whole title, 34 the prompt's own example, and of the 1,274
written after a search without a find 680 were a sentence that had been searched
with before.

The `find` and `docfield` prompts hold a value's words to the piece that carries
it, a clause, a list entry, one table cell, not the whole paragraph: an author
list gives one entry per name, and a title's words are the title itself. Quoting
the whole block for every author used to make the reply to a crowded title page
grow past the token limit and lose the title, authors, DOI and date together.

## Per-document choice lists: dynamic axes and dynamic values

A spec parameter or axis is ordinarily a fixed, corpus-wide list: every
document is offered the same vocabulary. `docpipe/extraction/spec.py`
defines a second kind for a list that is real but not corpus-wide, on two
levels. `Axis.dynamic` marks one coordinate of a parameter as filled in
per document rather than written in the spec (`spec.py`, the `Axis`
dataclass); `Parameter.vocabulary_dynamic` marks a parameter's own value
the same way, and `_validate_parameter` refuses a spec that gives a
category parameter both a fixed vocabulary and `vocabulary_dynamic` at
once, or gives `vocabulary_dynamic` to a parameter that is not a category
at all (`spec.py`, `_validate_parameter`). Either way, the vocabulary key
stays out of `extraction_spec.json` and a profile hook fills it in before
the harvest runs; where no hook fills it, the coordinate degrades to a
plain wording, the glossary's definition of a dynamic list.

This profile uses the second mechanism once: `scenario_region`'s value is
`vocabulary_dynamic` (`extraction_spec.json`, the `scenario_region`
parameter), picking from a narrowed slice of the OEKG's 249 study regions.
A scenario is not a list at all, apart from two entries beside the names: the
`scenario` axis lists `out:status_quo` under `"beside"` (label "status quo",
spelling "historical"), a value of a past or the current year,
measured, observed or balanced, which belongs to no scenario, as KWP's closed
list has "Bestand", and `out:several` (label "several scenarios", spelling "all
scenarios"), a value stated for several scenarios that the text shown does not
name one by one, which goes to each scenario of the publication's list that the
`names` request finds these words stand for, and to none where it finds none
(owner decisions 2026-11-07 and 2026-11-08, `addressed.SEVERAL`); the `names`
request shows them with what each means (`Axis.beside`, see
[extraction](../stages/extraction.md)). The value of `scenario_label` and the
`scenario` axis of the other four parameters (`scenario_type`,
`scenario_abstract`, `scenario_region`, `scenario_year`, together
the fields of the box `scenario` of the drawing) are free text marked `merged: "scenario"`,
the name as the publication prints it, with its quote. `Axis.merged` and
`Parameter.merged` are allowed on a free-text axis or a free-text value
only (`spec.py`, `_validate_parameter` and the axis parser refuse them
anywhere else), and which
entry of the publication's list of scenarios a name is, is asked while the
publication is read, by `addressed.Reader.name_of` (below).

Two coordinates say whether a value is a value of its field at all (spec key
`"keep"`, owner decisions 2026-11-07, see [extraction](../stages/extraction.md)):
`year_kind` of `scenario_year`, "scenario year" with the OEO definition of
scenario year and scenario horizon or "other year", and `work` of the
thirteen `publication_*` and `study_*` fields, "this publication" or "another
work" the publication presents, compares, reviews or cites. Each is asked
first and backed by the words of its quote. A value read with the other entry
is asked nothing further, and stays out of the graph, as does one whose entry
stayed open (the document's condition `kept_coordinates`). A row the catalogue fills (`completion.row_of`) is a
copy of the row it was found with, except its work: the record was found by this
publication's own DOI or title, so the work is this publication, decided by rule
(state `derived`), which counts like one read.

The list for one document is computed once, before the harvest starts,
by `profiles/scenarios/extraction.py`'s `document_axes(conn, document_id)`,
which returns a dict keyed `scenario_region`. `document_regions`
reads the 249 entries of `regions.json` and keeps only the ones whose
label is mentioned somewhere in this document's own text, and does the
same with the groups of countries in `region_aggregates.json`. A model's own region ("Other Asia",
"OAS" of REMIND) is offered where the document names the model with its
capitals ("REMIND", not "remind") and the region (`_named`). Two offered
groups never share a label (`_one_meaning`): the region of the paper's
model keeps it, and where no such region or two of them carry it, no group
does, so one answer never names two groups. The world, `aggregate:World`,
is always offered. Every entry comes with the ways a paper writes its labels
(`spellings`): "&" and "and" stand for each other ("Middle East and North
Africa" for the World Bank's "Middle East & North Africa"), and a group's
code and name joined as a paper joins them ("LAM (Latin America)", "Latin
America (LAM)", "LAM - Latin America") name the group; a country's labels
are not joined. So the remap maps such a wording too, and the harvest's check
of a wording against the option it names takes it.

`_document_text` concatenates every row of `Sections.content`,
`Tables.markdown`, `Tables.caption`, `Images.description` and
`Images.caption` for the document (`_document_text`, `extraction.py`), so a
country named only in a figure's caption is still quotable. Matching runs
on word boundaries and is casefolded, except for an all-caps label of
four letters or fewer, matched case-sensitively instead: a bare "US" or
"UK" casefolded onto ordinary English prose (the pronoun "us", the
country name "Ukraine") would otherwise be offered as a valid country on
every document of this English-language corpus (`_acronym`, `_mentioned`,
`extraction.py`). The same widening accepts one failure
mode in place of the other: a paper that spells a country only as an
adjective ("Chilean") no longer offers that country as a choice, and the
model falls back to an `out:` sentinel, a visible, counted outcome rather
than a wrong class chosen silently.

The list is never left empty. `document_axes` appends the profile's
`out:` entries to it unconditionally, so a publication naming no
country its own text narrows the region list to still gets a complete list; otherwise the field reverts to open text, exactly
what a closed list exists to avoid (`extraction.py`).

The copy of the spec this list fills in goes with every batch of the
document, so the value request, the field requests, the reading and their
checks offer and hold an answer to the same list the search used. `--review` and
`--recheck` read a harvest file against its own document's list, and leave
alone, stamp included, a document whose list cannot be closed.

The fixed kind carries the rest of the list-valued fields: `scenario_type`,
and the four tags the OEKG shapes demand of every bundle,
`study_descriptor` (`OEO_00390071`), `study_sector_division`
(`OEO_00390079`), `study_sector` (`OEO_00020439`) and
`study_technology` (`OEO_00020438`). The sector division is the scheme the
sectors follow (the CRF of the IPCC guidelines, NACE, an energy balance),
and its description says that a sector is never one: in the run that last
asked it, 531 of its 535 answers were a sector. Each tag is a `category`
parameter without axes whose
vocabulary is the shapes' own `sh:in` list for its path, 31, 17, 153 and
43 entries with the OEO label, spellings and definition of each, plus an
`out:not_in_list` entry. The model picks an entry and quotes the passage,
exactly as for `scenario_type`. The lists are written into
`extraction_spec.json` once, not drawn per document, so they can fall
behind the shapes, which `list_problems` (below) reports.

## The out: sentinels

An `out:` sentinel is a vocabulary entry offered like any real class, but
one whose identifier begins with the literal prefix `out:` and names a
deliberate non-class answer, not a reading the graph can hold. The
prefix is one definition, `NOT_IN_GRAPH = "out:"` in
`docpipe/extraction/graphkit.py`, which the bricks and presets of both profiles and the
provenance writer import, so the writer has nothing to keep in step with
another copy; `bricks.in_graph()` is the
one guard every later mint, link and type decision runs through, and it refuses
whatever starts with it.

One family of sentinel exists, plus the last entry of each fixed
vocabulary, which behaves the same way. A scenario has none: it is read as
the name the publication prints, so there is no list for it to fall outside.
The key `beside` of the parameter `scenario_region` in the spec offers `out:multiregion` (a named grouping,
such as a trade bloc, that neither the countries nor the groups carry) and
`out:other` (a spatial statement fitting neither). The run appends them after the regions a
document names (`runner.fill_dynamic_axes`), so the list exists also where a
document names none. The world and the
groups of countries are entries of the list (`region_aggregates.json`),
since the OEKG's own region list holds only individual countries and a
scenario is global far more often than national.
Finally, the fixed vocabularies are corpus-wide rather than per-document,
but carry the same idea as their last entry, `out:not_in_list`. In
`scenario_type` it is the eighteenth: the passage names a kind of
scenario that none of the other seventeen OEO classes covers, a finding
distinct from the passage naming no kind at all, for which the
vocabulary offers the generic `scenario` class instead. A value of the field
is the words that say what kind of scenario it is; a scenario's name is one
only where its own words say the kind (the field's `brief`, owner decision
2026-12-14: in m9 the words read were the scenario's own name in 9,766 of
13,308 rows, 6,597 of them with no class but `scenario`)
(`extraction_spec.json`, the `scenario_type` parameter; confirmed as 17
real classes plus this one sentinel by). Each of the
four bundle tags ends the same way, worded for its own list: a topic,
sector division, sector or technology the text names that no entry
covers.

`extraction.py`'s module docstring states the design reasoning directly: a
closed list with no way to decline an answer does not stop a model from
answering, it stops it from answering correctly, since the reply that
comes back is the nearest entry that is not quite right. Before these
sentinels existed, an empty field already read as unmapped, conflating
three things: nothing in the passage fit, the model never looked, or the
reply was cut short. A chosen `out:` entry states exactly one of those,
and the harvest counts it. The harvest renders a choice list as a short
answer token followed by its longer explanation, and the prompt asks for
the token copied character for character, so every sentinel's first
label is short and retypable, its longer gloss placed as an alternate
spelling rather than first (`extraction.py`).

Once chosen, a sentinel is refused a place in the graph outright.
`in_graph()` ensures an `out:` value never becomes a
class, an IRI or a link; only the document's own wording, carried
separately as `value_raw`, stands in for it, since the sentinel's own
label describes why nothing fit, not what the document states. Every chosen sentinel, together with every
`scenario_region`, `scenario_type` or bundle tag row
that resolved no `value_uri`, is counted once, logged per document and never
written as a triple.

## Names: which names are one scenario

A publication calls one scenario by several names ("the Zero Carbon
scenario" in a sentence, "LCEO Zero Carbon" in a table, an abbreviation in a
figure), and one name can stand for several ("the EC LTS scenarios"). The
reading takes each as printed (`merged`, above) and asks what it means while the
publication is read (`addressed.Names`, `addressed.Reader.name_of`, prompt
`extraction/names`, owner decisions 2026-11-08; trace event `names_ask`). The
publication keeps a list of its scenarios built piece by piece, and a list of the
works it presents beside itself whose first entry is the publication; an entry
belongs to the work its value was read for. A name is asked against the list so far: the
request shows the name, the lines it stands in, its work and the list (each entry
with the line it was first read in, the rule `names_list_lines`), and answers
the number of an entry, always (owner decision 2026-12-14). After the names the
list shows two fixed entries, each with what it means (`addressed.fixed_entries`,
the phrases `name_new` and `name_none`): one for a name the list does not hold
yet, which makes a new entry, and one for words that name nothing of the list's
kind (a source note, a year, a number, a sentence): no entry is
made, the row stays read with an empty `scenario_means` or `value_means` and the
graph makes no scenario of it (the preset `scenario_names` in `kg.py`, owner decision
2026-11-09). 0 and the word "new" are no numbers of the list and are asked again:
in the harvest m9 a name read against a list that held other names was answered
0 in 62 of 96 requests of six publications, since 0 is "no entry fits" in every
other list request. The words another value gives for its scenario (the scenario
of a year, a region, a description, a type) become no new entry (rule
`names_new_from_coordinates`, off): their list shows no entry for a new name, and
its entry for none says that the words name none of the entries; 1,200 of the
2,185 scenarios of m9 were entries made that way, most of them sentences or words
for several scenarios. A new name whose work stayed open is an entry of no work. A name called new is
asked once more where the list has grown meanwhile (`names_new_asked_again`). The entries
beside the names (`out:status_quo`, `out:several`) stand first with what each
means. A name is an entry where both name the same thing, a short and a long form
of one scenario, the same work cited twice; the same name in another work is
another entry, and nothing is merged by its spelling. Each name is asked once per
document, work and wording, and the values whose own names build the list are asked
first. This replaces the naming step of before 2026-11-08, which asked once the
publication was folded, in two steps (a request over all names and one per name
against its nearest by embedding): a probe on one paper had asked each of 240 names
against all 240, 4.4 M input tokens growing with the square of the names, and an
answer that listed the name itself plus its spellings was read as "stands for
several scenarios", so that about 210 of 1,406 rows with a read scenario sat on a
wrong one.

Where the field takes groups (the default) the words of several scenarios give the
numbers of every scenario they stand for, and each is a row of its own. An
answer that is one of the entries beside the names alone keeps that entry and no
scenario. A number that is none of the list is asked again (`name_not_listed`).
Each row keeps the name it was read as and gets the entries of the list it means
under `<coordinate>_means` (`scenario_means`), or `value_means` for its own value
(`scenario_label`). The harvest schema declares `_means` only for merged slots, and
the keys join the evidence and slot key lists that carry a coordinate with the row
(`runner._EVIDENCE`, `topup.SLOT_KEYS`, and the keys `verify` drops with an
unbacked coordinate). A top-up pass does not run the names again, as it does not
run the compute step again. A short name is marked by the step `name_forms`
below (`value_short`), not by the names request.

## The title before the list of works

Before the list of works is used, the step `publication_title` says what the
publication is called (owner decision 2026-12-14): the title of its record in the
catalogue where the DOI the corpus index holds finds one, else its DOI and then
its title read on the title page and on the pages put in front of it (`Covers`,
which stage 4 sets aside), each a value of its field, checked as every value is;
the title of the record a DOI read finds goes first. The first entry of the list
of works is "this publication: <title>", "this publication" alone without one.
The step that asks the fields of the whole document does not ask a field this
step gave.

## Works beside the publication

A publication presents, compares, reviews or cites other works, and a value may be
about one of them. Before any value is read, `extraction/work` asks every piece once
which shown lines name another work whose results the lines of the piece state
(`found`) and which line shows that the rest are this publication's own (`own`, an
address or 0); the `works` block of the spec names the field and the details of a
work. A single scenario, a country or a region is no work, and neither are words
that name no particular work; a scenario of another study belongs to that study
(`works.means` and the prompt, which until then counted a "model run" as a work).
Owner decision 2026-12-14: in six publications of m9 the works named were, beside
real references, scenario names ("Symphony 1.5C" in 19 pieces of the publication
that presents it), countries and words such as "several studies", and a value on
such a line belongs to another work, so that the graph, which writes a scenario
only where a name of this publication's own names it, lost it. Each name is asked against the list of works with the `names` request.
A new work can then be asked at its own line for what the spec lists under
`works.fields`, a question per field, side by side, one `coord` request each
(owner decisions 2026-11-08, h, and 2026-11-09); the request shows the field as
this publication has it, and its prompt says the detail is asked of the work.
The profile lists none since 2026-12-14 (owner decision, "Abschalten"): the
title, organisation, year and short name of each new work were 1,072 of the
20,440 requests of six publications of m9 for 268 works, the graph takes none of
them, and the lists of references, which stage 4 writes as entries with their
fields, stay in the database to be read by code. Values asked that way are
values of that work, with `work` "another work" and the work's name under
`work_means`; the harvest keeps them, the graph does not (the document's
condition `kept_coordinates`, since the `work` coordinate keeps this publication
only). A value's own work: a find whose lines
cover the value's line gives that work (a find in a heading, a table's title or
head or a figure's caption covers the whole piece), else the `own` line gives this
publication, else the value asks its work as a choice from the list of works in a
`coord` request (reply entry and address; the line is what shows the work and is
its wording, owner decision 2026-12-14: asked for words, 278 of 427 answers of
six publications gave the value's own); 0, or an entry without a line,
leaves it `unstated`, and a work is never searched. Only the 13 publication and
study fields and the scenario name have a `work` coordinate.

The step that asks the works of the pieces runs where the whole document is read.
A pass that reads only part of it (the passages nobody read, the places an earlier
harvest found) or asks a coordinate again skips it; there the first value that
asks its work has the works of the pieces asked as that step asks them, once per
document and without the details of new works, on threads of their own, since the
values waiting for them hold the run's threads (`works_for_pass`, owner decision
2026-11-13). Where the drawing's step is off, nothing is asked.

## What is asked once a publication is read

Four steps of the flow choose among what the rows hold (owner decisions
2026-11-25; the kind `choose`, see [extraction](../stages/extraction.md); questions
in `profiles/scenarios/choices.py`, prompts `extraction/name_forms`, `description`,
`region_place` and `same_names`). They follow the catalogue in the order
`name_forms`, `description`, `region_place`, `same_names`, and an answer only marks
rows. Each step has two settings (owner request 2026-11-27): `fields`, the fields
of the Spec whose values it reads, by their names separated by commas (default
`FIELDS` of `choices.py`: the scenario's name for `name_forms`, the abstract for
`description`, the region for `region_place`, the named organisations and funders
for `same_names`), and `questions_run`, whether its questions are asked side by
side (the default) or one after the other:

- `name_forms`: one request per scenario read under at least two distinct printed
  forms ("Reference scenario", "REF"); the model says which form is the name and which
  the short name (0 for none): `value_long` and `value_short` on the rows of
  `scenario_label`.
- `description`: one request per scenario with at least two distinct sentences read
  as its description; the model chooses the one that says what the scenario assumes:
  `value_chosen`, the scenarios the row was chosen for.
- `region_place`: one request per distinct wording read as a region outside the
  list; whether the words name a place ("Sub-Saharan Africa": yes; "developing
  countries": no): `value_place` on every row of the wording.
- `same_names`: one request for the organisations and one for the funders of a
  document, where at least two distinct names were read; the catalogue's names
  stand first, each read name with its line; the model answers groups of numbers
  that name one: `value_same`, the name the group goes by (the catalogue's where one
  of the group is the catalogue's, else the first read).

## The graph: one report, one bundle, a factsheet per scenario

The target is OEKG, on the Open Energy Platform, written from the drawing in
`profiles/scenarios/graph.json` (`map`) by the core's program
(`docpipe/extraction/graph.py`) through `docpipe/extraction/serialize.py`;
`profiles/scenarios/kg.py` holds the presets only this graph needs, written out as blocks in `graph.json` (scenario
names, long name, short name, region, known name, the link of the publication, the
cross-check against the crawl); the
walk shared by both profiles, and the ontology audit that checks a spec
against a pinned snapshot separately from any serialize run, are documented
at [../stages/graph.md](../stages/graph.md), and the harvest fields the
drawing reads are published field by field at
[../contract/scenarios.md](../contract/scenarios.md). This profile's own
half of that audit, `profiles/scenarios/vocabulary.py`, pins 280 ontology
identifiers named in the spec, plus the 249 OEKG study regions, against
the OEO release of its last refresh (2.15.0 since 2026-12-14).
`python -m profiles.scenarios.vocabulary --refresh` pulls the OEO
closure, the live study regions and the groups of countries (the R5, R9 and R10
regions and each model's own regions, with the
codes the model's mapping gives them, from IAMconsortium/common-definitions;
the UN's M49 regions from the SDG API; the World Bank's groups of economies,
the European Union and the OECD among them, from its classification
`CLASS.xlsx`, the two also named "EU" and "OECD" as a paper writes them
(the rule `short_forms` of `rules.json`); and EU28, the World Bank's Union and the United Kingdom, the
one group no source lists, owner decisions 2026-11-04) and the English short
name each region has in the OMG's LCC (`lcc`, its ISO 3166-1 file), rewrites
`vocabulary.json`, `regions.json`, `region_aggregates.json` and
`region_names.json`, and runs the same check `--check` alone runs against
the checked-in snapshot; `region_aliases.json` keeps the hand-written
spellings a document uses that the OEKG's own labels do not, merged in
ahead of the live ones by `merge_regions` (`vocabulary.py`; [../stages/graph.md](../stages/graph.md)),
which leaves out a region of the OEKG that this graph wrote itself in an
earlier harvest (`vocabulary.own_region`; the refresh records their number as
`own_left_out` for `regions` and prints it, owner decision 2026-11-25). `aggregates` places each
member of a group on an OEKG region by one of its labels, or by a label
with the same words in another order. Accents do not count and the sources'
abbreviations are written out ("St. Lucia", "Lao PDR", the rule `name_abbreviations` of `rules.json`); a
name with a comma whose whole words find no label is placed by the words
before the comma where exactly one region's labels hold them all ("Egypt,
Arab Rep.", "Hong Kong SAR, China"), while "Congo, Dem. Rep." is placed by
its whole words, since two regions hold "Congo". A member no label places, a group
label that is a country's and a label two groups share are counted and
printed, never guessed. A model's region needs its labels to be its own
only among the models of one name ("REMIND" and "REMIND-MAgPIE" are one),
since a paper is offered them only where it names the model; every version
of a model defines its regions again, and the newest one is kept.

Every IRI is minted under the graph rule `base` of
`profiles/scenarios/graph.json` (`https://openenergyplatform.org/ontology/oekg/`);
the setting `OEKG_ID_BASE` wins over the file, applied in `graphfile.load`
(`Rule.env`, `docpipe/rules.py`).
A box's `address` derives the local part as a UUIDv5 over a
normalised identifying name, never a random UUIDv4, so two serialize
runs over one document mint byte-identical IRIs (`Document.mint`). Where each class of
node lives was read directly off the running OEKG graph over its SPARQL
endpoint, 13,700 triples at the time it was checked: a study report sits under `publication/`, a scenario factsheet
under `scenario/`, a study region under `region/`, and a scenario
bundle, an author, an organisation and a funder directly under the base
with no path segment at all (the `folder` of each box's `address`).

One document mints exactly one study report and one scenario bundle, and
one bundle belongs to one publication. The report's and the bundle's IRI both
come from the DOI where one is read, else from the resolved title, and the report is written only where the title is read (`needs`; owner decision 2026-11-14). A factsheet's IRI comes from the same key (the document fact `publication`) and the scenario's name. The scenario box is `required`: a publication with no scenario writes nothing ("no scenario -- nothing written"), as does any required box of names without a node. A node carries
a has-uuid triple where its box says `uuid`: today the report and the
factsheet, not the bundle, whose `StudyShape` names none.

## Written to the shapes

The graph file does not carry the OEKG shapes a second time. The check of the
drawing (`graph.check`) holds every arrow to them through `kg.has_property`,
which reads them (`docpipe/extraction/shapemodel.py`) from the file the last
`vocabulary --refresh` pulled (`oekg_shapes` in the profile's `sources.json`,
at the head of `production`): an arrow whose property the shapes do not give
the class of its box is a problem, and so is a shapes file that no longer has
the path of an arrow. Where there are no shapes from a refresh nothing is held
to them and the check says nothing. Read off the shapes are which per-document
fields occur at most once (an arrow's `single`, settled by `pick: one_reading`
below), which must occur (a required property, red in the Graph tab until an
arrow leads to it, and named per document in the log), which nodes get a uuid,
and the class at the end of the author, organisation and funder edges. The
same shapes then validate the written graph (`<ttl>.shacl.txt`,
`<ttl>.shacl.json`), and `docpipe.extraction.gate` writes the graph of the
existing harvest before a job starts its model
([../stages/graph.md](../stages/graph.md)). Where the shapes and the
ontology disagree, the shapes win: the region is written with the path the
closed `ScenarioShape` names (owner decision 2026-10-22).

The graph describes the regions and the OEO terms it points at, once per
file and by their own sources (OEKG team, 2026-11-04): a region by the class
the shapes require at the end of its edge (study region, `OEO_00020032`) and
the English short name LCC gives it ("Syrian Arab Republic (the)",
`region_names.json`), an OEO term used as a scenario type or a tag by its
label in the release the snapshot is pinned to, both as plain strings
without a language tag (`node_names`, and the preset `known_name`). A region is the LCC country of its own name; one LCC has
renamed since the OEKG minted it is the one country whose short name is
among the region's labels (`region/Macedonia` is North Macedonia), and one
that finds none or two stays unnamed (`vocabulary.region_names`). A node
its source does not name gets no label of ours and is logged. A node the
graph leaves bare is validated together with what the OEKG says about it:
the refresh pulls `rdf:type` and `rdfs:label` (`oekg_context`),
`vocabulary.context()` hands them over and `ontology.with_context` adds
them for every node the graph points at without describing it.
A node several documents describe, an author or a project's bundle, is one
node of the file: its single-valued properties carry the value of the first
document that gave one, and a later document's other reading goes unwritten
(the arrows' `first_in_file`).

The bundle also carries its tags, one triple for each entry the model
picked from the four lists above: the arrows from the four tag fields to the
bundle, with the brick `entry`; every passage that
named an entry stands above its triple. An `out:` entry or a wording the
list did not hold writes no triple and is counted, as
for a scenario type. The
picked IRIs travel on in the study dict as `bundle["tags"]`.

One factsheet is minted per scenario. For every row of a scenario-scope
parameter, `scenario_names()` in `kg.py` (the preset of the box `scenario`) gives the scenarios the row belongs
to: those its name means (`value_means` for a `scenario_label` row,
`scenario_means` for any other), else the scenario of its own name as
printed. A name that does not stand in its own quote mints nothing, and the
row contributes no factsheet, comment or number. A scenario is written only where
a `scenario_label` row whose work was read as this publication names it (the
block's setting `own_work_only`, on; `kg.own_scenarios`, owner decision
2026-12-14): the publication's list of scenarios holds those of the works it
compares too, each under its work, and the graph keeps this publication. An entry
only names of another work name, or names whose work stayed open, or no name row
at all, mints nothing, and the rows of other fields that go by it land on no
factsheet; the questions asked once a publication is read (`choices.py`) speak
of the same scenarios. In m9 70 scenarios went by names read as another work's
alone, such as "Modern Jazz" of the World Energy Scenarios 2016 in a chapter that
presents "Symphony 1.5C". A row whose scenario is the
`out:status_quo` entry hangs on no scenario: it is counted under "not in the
graph by choice" and not under "no scenario to hang them on", and its year or
region becomes no scenario's year or region. A name of several scenarios
stands for each of them, so one row lands on several factsheets. A
factsheet's `rdfs:label` is the form marked `value_long` where the step
`name_forms` chose one, else the name its entry of the list goes by (the preset
`long_name`); its `dc:acronym` is the short name the document prints for it, as a
row marked `value_short` says it, and the scenario's own name where there is
none (the preset `short_name`). Every factsheet
also carries a fixed `OEO_00020517` annotation (`graph.json` rule `scenario_types_always`, the brick `fixed`; owner
decision 2026-11-06: kept) on top of whatever `scenario_type` classes the
model read off the text. The comparisons with the shapes (`compile diff`, the
dry run's choice lists) count that class as written by the drawing, not as
missing from the spec. A bundle's `rdfs:label` is the printed study name
(`study_project_name`), else the publication's title. Its `dc:acronym` is the
printed one (`study_acronym`, cleaned: "CD- LINKS" is "CD-LINKS") where no
other bundle of the graph and no bundle of the OEKG about another publication has it, else
"<acronym> <first author's family name><year>" ("CD-LINKS McCollum2018"); where none is
printed "<family name><year>" ("Blanco2018"), with a letter a to z after it where two
would still share one ("Paltsev2021a", in the order of the publications' DOI or title),
and none without a first author or a year. Family names keep their letters and join
lower-case particles ("vanVuuren"). These are the document facts `bundle_facts`
(settings `label_from`, `acronym_from`, `shared`, `alone`, `letters`,
`against_oekg`), worked out over the whole harvest: `Writer.prepare`, called by
`serialize.run`, has a silent probe writer write every document once. The arrows
from `study_project_name` and `study_acronym` use the brick `fact` and write the fact
also where the field has no reading.

The report also carries the link of the publication where its DOI is read: a node
of class `oeo:OEO_00000353` at `https://doi.org/` and the bare DOI (the box
`reference`, the preset `doi_link`), written once per file and tied to the report
by `OEO_00390078`, "has reference"; a publication without a DOI has none.

An organisation or a funder is one node for the names the step `same_names` said
are one (the box takes its value from `value_same` where a row has it): it goes
by the catalogue's name where the catalogue knows it, else by the first read.

Nodes the OEKG already holds are called by its IRI (`known.py`, the address block
`known_node` on the author, organisation and funder boxes): an organisation or a
funder where the OEKG holds exactly one node of exactly that name, a person only
where the catalogue gives the same identity (OpenAlex id or ORCID) and the same
family name, never by name alone; otherwise the address is minted from the name. The
OEKG's public bundle list is read once per graph written and kept in the upstream cache
(`oekg/bundles.json`) for `oekg_kept_hours` (24; `oekg_timeout_s` 60), the kept copy
used where the platform cannot be read; a bundle whose acronym ends with
`oekg_own_mark` (" [harvest]", the harvest's own earlier upload) is not compared.
In the same way a study region of the OEKG whose address is the one this graph
forms from one of its labels (`kg.own_region_addresses`) is this graph's own
earlier writing and no entry of the list (owner decision 2026-11-25; see
`regions.json` above).
Characters XML 1.0 cannot carry are dropped from every literal and API body
(`graphkit.xml_safe`).

A study region the list carries is referenced, never minted. A region the
model matched against the document's own narrowed OEKG list is written as a
link to that region's existing IRI, described once by LCC's name for it and
never by the document's wording (above; the preset `region`). A group of
countries is written as a link to each of its members, its passage cited once
above the first (`region_members`, the arrow's `cite_once`). An
`out:multiregion` or `out:other` choice, or a wording the narrowed list did not
hold, whose printed name the row carries, is a node of its own under
`region/` with that name (owner decision 2026-11-07), described as a study
region, where the graph rule `region_outside_list` lets it be one: with
`named_place` (the value in `graph.json`) only a row marked `value_place: true`
by the step `region_place`, with `always` every such wording
(`kg.printed_region`); with no printed name, or with words that name no place, it
mints nothing and is only counted. The 249
regions already pinned stay what they are (`profiles/scenarios/vocabulary.json`,
`regions_count` 249).

The per-document fields the OEKG shapes allow at most once (today
`publication_title`, `publication_date`, `publication_doi`,
`publication_abstract`, `study_project_name` and `study_acronym`, the arrows
that say `pick: one_reading`) are settled by `readings.pick_one`, which first
keeps the readings the step `description` chose for the node (the first entry
`chosen` of the rule `pick_one_order`, a row's `value_chosen`; a scenario's
description is such a field), and then favours the reading the
most sources agree on: first dropping any candidate that is a strict
substring of another (a running header would otherwise outvote a title
on its own title page), then ranking by vote count, whether the reading
was located on its PDF page, and length.
For the title, the authors, the date and the DOI a reading on page 1 or on
the first page the title was read on, the title page behind a cover, goes
first however often other readings agree; where no front page gives one,
the value looked up in the catalogue (below) goes next, and only then a
reading anywhere else (the rule `front_first_fields` of `graph.json`,
`readings.in_order`, owner decisions 2026-11-05). The rule `catalogue_first_fields`
(today the title, the authors, the year and the DOI) puts the record a DOI found first, in its order, before the
front pages; a reading of the paper with the same value stays as evidence. A row looked up keeps the page of the reading it was
found with, so it is known by its flag `catalogue` and never counts as read
on a front page. A chapter that presents other studies prints their titles,
authors, publishers and years, a reference list the DOIs it cites, and the
prompts and the coordinate `work` say that only the document's own count. The authors are
those of the first of these that names any, each name a node whose evidence
is every reading of it, wherever it stands. The reading of values says the same of a
passage that presents, reviews or compares another work, beside a reference
list, a footnote and a citation (the `find` prompt). Runner-up spellings are counted `contested` rather
than dropped from the log. A read-only connection then cross-checks the chosen title, date and
DOI against `DocumentMeta`, filled in by the crawl, not this profile's
own extraction; a disagreement is logged and the crawled value is never
substituted into the graph, since a published value must carry its own
evidence, and the crawl's copy is only the cross-check
(the document's `check`, the preset `crawl_crosscheck`).

What the paper's front pages do not print of its DOI and year, often an
authors' manuscript, and its authors where they name none, the run looks up
in OpenAlex, whose records are CC0 (`completion.py`, owner decisions
2026-11-04). A field read only elsewhere is looked up too, since a chapter
on other studies and a reference list print other works' values; one read
on a front page, or looked up already, is not (owner decision 2026-11-05). After a document's fold a program, no model, finds
the record by the first of three keys that finds one: the DOI the corpus
index holds for the document (`DocumentMeta.doi`, read from the run's
database, which `runner.make_completer` hands the profile; the crawl's copy
is the key here, never the value), the DOI the harvest read, then the title the
harvest read, the DOI and the title of the front pages where they were read
there. The index's DOI goes first: it belongs to this very file,
while a DOI read off the page can be one the paper cites, such as a
dataset's (one of 48 records in a measurement on run m6). A record a DOI finds is taken as it is; one the title finds
counts only where two of its authors' family names stand among the authors
read, those of the front pages where it read any there, one where either
side names one author. The title (told without markup and HTML entities), the DOI, the year and the
authors then become rows of `publication_title`, `publication_doi`,
`publication_date` and `publication_author`, the year as the parameter defines it and the full
date in the record. Each row quotes the read value the record was found
with, the printed DOI, else the title, carries the record (`catalogue`) and
is a D for the reason `catalogue`; the graph names the record and its key
above the triple. A value the paper prints on a front page goes first, except the
fields of `catalogue_first_fields`, which the run asks the catalogue for even where
the front pages print them, where a DOI the publication carries itself found the
record: the index's, or one of this publication read on a front page. A DOI read
further in may be one of a work the paper cites, so a record it finds fills only
what is open; a DOI read for another work and one the catalogue itself gave are no
keys at all; a record found only by the title does not go first and fills only
what is open (and adds the institutions below). A document that prints no readable
title is asked by the DOI where the index holds one and gets the record's title;
its rows stand on the DOI row read, else on a row made of the document alone. A
title the catalogue gave is no title read and no key for a later lookup. An
author from the record carries the catalogue's person id and ORCID of its own
entry, so two authors of one name keep each their own. From the record that is
taken, the one a DOI of the publication finds or else the one its title finds
(owner decision 2026-11-25), the rule `catalogue_adds` (`study_organisation`)
has the record's institutions of its authors added once, not again where a
record has given a value already, as rows of
`study_organisation` beside the printed ones, each with `catalogue.institution`
(`id`, `ror`; `completion.institutions_of`); the outcome names them under `added`.
They are what the step `same_names` shows first. The first time the
catalogue cannot be reached at all, the run asks it no more (`OFFLINE`),
and every later document says so in its trace at once.

An author is a person the document names as its author; where it names no
person, the institution it names as its own author or issuer (owner
decision 2026-11-04: OEO's `author` is a role of an agent, a person or an
organisation, and the OEKG shape asks only for that class).

Every triple the graph writer writes about a value carries, immediately
above it, the passage it was read from. By default that passage is a
flattened Turtle comment
rather than a linked node, since the OEKG's node shapes are currently
declared `sh:closed`, and an unanticipated triple on a report or a
factsheet would invalidate the node it documents. The graph rule
`evidence_as` of `profiles/scenarios/graph.json` says which (`"comment"`,
the value there, or `"node"`); the setting `OEKG_EVIDENCE` (a flag: 1 =
node, 0 = comment) wins over the file, applied in `graphfile.load`.
`"node"` switches to a linked
`oekgprov:ExtractionEvidence` node per passage instead, described in the
program's own docstring as provisional and ahead of the shapes, so the file
keeps it off. Either
branch is followed by one rendered trust line, worded in English
throughout the `evidence.prose` of the drawing. The line carries
`corroborated` where a second passage prints the same value; one passage
read twice counts once, whatever its quotes (owner decision 2026-11-05). The full
trust-level and reason vocabulary is published at
[../contract/trust.md](../contract/trust.md). The state vocabulary a coordinate ends in,
`read`, `derived`, `unstated` and the rest, is published in full at
[../contract/states.md](../contract/states.md).

## The OEKG scenario-bundle API: a dry run

The Open Energy Platform takes a scenario bundle through a REST API
(`POST /api/v0/scenario-bundles/`), as one JSON body holding the bundle,
its study reports and its scenarios, not as the Turtle the writer
writes. The server mints every identifier itself, so a body carries none
of ours, and it holds the assembled bundle against the OEKG shapes before
it writes anything: a create is judged strictly, so one missing value
refuses the whole bundle, and a key the API does not name is refused as
well. The shapes demand of a bundle at least one tag of each of the four
kinds above, each from a fixed list, and a name or an acronym or both (at
most one of each); of a scenario at least one scenario type. The platform
itself holds a create against the shapes of the commit it pins
(`OEKG_SHAPES_PINNED_COMMIT` in its settings), which demand exactly one label
and one acronym and do not list the IAM scenario, and its request schema
`ScenarioBundleCreate` requires an acronym and a label. The acronym is unique
over there and the only way to find a bundle again.

`profiles/scenarios/oekg_api.py` asks what the API would say to a harvest,
without asking it. The writer reads a document once;
`make_serializer` returns the Turtle from that pass and `make_study_reader`
(`kg.py`) the same decisions as a plain `study` dict (which title won, which
spellings are one author, which rows are one scenario, which tags were
picked), so the body and the Turtle cannot disagree about a document. `merge` and `form_acronyms`
then make one study per bundle of them, as described below. `body` builds
the create body from that, with no identifier of ours, the tags under the API's
own keys `descriptors`, `sector_divisions`, `sectors` and `technologies`,
each with every entry the model picked and not the first alone
(`TAG_KEYS`), and no key
for a value the harvest lacks, since the refusal for the missing key is the
finding. A study report's `reference` is the link of its publication where its DOI
is read, and `graph` writes it as a node of class reference.
`schema_problems` holds it against `ScenarioBundleCreate`, the request
schema of the platform's OpenAPI description, and adds the keys the schema
does not name, which it would let through. `graph` builds a model
of the bundle as the server would hold it after the create, and
`shape_problems` asks the shapes about it through `pyshacl`.
`list_problems` compares the spec's choice lists, `scenario_type` and the
four tags, with the shapes' `sh:in` lists for their paths: a class the
shapes dropped would be harvested and then refused, and one they gained
could never be chosen.
`acronym_problems` compares acronyms, without case, across the harvest
and, with `--live`, with the platform's public bundle list.

The dry run follows the profile's graph file (`graph_file_on`, the
argument `made` of `dry_run`) as the written graph does, on the bundle as
the platform would hold it. A class the file does not write leaves the body
with its items. A constraint whose effect is "leave out the value" takes
the item at fault, the bundle where the fault is the bundle's; "leave out
the paper" takes the bundle; "stop" is reported and leaves the body whole.
Addresses are the platform's to mint, so the file's address rules ask
nothing here. An entry the file leaves out has no body and carries what the
file did (`graph_file`), and the report says how many bundles the file
leaves out.

The report counts bundles, not documents and not nodes: the scenarios of
one bundle that lack the same thing are one finding about that bundle. `--write` writes one
request per bundle as JSONL, with its problems and the harvest files it
was read from, the leading one first.

Nothing is ever sent. The module builds no call that writes, and `--live`
is one GET of the public list, followed page by page. The two
inputs, the platform's OpenAPI description and the shapes file, are the
sources of `oekg_api.py`, pulled through `docpipe/upstream.py` at the
head of their branch; the shapes source is the profile's own
(`oekg_shapes` of its `sources.json`), so the dry run and the Turtle are
held to one file, and the bodies are read with the paths of the shapes they
are checked against. Each names a `reviewed` commit, for the shapes the
one the platform pins its validator to, and every run prints whether the
file has moved since: a
verdict against shapes that moved is a verdict about another validator.
They are locked in a file of their own (`LOCK`, not the profile's), so a
harvest run's `vocabulary --refresh` does not come to depend on the API
description:

```bash
python -m profiles.scenarios.oekg_api OUT DB --refresh
python -m profiles.scenarios.oekg_api OUT DB --write bodies.jsonl
python -m profiles.scenarios.oekg_api OUT DB --live
```

`OUT` is the harvest directory and `DB` the corpus database. Without
`--refresh` the files of the last refresh are used, and `--openapi` and
`--shapes` name local copies instead. Exit 0 is a report, whatever it
says. Exit 2 is a run that could not be made: no harvest, no database,
no API description or no shapes. The
database is required because the study reader opens it, for the cross-check
against `DocumentMeta`.

The shape verdict is a model of the server, built from its documentation
and not from its code. It assumes that the server mints a uuid on every
study report and every scenario, that a contact, organisation, funder or
author sent with a label alone is minted with that label, and that a
region, a tag or a scenario type sent as an IRI is a node that already
exists over there with its own type and label. Where the model is wrong
the verdict is, and only a real create settles it. It also covers only the
keys `body` writes: the API takes more (energy carriers, contacts and
more), and `graph()` raises on a body carrying one rather than return a
verdict over half a body.
Which properties of the shapes the profile leaves out on purpose, the contact
person, the study's energy carrier tag and the interacting region among them,
and why, is the rule `not_extracted` (`rules.json`, declared in `rules.py`); `docpipe preflight` warns about any
other property that nobody asks.
The acronym comparison ignores case and outer spaces, which may be
narrower than the platform's own rule.

A body is not the Turtle in another syntax in three places, each on
purpose.

The first is one bundle per publication. The Turtle mints a bundle from the
publication's DOI, else its title, so two documents are one bundle only where they are
one publication. `merge` joins the documents whose bundle key is the same (compared
through `kg.normalise`, as the Turtle mints it) into one request with several study
reports. The oldest paper leads: its name labels the bundle and its abstract is the
bundle's, of which the shapes allow one;
the acronym is the one most of the documents give, and the tags,
organisations and funders of the others are added to its own, two
spellings of one name counting once. Documents
are deliberately not joined on a shared acronym. A harvest pairs a
project's name with another project's acronym often enough, a paper thanks
two projects, that joining on it would chain unrelated papers into one
bundle; such a pair stays two bundles and is reported for its acronym.

The second is a formed acronym. The request schema `ScenarioBundleCreate`
requires one (and a label), as do the shapes the platform pins
(`OEKG_SHAPES_PINNED_COMMIT` in oeplatform's settings), not the OEKG's newest,
which take a name or an acronym; a bundle the Turtle gives none (no printed acronym,
no first author or no year) would be refused for that alone. `form_acronyms` names
it after the first author and the year of its leading paper, `Riahi-2021`;
two that come out the same are told apart by a number, in the order of
their documents, which keeps a name the same from one run over a harvest
to the next. That name is made, not read: the entry says so in `formed`,
the report counts how many, and a paper without an author or a date gets
none and stays refused. The dry run builds one bundle per publication and hands the
reader the whole harvest first, so its acronyms are the Turtle's.

The third is the missing IAM annotation. The Turtle types every factsheet
an IAM scenario (`OEO_00020517`, above). The shapes the platform pins do
not list that class (the OEKG's newest do) and refuse a create for it, so the
body leaves it out (`not_yet_listed` in `oekg_api.py`); so is every type of the graph rule
`scenario_types_always`, the IAM scenario being the only one today. A
factsheet with no other type then has none and is refused for that instead.

The study region is no longer one of them: the Turtle and the body both
write `has study region` (`OEO_00020220`), the path the closed scenario
shape names, the body onto a node of class study region (`oekg_api.py`,
the comment above `API_CLS_STUDY_REGION`).

## What is refused

A spec that mismatches the two dynamic mechanisms above refuses to load
before any document is touched: a category parameter naming both a fixed
vocabulary and `vocabulary_dynamic`, or a non-category parameter naming
`vocabulary_dynamic` at all, raises `SpecError` naming the offending
field (`_validate_parameter`, `docpipe/extraction/spec.py`). A `kg` block
in the spec is refused too, with a pointer to the drawing, since what a field
becomes in the graph is drawn in `graph.json`; this rule is shared with the kwp
profile. A drawing the program cannot write from (a box or arrow
that names a field, brick or box that does not exist) is a problem of
`graph.check` and a `GraphError` that names the entry, before any document is
written.

A document whose `publication_title` never resolved is refused whole:
the writer returns nothing and logs at `INFO` level, before a bundle,
a factsheet or an author node is built (the report box is `required`). Any
other field the shapes demand on the report or the bundle, a date, an
author or one of the tags, is not refused this way, only
named in the log as a missing required property; a bundle with neither a
label nor an acronym (no title, no first author or no year) is named as "acronym or
label"; it is not valid against the shapes.

A scenario name absent from its own quoted passage is refused as an
identity for every scenario-scope parameter alike: `scenario_names()`
returns no name, and the row contributes no factsheet, comment or number
(the preset `scenario_names`); it used to mint a factsheet anyway, which this check exists to
prevent. Rows whose names the `names` request answered with one name land on that
scenario's factsheet, and a name of several scenarios on each of theirs, so
two names the model took for one scenario are one factsheet and a wrong answer
there is the model's, written under the names it was shown.

Every `out:` choice, and every unresolved `scenario_region`,
`scenario_type` or bundle tag row, is refused a place
in the graph the same way: no class, no IRI, no link, only a count and a log
line. A region wording the document's own
narrowed list did not hold is a node of its own only where the row prints
a name and the rule `region_outside_list` lets it be one (see above), never
an individual of the pinned regions.

One collision is explicitly not refused, unlike the kwp profile's own
identity guard. A second document minting the same study report or
scenario bundle IRI as an earlier one in the same run, a preprint and
its later journal version sharing one title, for example, is only
logged, naming both documents and the shared IRI; both documents'
single-valued triples land on that one shared subject rather than the
second document being dropped whole, the way kwp refuses a duplicate
identity (`same_node: warn` against `refuse`; the contrast is documented at
[../stages/graph.md](../stages/graph.md)).

## The parameters, from the published contract

Read from `profiles/scenarios/extraction_schema.json` by `scripts/build_docs.py`. Each row is one record kind of the harvest; an axis is a coordinate of that record, with the kind of answer it takes. The full contract, every question and every option, is on [contract/scenarios.md](../contract/scenarios.md).

| parameter | value | axes | graph node |
|---|---|---|---|
| `publication_abstract` | string | `parameter` (one of the spec's parameters), `work` (2 options) | `bundle` |
| `publication_author` | string | `parameter` (one of the spec's parameters), `work` (2 options) | `author` |
| `publication_date` | string | `parameter` (one of the spec's parameters), `work` (2 options) | `report` |
| `publication_doi` | string | `parameter` (one of the spec's parameters), `work` (2 options) | `report` |
| `publication_title` | string | `parameter` (one of the spec's parameters), `work` (2 options) | `report` |
| `scenario_abstract` | string | `parameter` (one of the spec's parameters), `scenario` (string, or 2 out: entries beside) | `scenario` |
| `scenario_label` | string | `parameter` (one of the spec's parameters), `work` (2 options) | `scenario` |
| `scenario_region` | string | `parameter` (one of the spec's parameters), `scenario` (string, or 2 out: entries beside), `value` (string) | `scenario` |
| `scenario_type` | string | `parameter` (one of the spec's parameters), `scenario` (string, or 2 out: entries beside), `value` (string) | `scenario` |
| `scenario_year` | string | `parameter` (one of the spec's parameters), `scenario` (string, or 2 out: entries beside), `year_kind` (2 options) | `scenario` |
| `study_acronym` | string | `parameter` (one of the spec's parameters), `work` (2 options) | `bundle` |
| `study_descriptor` | string | `parameter` (one of the spec's parameters), `value` (string), `work` (2 options) | `bundle` |
| `study_funder` | string | `parameter` (one of the spec's parameters), `work` (2 options) | `funder` |
| `study_organisation` | string | `parameter` (one of the spec's parameters), `work` (2 options) | `organisation` |
| `study_project_name` | string | `parameter` (one of the spec's parameters), `work` (2 options) | `bundle` |
| `study_sector` | string | `parameter` (one of the spec's parameters), `value` (string), `work` (2 options) | `bundle` |
| `study_sector_division` | string | `parameter` (one of the spec's parameters), `value` (string), `work` (2 options) | `bundle` |
| `study_technology` | string | `parameter` (one of the spec's parameters), `value` (string), `work` (2 options) | `bundle` |

[Back to the index](../README.md)
