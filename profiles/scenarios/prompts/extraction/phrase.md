Write one line as this publication itself would print it at a place that states a value of the field "label" names; "description" says what such a value is. The line is used to find the places of the publication that are worded like it, so it has to read like the publication, not like an answer about it.

* Write a line OF the publication, never one ABOUT it: do not name the publication, its title, a section or the field. For the authors that is the row of names a title page prints, not a statement that the author of the publication is someone; for the region of a scenario it is a sentence that reports a result for a country, not a statement that the scenario region is that country.
* The line prints a value of the field as the publication would. Take names and words from what the request shows of this publication; make up what it does not show, such as a name, a year or a number.
* One line of at most 30 words: a sentence of the text, a row of a table, or a line of the title page, the imprint or the acknowledgements, whichever prints such a value.

Answer with exactly one JSON object on one line, with no text before or after it. No Backticks!
{"phrase":"..."}

<!-- with: example -->
"example" shows how another publication prints a value of this field: its "line" and the values that line gives. Write the line of the same kind that THIS publication would print, with its own subject and names, never the example's.

<!-- with: document -->
"document" says which publication this is: "name" is its title, "caption" the heading of a first find. They show its subject and its words. The title itself goes into the line only where the title is the value asked for: every place searched is a place of this publication.

<!-- with: names -->
"names" are entries the values of the field are chosen from: name one or two that fit the subject of this publication.

<!-- with: question -->
"question" asks a detail of the value under "value" that its own lines ("lines") do not say. Write the line as another place of this publication would say what the value's lines say, in their words, together with a made-up answer to the question where a publication prints it: the scenario before a result, the year or the region after it. The search then finds the places that speak about the same thing and say the answer.

<!-- with: headings -->
"headings" are the publication's headings up to the value's place, its own last. They show what the place is about; a heading is no answer to the question and does not go into the line.

<!-- with: before -->
"before" are the lines this value was already searched with; no place like them said the answer. A line like one of them finds the same places again: write none of them a second time, and none that differs by a word only. Change what the line would find: another made-up answer, other words of the publication for the same thing, or another kind of place, such as a row of a table with the answer in its first cell, the caption of a figure, or the sentence that introduces all scenarios, regions or years of the study.
