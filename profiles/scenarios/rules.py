"""
rules.py: The rules this profile's own code follows beyond the core's
(`docpipe/rules.py`). Their values stand in rules.json beside this file,
the file they start from; `docpipe edit` shows them in their tab.

Author: Felix Vossel
"""
from docpipe.extraction.readings import FRONT_RULES, RULES as READINGS
from docpipe.rules import rule, with_words

RULES = (
    rule("not_extracted", "spec", "Never asked", "table",
         "Properties of the OEKG shapes that no field asks for, each left "
         "out on purpose with its reason. The comparison of Spec and shapes "
         "and the profile check do not report them. Give the shape by the "
         "name the compiler gives it and the property by the end of its IRI. "
         "Remove a row to have the property reported as missing again.",
         columns=("shape", "property", "reason"), empty=True,
         decided="2026-10-05",
         where="docpipe/extraction/preflight.py, docpipe edit (sources)",
         title="Properties no field asks for"),
    rule("catalogue_address", "flow", "Catalogue of publications", "text",
         "The address of the catalogue (OpenAlex) that fills in a "
         "publication's DOI, year and authors when the paper prints none. "
         "Change it to use another catalogue that answers the same way.",
         decided="2026-11-04",
         steps=("catalogue",),
         where="profiles/scenarios/completion.py",
         title="Address of the catalogue"),
    rule("catalogue_family_names", "flow", "Catalogue of publications",
         "whole",
         "The fewest family names a catalogue hit found by title must share "
         "with the authors read. A larger number accepts a hit only when "
         "more authors agree and rejects more wrong hits. 1 accepts a hit "
         "with one matching author. Where a paper or a hit names fewer "
         "authors than this, the next rule decides.",
         least=1,
         decided="2026-11-05",
         steps=("catalogue",),
         where="profiles/scenarios/completion.py",
         title="Family names that must agree"),
    rule("catalogue_fewer_authors_suffice", "flow",
         "Catalogue of publications", "switch",
         "On: where the paper or the hit names fewer authors than the number "
         "of family names above, all of the authors it does name have to "
         "agree, so a paper with one author is found by that one. Off: the "
         "number is kept as it is, and a paper or a hit with fewer authors "
         "is never accepted by its title.",
         decided="2026-11-05",
         steps=("catalogue",),
         where="profiles/scenarios/completion.py",
         title="Accept when few authors all agree"),
    rule("catalogue_user_agent", "flow", "Catalogue of publications", "text",
         "The name the run gives itself when it asks the catalogue. Empty: "
         "a generic client name. A value of the machine: it is set at the "
         "start or in the project file, never in a file of the profile.",
         empty=True, machine=True,
         steps=("catalogue",),
         where="profiles/scenarios/completion.py",
         title="Name used toward the catalogue"),
    rule("catalogue_key_order", "flow", "Catalogue of publications", "texts",
         "The keys the catalogue is asked for a publication with, in this "
         "order, and the first record any of them finds is the one taken: "
         "the DOI the corpus index holds for the document (index_doi), the "
         "DOI the reading found (doi) and the title (title). The index's DOI "
         "goes first because it belongs to this very file, while a DOI read "
         "off the page can be one the paper cites. Remove a key to never "
         "ask with it.",
         choices=("index_doi", "doi", "title"), decided="2026-11-04",
         steps=("catalogue",),
         where="profiles/scenarios/completion.py (complete)",
         title="Ways to look up a publication"),
    rule("catalogue_fills", "flow", "Catalogue of publications", "texts",
         "The values of a publication the catalogue fills in where its front "
         "pages give none: its DOI, its year and its authors. Remove one to "
         "never fill it in.", empty=True,
         choices=("publication_doi", "publication_date",
                  "publication_author"), decided="2026-11-04",
         steps=("catalogue", "write"),
         where="profiles/scenarios/completion.py (complete)",
         title="Values the catalogue fills in"),
    rule("catalogue_adds", "flow", "Catalogue of publications", "texts",
         "The values of a publication the catalogue adds beside the ones the "
         "publication prints, from the record that is taken for it, the one "
         "its title finds where no DOI finds one: the institutions of its "
         "authors as organisations, each "
         "with the catalogue's number of the institution and its ROR. The "
         "step that asks which names are one organisation then shows them "
         "among the printed names, and a group of names goes by the "
         "catalogue's. Remove it to add none.", empty=True,
         choices=("study_organisation",), decided="2026-11-25",
         steps=("catalogue", "write"),
         where="profiles/scenarios/completion.py (complete)",
         title="Values the catalogue adds"),
    rule("catalogue_inherited_flags", "flow", "Catalogue of publications",
         "texts",
         "The remarks of the row a value was found with that a looked-up "
         "value shares with it: those that speak about the row's quote, not "
         "about its own reading. Empty: none is shared.", empty=True,
         steps=("catalogue",),
         where="profiles/scenarios/completion.py (row_of)",
         title="Remarks a looked-up value inherits"),
    rule("catalogue_stop_when_offline", "flow", "Catalogue of publications",
         "switch",
         "On: when the catalogue cannot be reached at all, the run does not "
         "ask it again; each later document of the same run says so at once "
         "instead of waiting out the time. Off: every document tries again. "
         "A new run always tries again.",
         steps=("catalogue",),
         where="profiles/scenarios/completion.py (offline)",
         title="Stop asking an unreachable catalogue"),
    rule("catalogue_hits_taken", "flow", "Catalogue of publications",
         "whole",
         "How many hits of the title search are looked at. The first of "
         "them whose authors agree is taken; where none does, the first hit "
         "is taken and then refused. 1: only the first hit counts.",
         least=1,
         steps=("catalogue",),
         where="profiles/scenarios/completion.py (search_hits)",
         title="Title hits looked at"),
    rule("catalogue_title_hit_needs_authors", "flow",
         "Catalogue of publications", "switch",
         "On: a record found by the title is taken only when its authors "
         "agree with the ones read (see the number of family names above); "
         "a record found by its DOI is taken as it is. Off: the first hit of "
         "the title is taken whoever wrote it.",
         decided="2026-11-05",
         steps=("catalogue",),
         where="profiles/scenarios/completion.py",
         title="Title hit needs agreeing authors"),
    rule("name_word_least_letters", "flow", "Catalogue of publications",
         "whole",
         "How many letters a part of a person's name has to have to count "
         "when the authors the paper names are compared with the catalogue's. "
         "A larger number leaves out initials and short parts of a name.",
         least=1,
         steps=("catalogue",),
         where="profiles/scenarios/completion.py (words, family)",
         title="Fewest letters of a name part"),
    rule("catalogue_timeout_s", "flow", "Catalogue of publications", "number",
         "The seconds the catalogue is waited for per request. A larger "
         "number waits longer for a slow catalogue. A smaller number gives "
         "up sooner.", least=1,
         steps=("catalogue",), where="profiles/scenarios/completion.py",
         title="Time limit per catalogue request"),
    rule("country_groups", "sources", "Regions", "table",
         "Groups of countries that no source lists country by country. Each "
         "row gives the key, the ways the group's name is written (separated "
         "by |), the group it is based on, the countries added to it "
         "(separated by |) and its source. A group has the members of its "
         "base group and the added countries. Used at the next fetch of the "
         "sources.",
         columns=("key", "labels", "union", "joined", "source"), empty=True,
         decided="2026-11-04", where="profiles/scenarios/vocabulary.py",
         title="Groups of countries"),
    rule("short_forms", "sources", "Regions", "map",
         "Short forms a paper writes for a group that the World Bank lists "
         "under a longer name, as its code -> the short forms. Each short "
         "form becomes another way the group's name is found in a paper. "
         "Used at the next fetch of the sources.",
         of="texts", empty=True, decided="2026-11-04",
         where="profiles/scenarios/vocabulary.py",
         title="Short forms of groups"),
    rule("name_abbreviations", "sources", "Regions", "map",
         "How the sources abbreviate a word of a country's name, written out "
         "before a member is looked up, such as \"St. Lucia\" or \"Congo, "
         "Dem. Rep.\". Add a pair when a member of a group is not found "
         "under its name. Used at the next fetch of the sources.", empty=True,
         where="profiles/scenarios/vocabulary.py",
         title="Abbreviations in country names"),
    rule("world_labels", "sources", "Regions", "texts",
         "The ways the whole world is written, such as \"global\". The world "
         "is offered as a region for every document, and each of these "
         "labels finds it. Add a label a paper uses for the world. Used at "
         "the next fetch of the sources.",
         where="profiles/scenarios/vocabulary.py",
         title="Ways to write the world"),
    rule("acronym_most_chars", "sources", "Regions", "whole",
         "A region's name in capitals that is no longer than this many "
         "characters is matched by its capitals only, so \"US\" is not found "
         "in \"thus\". A larger number treats longer names in capitals the "
         "same way. 0 matches every name regardless of its capitals.",
         least=0, where="profiles/scenarios/extraction.py",
         title="Longest name matched by capitals"),
    rule("region_whole_words", "sources", "Regions", "switch",
         "On: the name of a region counts as named in a paper only as a "
         "whole word, so Niger is not found in Nigeria, India not in "
         "Indiana. Off: a name counts wherever its letters stand, which "
         "offers regions the paper never names.",
         where="profiles/scenarios/extraction.py",
         title="Region names as whole words"),
    rule("region_search_texts", "sources", "Regions", "texts",
         "The texts of a document that are searched for the regions it "
         "names: its sections, tables, the captions of tables, the "
         "descriptions of images and their captions. Remove one to leave it "
         "out. A region named only in a text that is left out is not "
         "offered.",
         choices=("sections", "tables", "table captions",
                  "image descriptions", "image captions"),
         where="profiles/scenarios/extraction.py (_document_text)",
         title="Texts searched for regions"),
    rule("model_region_needs_model", "sources", "Regions", "switch",
         "On: a model's own region is offered to a document only when the "
         "paper names that model and the region. Off: it is offered whenever "
         "the paper names the region. Off finds more regions but also "
         "regions of a model the paper never uses.",
         decided="2026-11-07",
         where="profiles/scenarios/extraction.py",
         title="Model regions need the model named"),
    rule("alt_label_language", "spec", "Defaults where the spec says nothing",
         "choice",
         "The language of the ontology's alternative labels that the "
         "vocabulary of the profile keeps: the words its spec is held "
         "against. Used when the vocabulary is fetched again.",
         choices=("de", "en"), where="profiles/scenarios/extraction.py",
         title="Language of alternative labels"),
    rule("contract_language", "prompts", "Defaults where the prompt says "
         "nothing", "choice",
         "The language of the core's contract text, which is put into the "
         "prompts of the profile that name a template. It has to be the "
         "language the profile's own prompts are in.",
         choices=("de", "en"), where="profiles/scenarios/extraction.py",
         title="Language of the contract text"),
    rule("prompt_checks", "prompts", "Defaults where the prompt says "
         "nothing", "table",
         "The wordings the check before the run holds the profile's prompts "
         "to. Each row gives what is checked, the prompt, the wording and "
         "whether it has to be there (yes) or must not be (no). The prompts "
         "are in the profile's language, so the wording is too. Empty: no "
         "check beyond the ones the run makes by itself.",
         columns=("what", "prompt", "passage", "required"), empty=True,
         where="profiles/scenarios/extraction.py",
         title="Wordings the prompts must have"),
)

