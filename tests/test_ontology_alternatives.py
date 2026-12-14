"""The alternatives a term offers the model (owner decision 2026-12-14,
"Sofort, vor den Ernten", the switch to OEO 2.15.0).

- An alternative tagged in the corpus' language is offered, AND one without
  a tag beside it where the term's label is in the corpus' language, AND
  never one tagged with another language.
- Where the label is in another language, the untagged alternatives are
  offered only where none is tagged in the corpus' language.
"""
from rdflib import Graph, Literal, OWL, RDF, RDFS, URIRef

from docpipe import ontology

OEO = "https://openenergyplatform.org/ontology/oeo/"
ALTERNATIVE = URIRef(ontology.OBO + "IAO_0000118")


def term(*alternatives) -> Graph:
    graph = Graph()
    subject = URIRef(OEO + "OEO_00010055")
    graph.add((subject, RDF.type, OWL.Class))
    graph.add((subject, RDFS.label, Literal(
        "common reporting format sector division", lang="en")))
    for text, language in alternatives:
        graph.add((subject, ALTERNATIVE, Literal(text, lang=language)))
    return graph


def offered(graph: Graph, language: str) -> list:
    return ontology.index(graph, language)["OEO_00010055"]["alt_labels"]


def test_an_untagged_alternative_stays_beside_one_in_the_label_s_language():
    graph = term(("CRF sector division", "en"), ("CRF", None),
                 ("NIR sector division", None))
    assert offered(graph, "en") == ["CRF", "CRF sector division",
                                    "NIR sector division"]


def test_an_alternative_of_another_language_is_never_offered():
    graph = term(("CRF sector division", "en"), ("CRF", None),
                 ("gemeinsames Berichtsformat", "de"))
    assert offered(graph, "en") == ["CRF", "CRF sector division"]
    assert offered(graph, "de") == ["gemeinsames Berichtsformat"]


def test_a_corpus_of_another_language_takes_the_untagged_only_without_its_own():
    graph = term(("CRF sector division", "en"), ("CRF", None))
    assert offered(graph, "de") == ["CRF"]
