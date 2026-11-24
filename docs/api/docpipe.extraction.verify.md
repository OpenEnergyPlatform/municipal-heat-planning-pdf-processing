# docpipe.extraction.verify

`docpipe/extraction/verify.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

verify.py: Checks a claimed tuple against the spec and the source text before
it is written to the harvest.

An extraction reply states a value and cites the passage that supports it.
Before anything is written, the claim is checked against what the model does
not control: the spec's closed vocabularies, and the source text the quote has
to sit in verbatim.

A claim that passes carries an evidence tier stating how well it is backed.
`TIER_TEXT` applies when the quote sits in the document's refined section text
and the passage was located in the source PDF; the value can then be shown
highlighted on its page, the strongest evidence available. `TIER_VISUAL`
applies when the quote sits in a table transcription, a caption, or a figure
description, or the model read it off the image itself; the evidence is then
the page and that image. A `TIER_VISUAL` claim cannot be confirmed
automatically, because the transcription is itself a model output, so checking
the claim against it would compare one model output to another; confirmation is
left to a person who looks at the picture. A claim backed by neither tier is
refused: it is recorded with a reason and never reaches the output.

Values are not only numbers. An ontology asks for categories and for plain
statements as often as for numbers, and each is evidenced the same way, by the
passage it stands in. Only the comparison between a value and its quote
differs: digits for a number, text for anything else.

Author: Felix Vossel

## Classes

### Verified

```python
@dataclass
class Verified
```

Fields:

- `tuple: dict`
- `tier: str`
- `flags: list = field(default_factory=list)`: non-fatal findings
- `rects: Optional[list] = None`: highlight boxes, tier TEXT

### Refusal

```python
@dataclass
class Refusal
```

Fields:

- `raw: dict`
- `reason: str`

## Functions

### tier_of

```python
def tier_of(owner_kind: str) -> str
```

How well a place of this kind backs a value (rule `evidence_tiers`):
the document's own prose, or a model's reading of a picture, which is
what a kind the rule does not list is.

### read_off

```python
def read_off(raw: dict, owner_kind: str) -> bool
```

Is this a figure's value read off its image: the switch the reading
sets where its request sent the image (`read_off`), and the sentence of
what was read (`reading`)? Then that sentence is the evidence of the
number, and neither quote check applies to it.

### decimal_mark

```python
def decimal_mark() -> str
```

How the documents of the ambient profile write the decimal: "," or
"." (rule `decimal_mark`).

It decides only what the digits leave open. '1.036.767,8' reads the same
under both. '3,251' is 3.251 where the comma is the decimal mark and
3251 where the point is, and no rule about digits can tell which.

### canonical_number

```python
def canonical_number(raw, decimal: Optional[str] = None) -> Optional[str]
```

One spelling for a number, whatever locale wrote it.

'1.036.767,8', '1,036,767.8' and '1036767.8' all become '1036767.8'.
Digit-exact comparison then reduces to string equality — no float
round-tripping, which matters for 9-digit kWh values.

*decimal* is the mark the documents write the decimal with; without it,
the ambient profile's (`decimal_mark`).

### numbers_in

```python
def numbers_in(text: str, decimal: Optional[str] = None) -> set
```

The numbers *text* prints, each in `canonical_number`'s spelling.
*decimal* is the mark the text writes the decimal with: the documents'
by default.

### compared

```python
def compared(wanted: Optional[str]) -> Optional[str]
```

The spelling of a wanted number to look for among `numbers_in`: with
its sign where the rule `sign_belongs` is on, else its magnitude, so
that the sign stays outside the number and either sign is backed by
the printed magnitude.

### flat

```python
def flat(text: str) -> str
```

One shape for both sides of every comparison in this file.

NFKC because a ligature and a decomposed umlaut are the same letters:
`ﬁ` is `fi` and `u` plus a combining diaeresis is `ü`, and a quote that
came out of the PDF one way and out of the model the other was read as
two different sentences. This is not a check, it is the form both sides
are brought into before the one check that exists runs.

### quote_in

```python
def quote_in(source: str, quote: str) -> bool
```

Whitespace-collapsed literal containment — corrections.py semantics.

### left_out

```python
def left_out(words, text) -> Optional[tuple]
```

Where *words* stand in *text* with something left out, as far as the
rule `answer_leaves_out` lets an answer leave something out of its line
(owner decision 2026-11-24: a value is told without the artefacts of
its line, and is still not invented). The (start, end) in `flat(text)`
of the shortest stretch the words were taken from, None where they do
not stand in it so.

  "words"    every word of the answer, one after the other, whatever
             the text prints between two of them. Inside a word the
             text may print what is neither a letter nor a digit
             between two of its characters: the hyphen and the space of
             a line end, an accent torn off its letter
  "marks"    the same, and between two words the text prints no letter:
             a footnote mark, the number of a line
  "nothing"  never: an answer stands in its line as it is, or not

No letter and no digit of the words is added to what the text prints,
changed or put in another order. A word is looked for as a value has
always been looked for in its quote, as a run of characters: the text
may print a letter right at it, the footnote mark "a" of "Garciaa,b" or
the next word where the space between two is lost ("vanVuuren").

A number of the words is a number of the text: with every sign the
words print between its digits and with its sign, and not a piece of a
longer number ("12" stands in neither "1.155,2" nor "312", "4.5" not in
"45", "-5" not in "5"). Words without any letter are a number alone,
and a number stands in its line as it is: None.

### said_in

```python
def said_in(words, quote) -> bool
```

Do *words*, the words an answer gave itself, stand in *quote*: as
they are, or with what the rule `answer_leaves_out` lets them leave out
(`left_out`)? The one question every check of an answer's own words
against its quote asks, so that none refuses what the reading
(`addressed.resolve`) took.

### times_stated

```python
def times_stated(raw: dict, parameter: Parameter, quote: str) -> int
```

How often a value stands in its quote for itself: a number as a number
of its own, a wording where no letter or digit runs on from it ("OECD"
in "non-OECD" is no second one). The same split `value_in_quote` makes.

### computed_in_output

```python
def computed_in_output(raw: dict, parameter: Parameter) -> bool
```

Did the sandbox actually print this number?

A computed value cannot stand in its quote — the document prints the
inputs, not the result. What replaces the quote as the check on the value
is the sandbox's own output: the number has to be in what the code printed.
That is machine-checked, unlike a number the model works out in its head,
which is exactly why the arithmetic goes to the sandbox at all. The quote
is still required and still checked: it proves the inputs are in the
document.

### printed_rounding

```python
def printed_rounding(value: float) -> float
```

Half a unit of the last digit a number is written with: 116.1 stands
for anything from 116.05 to 116.15, and 38892.0 for 38891.5 to 38892.5
(the share of the unit is the rule `computed_rounding_half_units`).

### computed_from_inputs

```python
def computed_from_inputs(raw: dict) -> bool
```

Is the number what the numbers it was worked out from make?

The output proves the code printed the number, not that the code worked
with the numbers the answer names: one summed a column of its table and
printed 1,948 t/a beside inputs of 20,345 and 1,399. What the inputs make
stands on the last run (`expected`, from the question: a share times its
whole, the sum of the parts), and the number has to be it, to the rounding
it is written with (owner decision 2026-11-03). A number the rows request
worked out names no inputs and is held to its output alone.

### wording_of

```python
def wording_of(raw: dict, parameter: Parameter)
```

The words a value's quote has to hold.

For a category the tuple carries two things: the class the model mapped
to and, in *\_raw, how the document worded it. The evidence check is
about the document, so it runs against the wording, never against the
class name the mapping produced. Any other value is its own wording: a
value_raw beside it vouches for nothing but itself (owner decision
2026-11-04).

### value_in_quote

```python
def value_in_quote(raw: dict, parameter: Parameter, quote: str) -> bool
```

Is the claimed value actually in the passage it cites?

### number_outside_quote

```python
def number_outside_quote(claim: dict) -> bool
```

A number the quote it stands under does not print. What
`value_in_quote` refuses, asked before the parameter of a row is known.

### min_quote_chars

```python
def min_quote_chars() -> int
```

### not_in_quote

```python
def not_in_quote(raw: dict) -> str
```

Why the fold refuses a value its quote does not hold.

### verify_tuple

```python
def verify_tuple(raw: dict, parameter: Parameter, source_text: str, *,
                 owner_kind: str = "section",
                 locate: Optional[Callable[[str], Optional[list]]] = None)
```

One claimed tuple against everything the model does not control.

Returns Verified or Refusal. *owner_kind* decides the tier: prose gets
TIER_TEXT, a table or figure gets TIER_VISUAL. *locate* is a lazy lookup
that maps the quote to highlight rectangles in the source PDF — lazy
because opening the PDF is the expensive step and a claim refused earlier
never needs it.

A quote that does not stand in *source_text* is refused, and nothing
rebuilds it from the source (owner decision 2026-11-05).

### value_refused

```python
def value_refused(raw: dict, parameter: Parameter, source_text: str,
                  owner_kind: str = "section") -> Optional[str]
```

Why the fold would refuse a value read before its coordinates, or
None: what `verify_tuple` checks of the value itself (its type, its
entry of a closed list) and of its quote (long enough, standing in
*source_text*, holding the value), in its words; of a value read off a
figure of *owner_kind* (`read_off`) only the value itself. Not the unit
and not the axes, which a reading asks after the value and checks as it
reads them (`pipeline.merge_field`). A reading asks it of each value
while the model can still answer (`reading.round_failure`), so it holds
a value to the check the fold applies (owner decisions 2026-11-05).

[Back to the index](../README.md)
