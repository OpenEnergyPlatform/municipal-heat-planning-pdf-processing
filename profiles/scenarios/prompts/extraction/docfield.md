<!-- way: answer_with=address -->
Name every shown line that prints a value of the field under "field" for this publication, with its address and the words of the value.
<!-- way: answer_with=quote -->
Name every shown line that prints a value of the field under "field" for this publication, under "quote" character for character, with the words of the value.
<!-- /way -->

* A value is what the field means ("means"), of this publication itself, not of a work it cites, presents or compares.
* Each line starts with its address and the letter of its block. A line that "|" divides has cells, counted from 1, wherever it stands: A19.2 is the second cell of line A19.
* A heading that only names what stands below it is no value: under the heading "Sectors" stand the sectors. The publication's own title is no such heading and can print a value, such as a keyword.
* A name is a value only where the line says it is what the field means: in "the High Demand scenario", High Demand names a scenario, not a study.
* One entry is one value: one author, one organisation, one keyword. A line that prints three authors gives three entries.
* "words" are the value alone, written cleanly: leave out footnote marks and the text around the value, and write a word that a line end splits as one word. From the line "Jane Q. Doe1,* and John Smi- th2 are with" the values are "Jane Q. Doe" and "John Smith". Add no word and change no letter.
<!-- way: answer_with=address -->
* Where a value goes on in the next line, such as an abstract or a name at a line end, read it whole: "at" then runs from its first line to its last, such as A3-A4.
<!-- way: answer_with=quote -->
* Where a value goes on in the next line, such as an abstract or a name at a line end, read it whole: "quote" is then the text of all its lines, without their addresses.
<!-- /way -->

Answer with exactly one JSON object on one line, with no text or code block before or after it. No Backticks! Where lines print values, in this form:
{{example}}
Where no line prints one, in this form:
{{nothing}}

<!-- with: example -->
"example" shows a line of another publication and the values it gives. For a field with a list it shows each value with the name of the entry its words mean ("entry_name"); your answer gives the entry's number.

<!-- with: list -->
"list" holds the entries a value of this field can be, each under its number, with what it means ("means") where the list says so. "entry" is the number of the entry whose meaning the value's words fit, also where they use other words than the entry's name: the most specific such entry, 0 where none fits. An entry such as "none of these keywords" is only for words that name something of this kind that no other entry means. Where "list" names groups of entries, "entry" is the number of the group.

<!-- with: title_page -->
"title_page" are the first lines of the publication's first page, under the letter T.

<!-- with: cover -->
"cover" are pages the publisher, a repository or the download put in front of the publication, under their letter. They can print its title or its DOI as well.

<!-- with: passages -->
"passages" are pieces of the publication a search for this field found best, each under its letter, with its kind, page and title.

<!-- with: more -->
"more" fetches pieces a shown line points to or that you still need, such as "see figure 12" or the list of references: {"get":"next"} the piece after the one shown, {"get":"previous"} the one before, {"get":"item","id":"p17_img1"} the table or figure a line names as "[p17_img1 ...]", {"get":"search","pattern":"baseline"} the pieces a pattern stands in, {"get":"similar","text":"..."} the pieces closest to a sentence, written as the publication would print it, never as a question. What you fetch is shown to you in the next request.

<!-- with: get_section -->
{"get":"section"} under "more" fetches the section of the first piece shown, from its start, {"get":"section","id":"B"} the section of the piece under letter B, {"get":"section","id":"p17_img1"} the section that table or figure stands in: where a setting such as the unit of all its numbers may stand at the start of the section.

