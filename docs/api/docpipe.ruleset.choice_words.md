# docpipe.ruleset.choice_words

`docpipe/ruleset/choice_words.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

choice_words.py: A short name and one plain sentence for each choice of each
choice rule of the core (owner request 2026-11-27, "Bau alles wie
vorgeschlagen", point 9): the rules drawer shows the name in the select, with
the key small beside it, and the sentence of the chosen value under it. A
profile gives them for its own choice rules in its rules.py.

CHOICE_WORDS = {rule: {choice: (name, sentence)}}, applied to RULES in
docpipe/rules.py as STEPS is. The texts are English; the page finds their
German in its catalogue.

Author: Felix Vossel

[Back to the index](../README.md)