# The rules this profile's graph writer (kg.py) follows. Their values stand in
# graph.json beside this file (`docpipe.graphfile`), where `docpipe edit`
# shows them in the Graph tab; a change costs a new writing of the graph from
# the stored harvest, no model.
GRAPH = (
    rule("base", "graph", "Addresses (IRIs)", "text",
         "The address (IRI) every node of this graph is named under, the "
         "OEKG's own. Changing it renames every node and costs a new writing "
         "of the graph from the stored harvest, no model. A setting of the "
         "run overrides the file.",
         env="OEKG_ID_BASE",
         where="profiles/scenarios/kg.py (BASE, mint)",
         title="Address of every node"),
    rule("scenario_types_always", "graph", "Scenarios", "texts",
         "The scenario types, as ontology IDs, that every scenario carries "
         "besides the ones read; for now every IAM scenario gets "
         "OEO_00020517. Add a type to give it to every scenario. Empty: a "
         "scenario carries only the types read.",
         empty=True, decided="2026-11-04",
         where="profiles/scenarios/kg.py (factsheet)",
         title="Scenario types every scenario has"),
    rule("region_outside_list", "graph", "Scenarios", "choice",
         "When a region the list of regions does not carry becomes a study "
         "region of its own, named as the publication prints it. "
         "named_place: only where the model said its words name a place, "
         "asked once the publication is read (the step that asks whether a "
         "region outside the list names a place); words such as "
         "\"industrialized countries\" then stay read and become no node. "
         "always: wherever such a region was read, also in a harvest that "
         "was never asked.",
         choices=("named_place", "always"), decided="2026-11-25",
         where="profiles/scenarios/kg.py (printed_region)",
         title="Regions outside the list"),
    rule("evidence_as", "graph", "Evidence", "choice",
         "Where the place a value was read from goes in the graph. Comment: "
         "Turtle comments above its triple, which the closed shapes accept. "
         "Node: provenance nodes linked to the value, which go beyond the "
         "shapes. A setting of the run overrides the file.",
         choices=("comment", "node"), env="OEKG_EVIDENCE",
         env_flag=("comment", "node"),
         where="profiles/scenarios/kg.py (evidence_for)",
         title="Where a value's place goes"),
    rule("front_first_fields", "graph", "One value, several occurrences",
         "texts",
         "The fields for which a value read on the publication's front pages "
         "wins where the shapes allow only one value. The record of the "
         "catalogue comes next, then any other occurrence. Remove a field to "
         "treat all its occurrences alike.",
         decided="2026-11-05",
         where="profiles/scenarios/front.py, profiles/scenarios/kg.py",
         title="Fields won by front-page readings"),
    rule("oekg_bundles_address", "graph", "Nodes the OEKG already holds",
         "text",
         "Where the OEKG lists its scenario bundles publicly, each with its "
         "organisations, funders, study reports and authors. The graph "
         "calls a node the OEKG already holds by the OEKG's address where it "
         "is surely the same one, and gives no bundle an acronym a bundle "
         "there has for another publication. Empty: nothing is compared.",
         empty=True, decided="2026-11-24",
         where="profiles/scenarios/known.py",
         title="Where the OEKG lists its bundles"),
    rule("oekg_own_mark", "graph", "Nodes the OEKG already holds", "text",
         "How the acronym of a bundle ends that this graph's harvest loaded "
         "into the OEKG before and nobody has checked yet. Such a bundle is "
         "this graph's own earlier writing and is not compared with. Empty: "
         "every bundle there is compared with.",
         empty=True, decided="2026-11-24",
         where="profiles/scenarios/known.py (own)",
         title="Mark of the harvest's own bundles"),
    rule("oekg_kept_hours", "graph", "Nodes the OEKG already holds",
         "number",
         "For how many hours the list read from the OEKG is used again "
         "before it is read anew. Where the OEKG cannot be reached, the "
         "list kept last is used whatever its age. 0: read it every time.",
         least=0, decided="2026-11-24",
         where="profiles/scenarios/known.py (snapshot)",
         title="Hours a read list is used"),
    rule("oekg_timeout_s", "graph", "Nodes the OEKG already holds",
         "number",
         "The seconds the OEKG is waited for per request when its list is "
         "read.", least=1,
         where="profiles/scenarios/known.py (fetch)",
         title="Time limit per request to the OEKG"),
) + FRONT_RULES + READINGS

