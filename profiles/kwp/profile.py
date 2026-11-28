"""Kommunale Wärmeplanung: German municipal heat plans from the KWW register."""
from docpipe.profile import Facet, Profile

PROFILE = Profile(
    name="kwp",
    # Everything the default profile has, this one writes itself, except the
    # prompts that are the default's byte for byte: those are inherited and
    # not copied. A test holds that list, so no English prompt ever stands in
    # for a missing one.
    extends="default",
    # Heat plans are published by the municipalities that adopt them.
    documents_shareable=True,
    title="Kommunale Wärmeplanung – Recherche",
    document_noun="Wärmeplan",
    # The page layout is the rule column_layout (rules.json). Measured over
    # the 801-document corpus: 184 plans have multi-column pages, 44 of them
    # throughout, so it stays "auto" here: those pages read as interleaved
    # nonsense otherwise.
    # Filled by profiles/kwp/catalog.py; "jahr" is the year of the stored
    # publication token, so the filter and the label can never disagree.
    facets=(
        Facet("gemeinde", "Gemeinde"),
        Facet("bundesland_lang", "Bundesland"),
        Facet("jahr", "Jahr"),
    ),
)


# The data files of this profile that no other tab of the editor edits, shown
# in its Sources tab (owner request 2026-11-19, A2: "Daten eines Profils ohne
# Platz in der Seite"): the file in this folder, what it holds, whether a
# person keeps it (kept) or a fetch writes it, and for a kept one what a key
# and an entry have to be (a pattern, a JSON schema). Read by config.py.
DATA_FILES = (
    {"file": "pdf_overrides.json", "kept": True,
     "about": "Municipalities whose PDF link in the register is broken, by "
              "Gemeindeschlüssel: the local file used instead (file), the "
              "municipality (place) and why (why). The file is placed in "
              "the data folder by hand and never downloaded; a file the "
              "register renamed is held to the name it is registered under "
              "the same way.",
     "key": r"^\d{7,8}$",
     "key_about": "the Gemeindeschlüssel of the municipality: seven or eight "
                  "digits",
     "value": {"type": "object", "required": ["file"],
               "properties": {"file": {"type": "string", "minLength": 1},
                              "place": {"type": "string"},
                              "why": {"type": "string"}},
               "additionalProperties": False}},
    {"file": "shared_file_owners.json", "kept": True,
     "about": "Files the register hands to several municipalities that are "
              "not a convoy, by local file name: the Gemeindeschlüssel of "
              "the municipality the document belongs to (owner), read off "
              "the document, its name (place) and why (why). The other "
              "municipality has no plan of its own until it has its real "
              "link.",
     "key": r"^\S+\.pdf$",
     "key_about": "a local file name that ends in .pdf and has no spaces",
     "value": {"type": "object", "required": ["owner"],
               "properties": {"owner": {"type": "integer"},
                              "place": {"type": "string"},
                              "why": {"type": "string"}},
               "additionalProperties": False}},
    {"file": "konvoi_prefixes.json", "kept": True,
     "about": "The first words of a convoy plan's file name that are not a "
              "place name, such as waermeplan: a convoy plan is named after "
              "its lead municipality, behind one of these. Each is one "
              "lower-case word; the reason (why) is optional.",
     "key": r"^[a-zäöüß0-9-]+$",
     "key_about": "one lower-case word of a file name, without spaces and "
                  "without underscores, such as waermeplan",
     "value": {"type": "object",
               "properties": {"why": {"type": "string"}},
               "additionalProperties": False}},
    {"file": "graph_labels_en.json", "kept": True,
     "about": "The English words the graph's comments use for the plan part "
              "of a number (status_quo, trend, target) and for the entries "
              "of a dimension that are no class of the ontology (out:share "
              "and the like). The spec's own labels are German on purpose "
              "and stay as they are.",
     "key": r"^(out:)?[a-z_]+$",
     "key_about": "status_quo, trend or target, or out: and a word such as "
                  "out:share",
     "value": {"type": "string", "minLength": 1}},
    {"file": "mhpkg_schema.yaml", "kept": False, "view": "schema",
     "about": "The MHPKG data shape this profile's graph is written in: the "
              "classes and slots of the schema the OEKG repository "
              "publishes, as the last fetch brought them. Written by a "
              "fetch."},
)
