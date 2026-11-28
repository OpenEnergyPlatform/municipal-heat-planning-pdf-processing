# docpipe.sentences

`docpipe/sentences.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

sentences.py: where a sentence ends, defined once.

A mark of the rule `sentence_marks`, the characters that may close the
sentence (`sentence_closers`), a space, and a capital letter or a digit
(`sentence_starts`) after the characters that may open the next sentence
(`sentence_openers`, and a list mark of `bullet_marks`) end a sentence,
unless the text before the mark ends in an abbreviation (rule
`abbreviations`) or an ordinal (`split_ordinals`). Every place that cuts
text at its sentence ends takes the cuts from `ends`: the numbered lines of
a document (`extraction/units.py`), the halves of a list entry that does not
fit a request (`extraction/addressed.py`) and the cuts of a section that is
too long for one request of stage 4 (`refinement/split.py`). Whether a text
ends a sentence where nothing of what follows is known, the end of a page's
text before a footnote of stage 3 (`preprocessing/sections.py`), is
`closes`, with the same marks and closers (owner request 2026-11-28).

Nothing here imports the extraction or the refinement at load time, so both
may import it.

Author: Felix Vossel

## Functions

### sentence_end

```python
def sentence_end()
```

A mark that ends a sentence (rule `sentence_marks`) with what closes
it (`sentence_closers`), a space, and what may begin the next one: the
characters of `sentence_openers` and a list mark of the rule
`bullet_marks` may stand before a character of `sentence_starts`.

### closing

```python
def closing()
```

The end of a text that ends a sentence: a mark of the rule
`sentence_marks`, then only characters of `sentence_closers`.

### closes

```python
def closes(text: str) -> bool
```

Does *text* end a sentence: does it end, but for spaces, with a mark
that ends a sentence and after it only characters that close one?
What follows the text is not known here, so neither the start of the
next sentence nor an abbreviation counts. Stage 3 sets a footnote
after the text of its page only where it does
(`preprocessing/sections.py`).

### ends_abbreviated

```python
def ends_abbreviated(text: str, after: str = "") -> bool
```

Does *text* end with an abbreviation or an ordinal, whose point ends
no sentence? *after* is what follows the break, which completes an
abbreviation of two parts ("z." and "B."). Case does not count.

### ends

```python
def ends(text: str, start: int = 0, end: int = None) -> list
```

The matches of `sentence_end` in *text*[start:end] where a sentence
really ends, in order: each one's `start()` is where the sentence's
mark ends, `group(1)` the characters that close it and `end()` where
the next sentence begins.

[Back to the index](../README.md)
