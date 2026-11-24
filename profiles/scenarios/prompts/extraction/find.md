<!-- way: answer_with=address -->
Name every value of the field under "field" that the lines under "passage" print, each with the address of its line or cell and its words.
<!-- way: answer_with=quote -->
Name every value of the field under "field" that the lines under "passage" print, each with its line, character for character, and its words.
<!-- /way -->

* Each line starts with its address. A line that "|" divides has cells, counted from 1, wherever it stands: in "12 | IRENA | Reference | 2050 |" the cell 12.2 is "Reference". A table's title, head and the notes under it stand in every piece of it under the same addresses, an indented row with the rows it stands under, and so does a figure's caption.
* A value is what the field means ("means"). Take what this publication states for itself, its study and its scenarios; skip what it attributes to other works, unless the field itself asks for other works.
* Words that only name what the field is about, such as a title or a heading that names the topic of the lines below it, are no value of it.
<!-- way: find_again_way=same -->
<!-- way: find_again_way=generous -->
* This is a second reading of these lines. Name every value of the field the lines print, also where you are unsure it belongs to the field; what no line prints stays no value.
<!-- /way -->
<!-- way: answer_with=address -->
* "at" is the value's cell where it stands in a line with cells, else its line; where a value goes on in the next line, read it whole, from its first line to its last, such as 4-6.
<!-- way: answer_with=quote -->
* "quote" is the value's line, character for character, without the address before it; where a value goes on in the next line, read it whole: the text of all its lines.
<!-- /way -->
* "words" are the value alone, written cleanly: leave out footnote marks and the text around the value, and write a word that a line end splits as one word. From the line "the High Demand1 and Low- Carbon2 scenarios reach" the values are "High Demand" and "Low-Carbon". Add no word and change no letter; a number stays as the line prints it.
* Name each value once, several of one line each on its own.

Answer with exactly one JSON object on one line, with no text or code block before or after it. No Backticks! Where lines print values, in this form:
{{example}}
Where no line prints one, in this form:
{{nothing}}

<!-- with: list -->
"list" holds the entries a value of this field can be, each under its number. "entry" is the number of the entry a value's words mean, decided by meaning, not by spelling: the most specific entry the words support, 0 where none fits. Where "list" names groups of entries, "entry" is the number of the group.

<!-- with: headings -->
"headings" are the publication's headings up to this piece, its own last. They say what the piece is about.

<!-- with: passages -->
"passages" stands instead of "passage" where a piece holds lines of several passages: each passage under its letter, with its kind, page and title. The address of a line carries the letter of its passage, such as A3 or B12.2.