# The name and the sentence of each choice of this profile's choice rules
# (owner request 2026-11-27, point 9), English; the page translates them.
WORDS = {'alt_label_language': {'de': ('German',
                               'The vocabulary keeps the German '
                               'alternative labels of the ontology.'),
                        'en': ('English',
                               'The vocabulary keeps the English '
                               'alternative labels of the ontology.')},
 'contract_language': {'de': ('German',
                              'The contract text of the core is put into '
                              "the prompts in German, so the profile's own "
                              'prompts have to be German.'),
                       'en': ('English',
                              'The contract text of the core is put into '
                              "the prompts in English, so the profile's "
                              'own prompts have to be English.')},
 'region_outside_list': {'named_place': ('Named places only',
                                         'A region outside the list '
                                         'becomes a study region only '
                                         'where the model said its words '
                                         'name a place; words such as '
                                         '"industrialized countries" '
                                         'become no node.'),
                         'always': ('Always',
                                    'A region outside the list becomes a '
                                    'study region wherever it was read, '
                                    'also in a harvest that was never '
                                    'asked.')},
 'evidence_as': {'comment': ('Comment',
                             'The place a value was read from goes into '
                             'the graph as Turtle comments above its '
                             'triple, which the closed shapes accept.'),
                 'node': ('Node',
                          'The place a value was read from goes into the '
                          'graph as provenance nodes linked to the value, '
                          'which go beyond the shapes.')},
 'front_pages_rule': {'first page and title page': ('First page and title '
                                                    'page',
                                                    'The front pages of a '
                                                    'publication are its '
                                                    'first page and the '
                                                    'page its title was '
                                                    'read on.'),
                      'first page': ('First page',
                                     'The front pages of a publication are '
                                     'its first page only.'),
                      'title page': ('Title page',
                                     'The front pages of a publication are '
                                     'the page its title was read on '
                                     'only.')}}
RULES = with_words(RULES, WORDS)
GRAPH = with_words(GRAPH, WORDS)
