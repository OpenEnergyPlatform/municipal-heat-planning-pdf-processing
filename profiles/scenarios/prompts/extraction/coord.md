<!-- way: answer_with=address -->
Answer the question under "question" with the address of the shown line that says the answer and, where the form below asks for them, its words; where no shown line says it, "at" is 0.
<!-- way: answer_with=quote -->
Answer the question under "question" with the shown line that says the answer, under "quote" character for character, and, where the form below asks for them, its words; where no shown line says it, "quote" is 0.
<!-- /way -->

* Each line starts with its address, a line of another block with the block's letter before it. A line that "|" divides has cells, counted from 1, wherever it stands: 19.2 is the second cell of line 19.
* "words" are the words of that line that are the answer, and no more of the line: asked for the scenario, its name alone. From the line "In the High Demand scenario, emissions peak in 2030" the scenario is "High Demand". Add no word and change no letter.
* Where the form below shows a list "found", name each answer in it on its own, such as two scenarios; where no line says one, it stays empty.

Answer with exactly one JSON object on one line, with no text or code block before or after it. No Backticks! In this form:
{{example}}

<!-- with: value -->
The question is about the value under "value": its words and its address. "passage" shows the value's line, in a table with the table's title, head, the notes under it and the rows its row is indented under, in text with the sentences before and after it.
* The answer stands in a line about THIS value: its own line, the head of its column, the title of its table, a note under it, the row its row is indented under, the sentences around it or the heading of its section.
* Words that only repeat the value are no answer: asked for the scenario of the region "Asia", "Asia" is the value, not its scenario.

<!-- with: list -->
<!-- way: answer_with=address -->
"list" holds the works this publication names, each under its number, 1 this publication itself. "entry" is the number of the work whose result the value is, and "at" the address of the shown line that shows it: a line or heading naming that work's study, model or authors, or for this publication words such as "this study", "we" or "our scenarios". The answer has no "words": the line is what shows the work. Where no shown line shows whose result the value is, "entry" is 0.
<!-- way: answer_with=quote -->
"list" holds the works this publication names, each under its number, 1 this publication itself. "entry" is the number of the work whose result the value is, and "quote" the shown line that shows it, character for character: a line or heading naming that work's study, model or authors, or for this publication words such as "this study", "we" or "our scenarios". The answer has no "words": the line is what shows the work. Where no shown line shows whose result the value is, "entry" is 0.
<!-- /way -->

<!-- with: work -->
The question asks one detail of the work under "work": another work this publication presents, compares, reviews or cites, which one of the shown lines names. "field" says what the detail is for this publication itself; here it is asked for that work: its title, its year, its organisation or its short name, as a shown line prints it for the work, such as the work's entry in a list of references. What a line prints for this publication or for a different work is no answer.

<!-- with: field -->
"field" is the value's field with what it means ("means").

<!-- with: known -->
"known" says what is read about this value already, in the publication's words.

<!-- with: headings -->
"headings" are the publication's headings up to the value's place, its own last, under the letter H.

<!-- with: title_page -->
"title_page" are the first lines of the publication's first page, under the letter T.

<!-- with: settings -->
"settings" are what this publication settles for all its values, under the letter F. They hold for this value too where they speak about it.

<!-- with: more -->
"more" fetches pieces a shown line points to or that you still need, such as "see figure 12" or the list of references: {"get":"next"} the piece after the one shown, {"get":"previous"} the one before, {"get":"item","id":"p17_img1"} the table or figure a line names as "[p17_img1 ...]", {"get":"search","pattern":"baseline"} the pieces a pattern stands in, {"get":"similar","text":"..."} the pieces closest to a sentence, written as the publication would print it, never as a question. What you fetch is shown to you in the next request.

<!-- with: get_image -->
{"get":"image"} under "more" asks for the picture of the figure the value stands in, {"get":"image","id":"B"} for the picture of the figure under letter B: where the figure's lines do not say the answer but its picture shows it, such as the colour of a legend entry or the part of a bar. The question is then asked again with the picture; the answer is still a shown line, such as the legend line of that colour.

<!-- with: get_region -->
With "region":[left,top,right,bottom], each from 0 to 1000 of the picture's width and height, only that part comes, enlarged and sharper, such as {"get":"image","region":[0,700,1000,1000]} for a legend in its lower third.

<!-- with: get_section -->
{"get":"section"} under "more" fetches the section the value stands in, from its start, {"get":"section","id":"B"} the section of the piece under letter B, {"get":"section","id":"p17_img1"} the section that table or figure stands in: where a setting such as the unit or the scenario of all its numbers may stand at the start of the section.

<!-- with: image -->
The picture of the figure under "image" ("passage": the figure the value stands in) is attached. Read in it what its lines do not say, and answer with the shown line that names it, such as the legend line of the colour.

<!-- with: image_region -->
The picture shows only the part under "image_region" (left, top, right, bottom, from 0 to 1000 of the figure's width and height), enlarged.

<!-- with: passages -->
"passages" are further pieces of the publication you asked to see, each under its letter, with its kind, page and title.
