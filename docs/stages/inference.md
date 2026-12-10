# Asking the corpus

## Purpose

`docpipe.inference` is the query side of the pipeline. Stages 1 through 6
(see [How the parts fit together](../pipeline.md)) build a corpus once,
offline, mostly on a GPU; this package answers a question against that
finished corpus, one turn at a time, with no GPU work. Its
entry point is `answer_question()` in `answer.py`: a caller hands it a
task, a document id, a set of scopes and a `Corpus` (see Data model),
and receives an answer, the citations it stands on, how many statements the
model made and how many of them stood, and follow-up bookkeeping.
`answer_question` is called directly from two places: the Streamlit app
documented on [the chat over the corpus](./app.md), and
the chat's drawing (`chatflow`), which runs the comparison as a loop over
the documents, one `answer_question` each. A document id of `None` asks the whole corpus. Nothing here imports a
UI toolkit.

A question answered here is not the same finding as a value the
extraction stage (see [Extraction](./extraction.md)) writes to its
harvest: extraction reads a document once, exhaustively, against a closed
spec and stamps what it verified, while this package grounds each
statement of one free-text answer in a quote checked against its passage at ask
time. A second answer
path exists once the extraction stage's `--serialize` step has written a
plan's numbers as a graph (see [The knowledge graph](./graph.md)):
the chat's drawing reads that graph directly with the steps of the
graph route (`graph_plan`, `graph_coordinates`, `graph_build`, `graph_query`,
`graph_values`; the library of `kg_route`), with no retrieval or free-text
generation. A third path reads the harvest itself:
`values_route` finds the values the harvest holds for a question, by meaning
among the vectors `docpipe values-index` made of them (`answer_from_index`)
or, where there are none, by turning the question into a parameter and the
coordinates it names (`answer_from_values`), and the harvest's steps of the
drawing (`values_answer`) answer the question from the passages those values were read from (see
Method).

## Position in the pipeline

| | |
|---|---|
| **In** | The read-only corpus SQLite database and global FAISS index stage 6, chunking (see [Chunking, embedding, database](./chunking.md)), wrote; the source PDF; the profile's wording and prompts; and, where configured, the word index beside the database, a harvest
directory and the vectors of its values beside it (`docpipe values-index`), the graph stage's Turtle file (see [The knowledge graph](./graph.md)) and a code-execution sandbox. |
| **Out** | A per-turn result dict, plus one appended row per turn in a request-log database apart from the corpus; the corpus is never written. |
| **Resumes on** | Nothing. There is no batch and, by design, no answer cache (see Failure modes). |
| **Needs** | A model endpoint (`LLM_PROVIDER`, `LLM_BASE_URL`; see [the provider layer](./providers.md)); a query embedder supplied through `Corpus.embed` (this package runs no embedding model); optionally `CODE_EXEC_URL` and a profile's knowledge-graph hooks. |

This package sits downstream of stage 6, the last stage to write under
`results/` (see [How the parts fit together](../pipeline.md)); it has no
stage after it in the batch chain, a terminal, on-demand read path.

One turn, start to finish, as the package's default drawing asks it (the chat
runs a turn from a drawing, `chat.json`, which may order, repeat or branch these
steps differently; see [the chat over the corpus](./app.md)):

```mermaid
flowchart LR
    task[Task text] --> anchor[Search anchor: a HyDE sentence]
    anchor --> embed[Query embedding]
    embed --> retrieve[Retrieval: FAISS sub-index for the document]
    retrieve --> batch[Token-budgeted batches]
    batch --> statements[Statements, each with its own quote or reading]
    statements --> check[Check of each statement against its passage]
    check --> answer[Answer: the statements that stood, each with its citation]
```

## Method

### Building the query item and its search anchor

`answer_question` (`answer.py:155`) picks one of three modes: `image_only`
searches on an uploaded image alone, an image with text adds a
caption-style anchor, and text alone anchors on the plain task
(`answer.py:215-235`). The anchor, `llm_client.make_search_phrase`, is a
HyDE-style construction: a short hypothetical passage written as it
would appear in the corpus, not a question. Whatever non-empty phrase the
model writes is used as the anchor; the function falls back to the raw
task text only where its request stayed unreadable (see Reading a model's
reply) or the phrase came back empty, and it never raises
(`llm_client.py:499-536`). Either way the turn's faults say so. The same call
sets `recheck`, true only when the model marks the task a repetition and
history is non-empty (`llm_client.py:533`); when true, `answer_question` walks
history backward, folding every `(owner_kind, owner_id)` pair each turn
examined into one exclude set, stopping at the first non-recheck turn
(`answer.py:244-250`).

### Retrieval narrowed to one document

`faiss_store.retrieve` rebuilds a small in-memory `IndexFlatIP` from the
document's own candidate vectors (`build_subindex`,
`faiss_store.py:60-94`), reconstructed out of the one global FAISS index
stage 6 wrote; no per-document index exists on disk. The vectors are
pieces of their owner ([chunking](chunking.md)), so several vectors, a table's
text and picture vectors among them, can surface for one owner; dedup after the
search keeps the best-scoring one per `(owner_kind, owner_id)`
(`faiss_store.py:308-365`), and the owner counts with its best piece. A hit
carries that piece as `piece` (`piece`, `part`, `page`, `first_line`,
`last_line`, `embedding_type`; `db.pieces_of`), and a citation names that piece's
page. `top_k` counts passages (owners), not vectors: `retrieve` asks the
sub-index for more vectors, four times as many each round, until `top_k` owners
have a hit or the sub-index is exhausted, and `rank_prepared` and `fuse_prepared`
count owners against `top_k` and the cut in the same way. Results are capped at
`TOP_K` passages.

### Searching by word as well, and over the whole corpus

Retrieval is `hybrid.retrieve`. By meaning it is the document's own
sub-index as above or, when no document is named, a search of the global
index. By word it asks the word index (`lexical.py`) where there is one: an
FTS5 file beside the corpus database, `<name>.lexical.db`, built from it by
`docpipe lexical DB` and never written into it. A vector search is weak
exactly where a question is most specific, a name, an abbreviation, a number
or a place, and a word index is not. The two rankings are merged by
reciprocal rank: a passage's score is the sum of 1 / (k + its rank) over the
searches that found it, because a cosine and a BM25 score share no scale. The
weight k is 60 (`hybrid.RRF_K`) unless the chat's search step sets `fuse_k`.

The index notes a digest of the passages it was built from: the kind, id,
document, title and text of each. A database that has since changed makes it
stale, and a text rewritten in place does too, which a count of passages would
not see. A stale index is not asked, since a hit for a passage that no longer
exists would be worse than none (`docpipe lexical DB --check` says which it
is). The index is built beside the old one and put in its place whole; where
that fails, because a program such as the chat holds the old file open, the
build says so, removes what it built and leaves the old index as it was.
Without an index, or for a question that is an image, the result is the search
by meaning alone. `INFERENCE_LEXICAL=0` turns the word search off.

All words of a question are searched, none left out. The words are lowered and not case-folded: the index folds what
it stores itself and keeps a sharp s, which case-folding would write as "ss".
The word search asks for more than `top_k` passages (the overfetch factor times
`top_k`, and the passages already examined besides; the factor is `OVERFETCH`, 8,
unless the search step sets `overfetch`), because what an earlier turn read
and what an older version of a document says are taken out afterwards and
would otherwise use up the places. The search by meaning over the whole corpus
asks the global index for that many times `top_k` vectors, since several of
them are one passage, held to `MAX_FETCH` (4096, or the step's `max_fetch`); it asks again, four times as many up
to the same cap, only while fewer than `top_k` passages came out. The ids it
gets back are looked up in the database in parts of `LOOKUP`, under the number
of values a statement may carry.

Over the whole corpus only the current version of a document answers, so two
editions of one plan do not put two numbers for one place into one answer, and
every source says whose it is: the label the caller gives its document, or,
where there is none, the name of the document's file without its ending
(`_whose`).

### The page index

`docpipe/inference/pages.py` builds a third index beside the vectors and the
words, for the harvest's search (owner decision 2026-11-17, from the literature
on searching the page image directly; rule `search_pages` of the extraction
stage). Where the transcription of a map or a chart does not hold a detail, the
page does. The index embeds the image of each page of each document with the
corpus's multimodal embedder, so that a search sentence embedded as the harvest
embeds it lies in the same space as a page. It is two files beside the corpus
database and built from it, never written into it, as the word index is:
`<name>.pages.faiss`, one vector for each page, and `<name>.pages.db`, which
document and page each vector is and the fingerprint. `docpipe pages DB` builds it
(pages are rendered at 150 dpi, the size the embedder scales them to anyway, from
the corpus's PDFs) and `docpipe pages DB --check` says whether it is missing,
stale or current.

Every page is a request of its own, and the build keeps as many open as the
embed step does (`EMBEDDING_BATCH_SIZE`): the next goes out the moment one is
answered (`docpipe.inflight.each`). A page is rendered when the stream takes
it, ahead of its request, in the render workers of Stage 2
(`rendering.render_png`, as many processes as `DOCPIPE_LAYOUT_RENDER_PROCS`
says, else the CPUs less two), each page the same PNG, byte for byte, as one
rendered in the process. Before 2026-12-01 the pages of a document were
rendered one after another in one thread, sent eight at a time, and the next
eight waited for the slowest; a page the embedder refused cost its eight. It
now costs itself, and the vectors keep the order of the documents and their
pages.

The fingerprint is a digest over the model, the render size and the documents the
corpus database names (file, size and page count). An index of another model, of
another render size or of other documents is stale, and a stale index is not asked:
a page of a document that has since changed, or a vector of another model, would be
worse than none, and the harvest searches without it and says so once. An embedder
that takes text only cannot embed a page; the build says so and writes nothing.
`PageIndex.search` gives the page numbers of a document closest to any of a list of
sentence vectors, and `passages_on` the sections, tables and figures that stand on
those pages. A found page backs no value: those passages only join the candidates
the reranker orders, and the reading still needs a line that holds the value.

### Packing sources into token-budgeted batches

The top `MAX_CHUNK_ATTEMPTS` hits are packed by `chunker.pack_chunks`
into batches under `ANSWER_CONTEXT_TOKENS` tokens each
(`chunker.py:100-122`), greedily, one oversized hit getting its own chunk,
never cut. Token counts come from the tokenizer
named by `LLM_TOKENIZER_ID` (one that is code of the model's repository
only with the rule `trust_remote_code`, `LLM_TRUST_REMOTE_CODE=1`, as for a run); a char/4 heuristic serves as an offline
fallback only, since German prose runs 3.0 to 3.5 characters per token,
denser than a flat divide by 4 assumes (`answer.py:313-318`).

The conversation of a follow-up is passed with all its turns and whole answers.
Where it no longer fits the model's window beside the rest, the turn is not asked,
its fault has the cause `conversation_too_long`, and the page says so (chat word
`conversation_full`). A reply that could not be read is shown back to the model
whole with what was wrong; where that does not fit the window, the request starts
anew with its cause named in one sentence (phrase `asked_anew`). This `again` is
shared with refinement, visuals and the context sentence (`docpipe/reading.py`).
Where the failed reply is shown whole as the model's own turn, the correction
names only the place and the message (phrases `syntax_shown`,
`outside_text_shown`), so the reply is in the request once. The chat's re-ask
shows no such turn (`echo=False`), so its correction quotes the reply.

Every fit check of the chat reserves the reply room actually asked for: after a
reply was cut off the room is doubled, and the request is judged with that room
(`_window_in_force`). A round of the answer loop whose code-run output does not
fit the window is not cut: the largest outputs are left out one after the other,
each replaced by one sentence with its size in characters and lines that asks the
model to print less (phrase `exec_too_long` in the inference phrases of each
profile), while the code and the older rounds stay. Where the round does not fit
even then, though the request without any round would, the turn ends with the
fault `conversation_too_long` and nothing more is sent.

### Several requests at once

The model requests of the chat share the places of one pool (`pool.py`,
`llm_client.get_client`): the model names of `LLM_MODELS` at `LLM_BASE_URL`
(`LLM_MODEL` alone where it is empty), each taking `LLM_SLOTS_PER_MODEL`
requests at once. The default is one place in all, and then there is no pool:
the client is the plain one and what could run side by side runs one request
after the other, as it did before. With more places every request goes through
the queue of the harvest (`docpipe/extraction/scheduler.py`): the oldest turn
first, one turn being one question, one comparison or one chat turn, and a
request sent ahead of being needed behind every other. A request goes to the
model with the most free places among those whose gate is open, and of those to
the one asked longest ago, so a request asked again lands on another model where
there is one. A 429 (or another status that means "not now") closes the gate of
the one model that sent it, for as long as `providers.governor` holds it; the
others go on, and the places of the closed one do not count until it opens.

What runs side by side:

- the documents of a comparison, one thread each;
- the harvest route and the document route of one turn, with the answer route
  automatic;
- the coordinate questions of the values and graph routes, after the parameter
  question (`kg_route.coordinates_of`);
- the focused read-offs of a turn;
- the halves of a batch whose reply was cut off;
- the batches of a turn, sent ahead (see below).

The query embedding stays one at a time: one lock in the app, and whoever waited
looks the vector up in the cache again. Each thread notes the requests that
stayed unreadable in a list of its own, and the lists are joined in the order of
the work (`llm_client.together`); the corpus connection is one per thread
(`db.PerThread`). Where one thread's work shows no stage of its own, because
several run at once, the page shows one spinner for all of them.

### Answering across batches, with computation and image requests

For each batch, `llm_client.answer_from_sources` asks the model for statements
(`replies.answer`; see Reading a model's reply). A statement is one claim with
its own basis and its own evidence, and the reply says whether the task is
completely answered by what was said already and these excerpts. The batch is
told what stood its check when it was started, as `prior`: the text of those
statements and nothing else, which is those of the batches before it unless it
was sent ahead (see below). It writes only new statements. What was
checked is carried forward as it was and the model never rewrites it; a
statement that was dropped is not in `prior` (`answer.py:328-329`,
`statements.texts`). Crops of up to `ANSWER_MAX_IMAGES` items go with the call,
so a chart value can be read, and `attached_images` says which of them made it
into the request. `code_exec.py` runs the calculation feature: when
`CODE_EXEC_URL` is set, `run_code` posts the model's Python plus the
context `answer._code_context` builds, `{"tables": [{"caption",
"markdown"}, ...]}`, one entry per table among the batch's sources
(`answer.py:81-96`); the sandbox service turns each key into a variable of
the code it runs (`docpipe/app/sandbox_service.py`), so the
`tables` the compute prompt names exists there, an empty list when the batch
has no table. The time limit of the calculation, the rule `code_timeout_s`, goes with the
code; the service runs for the smaller of it and its own maximum and answers
with the limit it used (`timeout_s`), and the client waits that limit plus the
rule `code_answer_wait_s`. It parses back `{"ok", "stdout", "stderr", "exit_code", "error", "timeout_s"}`
(`code_exec.py:27-62`), never raising (see Failure modes). The runs of one call
are numbered from 1 in the text that is fed back to the model, so that a
statement about a calculated number can name the run that printed it
(`llm_client.py:595-611`). An image requester may separately return a crop the
section text only points at, through `db.request_item`. Both draw one shared
round budget, `CODE_EXEC_MAX_ROUNDS` plus `REQUEST_IMAGE_MAX`
(`llm_client.py:836`); a repeated crop id stops the loop and forces an answer
(`llm_client.py:866-870`), and the last call of the budget has to answer: its
schema requires `statements` and offers no action. The batches are taken in in
their order, and the scan ends when a batch reports complete and at least one
statement has stood in the turn so far (`answer.py:387-388`); a batch that says
complete before anything stood does not stop it.

With more than one place for requests (see Several requests at once) the next
batch is not waited for. `pool.in_order` starts it while the one before is under
way, but only onto a place nobody is waiting for: it looks every 0.05 s whether
one is free, starts one batch per look, and never more than there are such
places. Such a batch is told what had stood when it was started, queues behind
every request that is needed now and takes its place in the queue as a needed
one only when the scan reaches it. The batches are taken in in batch order,
whichever came back first. Where the scan ends, or a turn fails, every batch not
yet sent is withdrawn (`Withdrawn`, which `_chat_json` neither retries nor notes
as a failed call); a batch already sent cannot be cancelled and holds its place
until it returns, and its reply is thrown away. A batch that was not taken in is
not examined, adds nothing to `examined` and leaves no fault: the faults of a
batch are added to the turn's only when it is taken in. With one place nothing is
started ahead and the batches run one after the other.

A batch that went ahead did not see what the batches before it said, so two
statements may say one thing from two sources. Only where a batch was taken in
whose `prior` is not what stood by then, and more than one statement stands, one
more request asks (`llm_client.repeats_among`, reply `repeats_reply`, prompt
`inference/repeats`): over the checked statements, numbered from 1, the model
names the later ones that only repeat an earlier one, as `{"statement", "of"}`.
`statements.repeated` reads the pairs; the earlier of two always stays, and a pair
that does not name two statements of the list, the earlier first, names no
repeat. The
statements named leave the answer before its citations are made and are counted
as `statements_repeated`, neither shown nor dropped. Where the request cannot be
read, it leaves a fault, `repeats_reply`, and every statement stays.

### What backs a statement, and what is shown

Each statement is checked on its own against the passage it cites, after its
batch was answered (`statements.back`, called at `answer.py:375-379`). Nothing is
checked beyond these rules:

| basis | the statement carries | it is shown only if |
|---|---|---|
| `text` | an `index` (the excerpt) and a `quote` | the quote stands, whole, in the excerpt of that index and is at least the rule `quote_min_chars` long (12 by default, the harvest's; `llm_client.grounded_quote`, `_quote_is_grounded`, `llm_client.py:269-280`) |
| `image` | an `index` of an attached crop, or the `block` of a crop the model asked for, and a `reading` | the crop was attached to this call, or is one the model asked for and got, and the reading is at least 8 characters, so background knowledge alone cannot count as evidence (`llm_client.visual_reading`, `llm_client.py:720-743`) |
| `computed` | an `index`, a `quote` of the inputs, and the `run` that printed the number | the quote stands in that excerpt, as for `text`, AND the run is one of this call that ended without an error; it is shown under its number in the turn (`statements.py:124-137`) |

A quote is matched without regard to case and white space, after one layer of
wrapping quotation marks is taken off, and against the excerpt it names only: a
quote that stands in another excerpt of the batch does not back this statement.
Whether a statement says what its quote says is reading, not a check. A crop
named by its block id is found with or without the brackets it was shown in.

A statement that does not stand is dropped, with one of five causes
(`statements.WHY`): `blank` (no text, a basis that is none of the three, or not
an object), `no_source` (the `index` is no integer, a digit written as text is
none, or it names an excerpt that is not in this batch), `quote`, `image` and
`run`. Every statement the model wrote is exactly one of shown, dropped and
repeated (see Answering across batches), so `statements_made` is
`statements_shown` plus `statements_dropped` plus `statements_repeated`, and all
four count statements, not batches and not citations.

What the reader is told is the count and nothing finer. The app puts one
sentence directly under the answer, "n of m statement(s) removed" in the
profile's words (the chat word `statements_dropped`), also where every statement was
removed; n counts the dropped statements and m every one the model made, the
repeated ones included. The cause per dropped statement goes to the process log at info level
(`answer.py:384-385`) and nowhere else; the request log keeps the two counts
(see Data model). A dropped statement is in no text a model or a reader is given
afterwards: it is not in `prior`, not in `answer_text`, and so not in the
history of a follow-up and not in what a comparison reads.

### The citations, the focused read-off and the answer

The citations are made of the shown statements (`statements.citations_of`): one
per distinct source, quote and run, numbered from 1, and each statement is given
the number of its citation. The quote is part of the key, so two statements from
one table with two quotes are two citations, and a reader checking the first is
not sent to the second. A calculated statement is a citation of its own for each
run it names. A crop the model asked for is a citation only where a statement
stands on it; `requested` lists every crop that was delivered all the same.

Every visual citation is then re-read in a focused, single-image call,
`llm_client.read_off_image`, for up to `READOFF_MAX_CALLS` citations per turn,
side by side: a first pass often misreads a chart (`llm_client.py:668-710`,
`answer.py:411-426`). The sentence of the focused call is the statement: it
replaces the text and the quote of every statement that stands on the citation,
and the model's first wording of it is not shown. A read-off that
cannot be made, because the crop cannot be read, its reply stayed unreadable or
its reading came back blank, leaves the reading the batch gave, and an
unreadable or blank reply is left in the faults.

`statements.assemble` writes the answer. One shown statement is a sentence
followed by its `[n]`; two or more are a list, one `- statement [n]` line each,
in the order they were made. A statement read off a picture has to say so: where
a visual statement does not carry the profile's chat word `readoff_marker` (compared
without regard to case), its `readoff_note` is added once, under the
answer and under `answer_text`.
`answer_text` is the same statements without list marks and numbers: what the
history of a follow-up and a comparison are given.

A JSON answer is one more call, `llm_client.format_as_json`, over `answer_text`
(`llm_client.py:920-941`, `answer.py:467-483`). The shape the user's task
describes in prose is written by that call, which can add or leave out, and
nothing checks what it wrote statement by statement. The citations stand under
it without numbers: the JSON has no marks to refer to, so each citation loses its
`n`. Where the call cannot be made, because the provider takes schemas only and
the user's shape exists only as prose (`providers.enforces_schema`: a hosted
provider, or `LLM_SCHEMA=all`), `format_as_json` returns `None` and notes the
fault `json_format: not_asked`; where its reply stays unreadable it raises
`ReplyError`, which the turn catches, with the request `json_reply` in the
faults. In both cases the answer stays the checked prose, `as_json` is `False`
and the citations keep their numbers. Every turn
is logged through `request_log.log_request` (`answer.py:504-509`).

### Reading a model's reply

Every request of the chat names the reply it asks for as a JSON schema
(`replies.py`: the search phrase, a closed question, a choice among values, the
answer, the focused read-off, the comparison, the repeats) and sends it as the
grammar of the request, its
`response_format`, on every provider (`providers.grammar`,
`llm_client._reply_format`, `llm_client.py:333-346`). `LLM_SCHEMA` has no say in
that. The one request with no schema, the JSON answer above, asks for a JSON
object and nothing more. Every request also carries `request_extras()`, the
reasoning fields every stage sends: `chat_template_kwargs` with `enable_thinking`
(`LLM_ENABLE_THINKING`, off by default), `reasoning_effort`
(`LLM_REASONING_EFFORT`, `low` by default) and `tool_choice` (`LLM_TOOL_CHOICE`,
`none` by default: no request gives the model a tool, and an agent endpoint must
not hand a request to tools of its own; `off` sends none).

The reply is read by `docpipe.reading` (`reading.read`), and read strictly: it
is exactly one JSON object and nothing else. No code fence and no `<think>`
block is stripped, no object is cut out of surrounding text, no bracket is
closed, and nothing is rescued from a reply that was cut off. The key the request needs has to be in the object
and of the kind its schema gives it (`replies.needs` says which: `statements`, a
list, for the answer, or `action` where the model may ask for a calculation or a
crop instead; `answer` of a closed question; `phrase`; `reading`; `comparison`; `repeats`;
`chosen`, a list, of a choice among values).
It has to be there also where its kind is any, as for the `answer` of a closed
question, so a reply without it is not read as "no answer" but asked again, and
ends as `ReplyError` with the cause `missing_key` where it stays missing.
A reply that cannot be read is classified by its cause: `cut_off`,
`reasoning_only`, `empty`, `no_object`, `syntax`, `outside_text`,
`not_an_object` or `missing_key` (`reading.CAUSES`, the harvest's own causes in
its order, held against each other by).

A reply that is not the object is asked again at once with its cause named
(`llm_client._chat_json`, `llm_client.py:380-430`): the same single user turn
with the profile's sentence for the cause appended, as one more text part where
the turn carries images, and no assistant turn echoed. There is no
pause for this. A failure of the call itself, a server that does not answer or
refuses the request, starts over from the original turn after a pause of two
seconds times the attempt number, at most ten, and none after the last attempt.
`LLM_MAX_RETRIES` is the number of attempts one request gets, whichever of the
two costs one. When they are used up the request ends with a `ReplyError`, a
`RuntimeError` that carries the last cause, the name of the reply asked for and
the attempts (`llm_client.py:161-178`). The sentences said back are the
profile's `prompts/reading/phrases.json` (see The profile's wording contract), spoken through
the profile the chat answers in, and in English in all three shipped profiles,
`kwp` among them.

A reply cut off at its token limit, and not the object, is not asked again as it
stands: `_chat_json` stops at once and `llm_client._ask` decides
(`llm_client.py:294-330`). Where the request can be made smaller, which is the
batch of excerpts of `answer_from_sources`, it is halved, the halves are asked
side by side, and what they say is joined, the second half's run numbers shifted past the first's, up to
the rule `chat_split_depth` (3) times. A single excerpt, a batch already halved that often and
every request that is no batch are asked again once with twice the tokens
(`LLM_MAX_TOKENS` doubled). If that is cut off too, the request ends as a hole
with the cause `cut_off`. A cut that was answered, by the halves or by the room,
leaves nothing in the faults; one that was not leaves one fault for its request.

A request that stayed unreadable is a hole and never "nothing found":
`answer_from_sources` then returns no statements, `complete` false and the cause
as `fault`, and the turn does not count that batch's sources as examined (see
Data model). The turn keeps a record of every request that ended without a reply
it could read, `llm_client.collecting()` (`answer_question` opens one, and the drawing's
comparison step one for its comparison call): a list of `{"request",
"cause"}`, the request being the name of its reply (`answer_reply`,
`search_phrase_reply`, `choice_reply`, `readoff_reply`, `comparison_reply`,
`repeats_reply`, `picked_reply`, `json_reply`, and of the drawing's output
boxes `schema_format_reply`, `reshape_reply` and `merge_reply`) or
`json_format`. So a caller that swallows the error of a request
still leaves a record: the search phrase falls back to the raw task, the
read-off keeps the reading the batch gave, the comparison comes back `None`. The
causes are `reading.HOLE_CAUSES` plus `not_asked` (`llm_client.FAULT_CAUSES`) and
`note_fault` refuses any other. A request that was read but came back blank is
noted `wrong_shape`: an empty search phrase, a read-off with a blank reading, a
blank comparison. A choice among values that names an id outside its list on every
attempt is noted `wrong_shape` too, and chooses nothing. A server that refuses a request is not told from one that does
not answer; both are `not_served`, so the chat never notes `refused` or `error`.

### The profile's wording contract

Every phrase and label the loop wraps around the model comes from the
active profile through `wording.py`. The sentences are a file of the profile,
`prompts/inference/phrases.json`, laid over the file of the profile it extends
(`docpipe/phrases.py`); `phrases()` checks the result against `REQUIRED`, a
frozenset of 33 keys. `llm_client.py` calls `phrases()` on first use
(`llm_client.py:108-110`), so this package imports with no active profile.
A lookup with none does not fail: `wording.chat_profile` is the one place
that falls back, to the built-in `default` profile, for the phrases, the
read-off pieces and, through `llm_client._prompt`, every prompt, and it logs one
warning per process that names the profile. A profile that is named is never
replaced. `prompts.load` and `require_profile` are untouched, so the stages
that write a corpus still stop without a profile and only the chat answers on
the built-in one.

The loop loads twelve prompts, `llm_client.PROMPT_IDS` (`llm_client.py:67-82`), all
under `inference/`: `phrase`, `chunk_qa`, `image_phrase`, `answer_head`,
`answer_tail`, `json_format`, `compare`, `repeats`, `pick_values`, `compute_hint`,
`image_hint` and `readoff`. The answer prompt is `answer_head` and `answer_tail`, with
`compute_hint` added where a sandbox is configured and `image_hint` where crop
requests are on. The chat loop stays single-turn (a gateway agent rejects a JSON
assistant turn), so owner decisions 2026-11-07 changed only the texts:
`compute_hint` and `image_hint` no longer describe the next turn, the formats
of a computed statement and of an image read-off moved into the
`compute_guide` and `image_guide` phrases (in the sentence files of the
built-in profile and of the two profiles), and `readoff` and
`answer_tail` no longer refer to a later answer. The prompts themselves state
the shape of the reply: no separate prompt splices an answer format into them, none corrects a reply, and
none revises an answer. The sentences that tell a model what was wrong with a
reply that was not the one object are not in `prompts/inference/phrases.json` either. They are
the profile's `prompts/reading/phrases.json`, the file
`docpipe/reading.py` reads and that refinement, the visuals stage and page transcription
use as well. `reading.REQUIRED` names its thirteen sentences (`shape_rule`,
`reasoning_only`, `empty`, `no_object`, `syntax`, `outside_text`,
`not_an_object`, `key_missing`, `key_not_a_list`, `key_not_text`, `asked_anew`,
`syntax_shown`, `outside_text_shown`), and a profile
lays its file over the one of the profile it extends, entry by entry
(`reading.phrases`, `phrases.table`). The three stages check the sentences before
their first request. The chat does not: it reads the sentences when a reply was not
the object it asked for, and a profile that lacks a sentence fails there with a
`LookupError` naming it.

### The knowledge-graph route

The graph route (see Purpose), run by the chat's drawing as steps, is offered once the
extraction stage's `--serialize` step has written a plan's numbers as a
Turtle graph. `hooks(profile)` reads a profile's SPARQL query,
coordinate axes, loaded spec, plan-IRI lookup, value-binding builder,
and trust/reason wording, returning `None` where `kg.VALUE_QUERY` is
absent, so `scenarios` gets no route at all (`kg_route.py:97-124`).
`to_coordinates` asks one closed
question per axis over the spec's own vocabulary, side by side once the parameter
is known (`coordinates_of`), through
`llm_client.choose` in the drawing's graph step (`llm_client.py:433-457`,
`chatflow.py:2318-2320`); an answer outside the vocabulary leaves the axis
unbound (`kg_route.py:179-221`), and the route proceeds only once a
coordinate lands on one of the deciding axes, quantity, scenario or
year (`DECIDING_AXES`, `kg_route.py:63`) or those the graph step's setting `axes`
names (`kg_route.answerable`; empty: any axis at all). It runs the profile's SPARQL over a pyoxigraph
store (`load_graph`, `run_query`; the bound coordinates open the pattern as
one `VALUES` row of terms pyoxigraph writes, so a value is never spliced into
the query as text). On the corpus graph of 499,688 triples it loads in about
2 s and answers in under a second, where rdflib took 39 s and 83 s. It reads a
value's evidence and trust from the serializer's comment lines,
recovered from the raw Turtle text (`kg_route.py:153-176`); a value with
no trust comment withholds the whole answer (see Failure modes, and
[How much of a value the run can stand
behind](../contract/trust.md)). Every decline is one of five closed
tokens, `REASONS` (`kg_route.py:59`) (see Failure modes); the steps after the
plan set four of them, the fifth, `no_graph`, is set by the drawing's
`graph_plan`.

### Numbers from the harvest

`values_route`, called by the app beside the search of the documents (the two
run side by side; see Several requests at once), needs no graph and no query
of the profile: the harvest and the spec are enough, so it works for every
profile that has both, over one document or all of them. It finds the values
in one of two ways.

By meaning (`answer_from_index`), where the harvest has its vectors
(`values_index.py`). Every value has one line of words (`entry_text`): whose it
is (`Catalog.name` of its document), what it is a number of with its
coordinates, the number as the plan writes it with its unit, and the title of
the passage it stands in. `docpipe values-index HARVEST` embeds the lines into
`<harvest>.values.db`, a SQLite file beside the harvest and never written into
it, with one vector per different line filed under a digest of the line: a
line that stayed keeps its vector through a new harvest, and a build that
stopped goes on from `<index>.building`. Where the embedder sends each line as
a request of its own (the messages form), the lines go out as one stream
(`inflight.batches`), and the next are out while a batch is written; a line
that was not embedded fails the build, as a failed batch did. `--check` says whether the index is
`current`, `stale` or `missing`. A turn embeds the question's search anchor,
the sentence the documents are searched with too (`make_search_phrase`), and
puts the values of the selected document, or of all, with the nearest lines
before the model as a list of `{id, text}` entries, as long as it fits
`ANSWER_CONTEXT_TOKENS` (the nearest line is always in) and holding only the
levels the caller's worst trust level leaves. `llm_client.pick_values` has the
model choose among them by id (prompt `inference/pick_values`): the ids are
the grammar of its reply, an id outside the list is asked again with the
profile's `pick_outside` sentence, and a reply is never cut down to the ids
that are right. When the attempts are used up, nothing is chosen and the
turn's faults say so (`picked_reply`). No word of the question has to land on
an entry, and no closed question is asked. An index with a value that has no
vector, or vectors of another embedding model, is stale and is not asked: the
log says so, once, and the closed questions answer instead.

By closed questions (`answer_from_values`), for a harvest without a current
index. The question is turned into a parameter and the coordinates it names,
one closed question each over the spec's own lists (the parameter first, then
the coordinates side by side), asked with the same `llm_client.choose` and the
`kg/coordinate` prompt as the graph route; the parameter is asked with
`parameter_question` where the caller gives one (the chat gives the profile's
`chat_parameter_question`), because the spec's own asks what a number in a
source is. An answer outside a list leaves that coordinate open, and an open
coordinate narrows nothing; a question that names no parameter is not one for
this route, and the caller searches the documents.

Either way what is shown is what `docpipe/serve/values.py` holds for the
values, as it holds them (see [handing the values on](./serve.md)), limited
only by the caller's worst trust level and, on the closed questions' way, by
its count.

The harvest's steps of the drawing answer the question from those values: they
fetch the passage each was read from (`db.fetch_owner_content`, each
passage once, an unknown one skipped) and runs the answer half of a turn
over them (`_answer_hits`, which a document turn runs over its search
hits), so the statements, their check and the citations are the same.
Values without a passage ask no model. `values_route.used_values` names the
values the answer stands on: a statement quotes the value's quote, or a part
of it that names the value as the plan writes it (`value_raw`); sharing a
passage is not enough, because a table of twelve carriers is one passage.

### Comparing several documents

The chat's drawing asks the same question of up to
`COMPARE_MAX_DOCUMENTS` documents (`config.py:63`); documents beyond the
cap are named in `dropped`, not silently left out (`chatflow.py:2376-2383`).
The documents run side by side, in one turn, and the page shows one spinner for
all of them and no stage per document. Each document keeps its own retrieval, its
own statements and its own counts and
faults: a row is one `answer_question` result with its `document_id` and `label`.
Once at least two produced an answer, that is, kept at least one statement that
stood its check, `llm_client.compare_answers` compares the finished prose, given
only each label and its `answer_text`, so that a dropped statement cannot reach
it, and never a source passage (`compare.py:51-62`, `chatflow.py:2406-2411`). The
comparison call is not told why a row has no answer: it gets `None` for a row
whose replies could not be read as it does for one whose statements all failed.
The result's own `faults` holds the requests of that call that stayed unreadable.
A document that answered nothing keeps its row (see [What a coordinate's state
means](../contract/states.md)); the app says on that row whether its replies
could not be read or nothing stood (see [the app](./app.md)).

### Measuring the chat's search against a harvest

`scripts/chat_search_recall.py HARVEST_DIR [--profile P] [--db DB] [--index
INDEX] [--whole-corpus] [--documents N]` counts how often the chat's search puts
the passage a harvested value was read from, and the page it starts on, among
its hits, and answers nothing. The harvest's two checks already say that
passage carries the value, which is a target nobody has to judge. For each
accepted value the script puts the spec's label of the value's parameter, and
only that, to the chat's own search path: the search sentence the model writes,
its embedding and the hybrid search over the scopes the index holds
(`answer.search_hits`, taken out of `answer_question` so that the chat and the
script share one definition). It counts the passage and the page among the first
`MAX_CHUNK_ATTEMPTS` hits (10 by default) and among all the up to `TOP_K` (50),
split by how the harvest came to read the passage, as far as its trace says:
found by a search of its own (the plan listed it as a retrieval hit), found by
structure (the plan listed it so), not in the plan (no plan event of its
document lists it, for instance a passage the model asked for after the plan,
which a search found as well) and no plan in the trace. A search sentence equal
to the question means the model gave none and the chat's own fallback searched
with the question; that is counted and said. Values the measurement cannot
speak about are counted apart and named: a value with no address, one whose
parameter has left the spec, and one whose passage is not in the database under
its document. The database's ids are counters, so after a rebuild run
`python -m docpipe.extraction.identity` first or a value's passage is another
one. The script needs the model server and the embedder, opens the database and
index read-only and does not cache vectors, so it measures the embedder
configured now.

## Data model

`Corpus` (`answer.py:38-55`) is the bundle every turn works on, a
dataclass this package never builds:

| field | holds |
|---|---|
| `conn` | the read-only corpus connection, opened by `db.connect_readonly` |
| `index`, `id_to_pos` | the global FAISS index and its faiss_id-to-position map |
| `embed` | a callable, a query item to `(vector, came_from_cache)` |
| `resolve_image` | a callable, a stored image path to a readable path or `None` |
| `log_conn` | an optional connection to the request-log database |
| `lexical` | the connection to the word index beside the vectors, or `None`: the search is then by meaning alone |
| `document_label` | a callable, a document id to what a reader calls the document; asked only when the whole corpus is searched, where `_whose` falls back to the file's name |

`answer_question()` returns one dict per turn, every key fixed in the
function's own docstring (`answer.py:160-188`, the dict built at
`answer.py:200-206`):

| key | holds |
|---|---|
| `answer`, `answer_text` | the final answer and the prose kept for follow-up; both `None` when no statement stood. `answer` is one statement as a sentence, two or more as a list with `[n]` marks, or the JSON where the JSON step ran; `answer_text` is the same statements without list marks and numbers |
| `statements` | the statements that were shown, as dicts: `text`, `basis`, `index` (`None` for a crop the model asked for), `block`, `owner_kind`, `owner_id`, `quote`, `visual`, `computed`, `run` and `citation`, the number of its citation; empty where none stood |
| `statements_made`, `statements_shown`, `statements_dropped`, `statements_repeated` | what the model wrote, what stood its check and stayed, what did not stand, and what a batch sent ahead said again after an earlier one, counted in statements; made is shown plus dropped plus repeated |
| `citations` | the accepted citation list, below |
| `n_findings` | the number of accepted citations, `len(citations)`: distinct sources, quotes and runs, not statements |
| `faults` | the requests of the turn that stayed unreadable, `[{"request", "cause"}]` (see Reading a model's reply); with no statement made and a fault on `answer_reply`, the sources were not read, which is not that nothing stood in them |
| `as_json` | the caller's request for a JSON answer, set back to `False` where the JSON step did not happen: the answer is then the prose, and `faults` holds the cause |
| `phrase`, `recheck`, `n_excluded` | the search anchor, whether this is a recheck, and how many prior sources it excluded |
| `n_hits`, `n_batches`, `examined` | retrieval and batching bookkeeping; `examined` feeds a later recheck's exclude set and holds only the sources of batches whose reply was read (and of crops the model asked for and got), so a re-check after an unreadable reply reads them again |
| `compute`, `requested` | the sandbox runs made (`{"code", "output"}`, numbered from 1 in the turn), and the block ids of delivered crop requests |
| `cache_hit` | whether the query embedding came from `query_cache` |

One citation carries `db.fetch_owner_content`'s fields (`db.py:254-335`)
plus what `answer.py` adds:

| field | holds |
|---|---|
| `owner_kind`, `owner_id` | `section`, `table` or `figure`, and that row's id |
| `title`, `text` | the resolved title and body; a section's placeholders are annotated with their caption, a table's or figure's body is unchanged |
| `page_number`, `image_path`, `section_number`, `section_title`, `document_id` | citation/scoping fields; `image_path` relative to `IMAGE_ROOT`, `None` for a section |
| `caption_stored`, `section_id`, `block_id` | table/figure owners only: the stored caption before title resolution, the section's id, and the block id (`db.py:320, 324-325`) |
| `quote`, `visual` | the accepted quote or reading, and whether it was read off an image or a crop the model asked for; added by `statements.citations_of` |
| `computed`, `run` | whether it backs a calculated value, and the number in the turn, from 1, of the run that printed it (else `None`) |
| `n` | the number the `[n]` marks of the answer refer to, from 1; a JSON answer has no marks and its citations have no `n` |

The graph route's steps give `{route, reason, values,
coordinates}` (`chatflow.py:2353-2371`, `kg_route.py:313-316`): `route` is `"kg"` or `"rag"`,
`reason` one of `REASONS` or `None`, `values` one dict per matching row
with its `evidence` and `trust`.

Two more SQLite files stay apart from the corpus: `request_log.py`'s
`requests` (`request_log.py:33-50`, one row per turn: `plan_id`,
`query_text`, `mode`, `scopes`, `latency_ms`, `n_hits`, `n_citations`,
`n_statements`, `n_dropped`, `answer_hash`, `error_message`, `cache_hit`), and
`query_cache.py`'s
`query_cache` (`query_cache.py:24-30`: `query_key`, a sha256 of the embedding
model, the vector size, the query mode, text and image bytes, `vector`,
`created_at`; the model and the size default to the configured ones, read at
the call, so a vector of another model is never found for the same question
and entries written under the older key match nothing and are embedded
again). `plan_id` is
the document the question asked and is empty for a question to the whole
corpus. A log made when every question named a document refuses such a row, so
opening it brings it forward: the table is made again and every row is carried
over under its own id (`request_log.py:65-82`). `n_statements` is what the model
made in the turn and `n_dropped` how many of those did not stand their check,
both counted in statements. A row that did not count them, a turn that found no
hits and every row written before the columns existed, holds `NULL`, which says
"not counted" and not "none". A log made before the columns existed gets them
when it is opened (`request_log.py:85-92`, `ALTER TABLE ... ADD COLUMN`) and
keeps its rows; the oldest table gets both migrations in one open.
What `error_message` holds is under Failure modes.

The logged `cache_hit` column is not the turn's own value: `_log` always
calls `request_log.log_request` with `cache_hit=False` (`answer.py:504-509`),
so a persisted row never reflects the returned dict's `cache_hit` key.

## Configuration

Every name is read once, at import, from `docpipe/inference/config.py`
unless "where" names another file: env vars and module constants only,
nothing tied to a host name or shared drive. The model's provider is one more
setting, `LLM_PROVIDER` (see [the provider layer](./providers.md)). The
settings of the app itself, the harvest, the decisions file and
`INFERENCE_LEXICAL`, are on [the app page](./app.md); `docpipe config --stage
chat` lists them all.

| name | kind | default | effect | where |
|---|---|---|---|---|
| `LLM_BASE_URL`, `LLM_MODEL` | env vars | `http://localhost:8000/v1`; `Qwen/Qwen3.5-122B-A10B-FP8` | the endpoint every call reaches; the model name per completion | `config.py:19-20` |
| `LLM_MODELS`, `LLM_SLOTS_PER_MODEL` | env vars | empty (`LLM_MODEL` alone), `1` | the model names at `LLM_BASE_URL` the chat may ask, comma-separated, and how many requests each takes at once; one place in all is the plain client and one request after the other (see Several requests at once) | `config.py:22-27` |
| `LLM_API_KEY`, `LLM_TIMEOUT` | env vars | `EMPTY`, `180` s | bearer key and client HTTP timeout | `config.py:21, 28` |
| `LLM_TEMPERATURE`, `LLM_MAX_TOKENS` | env vars | `0.1`, `2048` | sampling temperature and `max_tokens` per completion; a request that cannot be split and was cut off at the limit is asked once more with twice the tokens | `config.py:29-30` |
| `LLM_TOKENIZER_ID` | env var | equal to `LLM_MODEL` | tokenizer for token-budget accounting | `config.py:33` |
| `LLM_TRUST_REMOTE_CODE` | env var, rule `trust_remote_code` | off | load a tokenizer that is program code of the model's repository, as its server does | `providers/__init__.py` (`trust_remote_code`) |
| `LLM_MAX_RETRIES`, `LLM_STUB_MODE` | env vars | `4`, off | attempts per request after an unreadable reply (asked again with its cause) or a transport error; canned replies with no endpoint call | `config.py:37, 39` |
| `LLM_ENABLE_THINKING`, `LLM_REASONING_EFFORT`, `LLM_TOOL_CHOICE` | env vars | off, `low`, `none` | the fields every request carries as `extra_body`, as in every stage; read at the call | `llm_preflight.py:105-139` |
| `LLM_SCHEMA` | env var | `auto` | no say over the grammar of the chat's requests, which is always sent; with `all`, as with a hosted provider, the user's own JSON shape is not asked for | `providers/__init__.py:68-72` |
| `chat_split_depth` | rule | `3` | how often a batch of excerpts whose reply was cut off is halved (it was the module constant `SPLIT_DEPTH`) | `llm_client.py` |
| `chat_backoff_most_s` | rule | `10` | the most seconds the chat waits before it asks again after an unreadable reply; the wait grows by 2 s per attempt up to this | `llm_client.py` |
| `SCOPE_*` (6), `SCOPE_TO_EMBEDDING_TYPES`, `ALL_SCOPES`, `VISUAL_SCOPES` | module constants | 6 fixed strings, e.g. `"Body text"` | the `scopes` vocabulary, its embedding-type map, and the visual-only subset `scopes_are_visual` (`answer.py:69-71`) checks | `config.py:80-106` |
| `TOP_K`, `MAX_CHUNK_ATTEMPTS` | env vars | `50`, `10` | candidates kept per retrieval; sources examined per turn | `config.py:44, 46` |
| `ANSWER_CONTEXT_TOKENS`, `ANSWER_MAX_IMAGES` | env vars | `10000`, `4` | token budget per answer batch, and per list of harvested values the model chooses among; crops attached to one answer call | `config.py:49, 52` |
| `ANSWER_IMAGE_MAX_SIDE`, `READOFF_IMAGE_MAX_SIDE` | env vars | `1280`, `1600` | crop downscale side, answer call and read-off | `config.py:53, 66` |
| `REQUEST_IMAGE_MAX`, `READOFF_MAX_CALLS` | env vars | `2` (`0` off), `3` | crop requests per batch; focused re-reads of an image value | `config.py:59, 65` |
| `COMPARE_MAX_DOCUMENTS` | env var | `5` | documents one comparison may ask | `config.py:63` |
| `CODE_EXEC_URL` | env var | empty | sandbox address; empty means off | `config.py:71` |
| `CODE_EXEC_TOKEN`, `CODE_EXEC_TIMEOUT` | env vars | empty (or `KWP_SANDBOX_TOKEN`), `45` s | bearer token for the sandbox, and the rule `code_timeout_s`: the time limit one calculation is sent with, waited for plus the rule `code_answer_wait_s` (30 s) | `config.py:72-73` |
| `CODE_EXEC_MAX_ROUNDS` | env var | `2` | sandbox runs per batch, shared with `REQUEST_IMAGE_MAX` | `config.py:75` |
| `COORDINATE_PROMPT_ID`, `DECIDING_AXES` | module constants | `"kg/coordinate"`, (quantity, scenario, year) | the axis-question prompt id and the axes that gate the graph route, where the graph step's setting `axes` names none other | `kg_route.py:47, 63` |
| `MIN_SCORE`, `MAX_LINES` | module constants | `55.0`, `10` | fuzzy-match floor and highlight-rectangle cap for a located quote | `pdf_locate.py:27-28` |

## Failure modes

An empty hit list is logged as "No hits" and `answer` returns `None`
before the answer is asked for (`answer.py:268-271`). Where hits exist and no
statement stood, `answer` comes back `None` too, and three different things end
a turn there, told apart in the request log's `error_message` and to the reader
(`answer.py:439-459`):

- `No statement backed (n of m statements dropped)`: statements were made and
  none stood its check. The app says that nothing backs an answer.
- `Reply unreadable: n request(s): request: cause`: no statement was made and an
  answer request stayed unreadable, so the sources were not looked at. The app
  says that the model's replies could not be read, with the causes, and does not
  say that nothing is in the sources.
- `No statement made`: the model's replies were read and held no statement. That
  is an honest miss and no fault; the app says that nothing backs an answer.

The requests that stayed unreadable besides, and all of them where an answer
exists, follow as `; n request(s) unreadable: request: cause, ...`, a kind
counted with `xN` where it happened `N` times. An unreadable batch beside
dropped statements stays in that line. An unknown or missing crop id
comes back `None` and is logged (`answer.py:99-127`); a repeated id stops the
loop and forces an answer (`llm_client.py:866-870`).

`pdf_locate._have_deps()` checks once for PyMuPDF and rapidfuzz and logs
an error (`log.error`) if either is missing; when it fails, quote
location is off for the whole run and every citation loses its
highlight rectangles (`pdf_locate.py:41-64`); the chat's page expander then
says the quote was not located, as it does for a quote that is not on the
page. Every call into PyMuPDF (`page_words` and the app's own draw and
phrase lookups) holds `pdf_locate.MUPDF_LOCK`, because the chat runs each
session on its own thread and the library is not thread-safe.

Inside `llm_client._chat_json`, a reply that is not the one JSON object and a
failed call are each tried again, up to `LLM_MAX_RETRIES` attempts in all: the
first at once with its cause named, the second after a pause of at most 10
seconds, before it raises `ReplyError` with the cause (`llm_client.py:380-430`;
see Reading a model's reply). Callers above it degrade instead:
`make_search_phrase` falls back to the raw task, `read_off_image` keeps the
reading the batch gave, `compare_answers` comes back `None`, `pick_values`
chooses no value, and `answer_from_sources` comes back with no statements and
the cause as `fault`; the
request is left in the turn's `faults`, which the app shows under the answer.
`format_as_json` raises `ReplyError` past its own function and
`answer.py` catches it, so the answer stays the prose (`llm_client.py:920-941`,
`answer.py:467-483`). `choose`, the closed question of the values and graph
routes, has no wrapper and lets `ReplyError` through to its caller
(`llm_client.py:433-457`). A cut-off reply is not one of these: it is split or
given room first (see Reading a model's reply). `code_exec.run_code`
degrades without raising: any transport or JSON failure comes back
`{"ok": False, "error": ...}`, read as no calculation, not a failed turn
(`code_exec.py:27-62`).

`kg_route` fails closed on missing trust, withholding the whole answer
with reason `no_trust` (`chatflow.py:2364-2368`). A profile that leaves a
`REASONS` token unworded, or words an extra one, raises `LookupError`
when the route is built (`kg_route.py:82-94`); a Turtle fragment with no
`@prefix` line is refused outright (`kg_route.py:144-146`).

The wording contract fails the same way: a profile whose sentences
are missing a required key raises `LookupError` at the first check
(`wording.phrases`), naming the keys and the file. No active profile is not one of its failures:
`wording._component` asks `chat_profile`, which falls
back to the built-in profile and says so in the log. `llm_client.py` resolves
its own phrases on first use (`llm_client.py:108-110`), so a profile that lacks a
phrase surfaces at the first lookup of a turn and not as an import error. The
profile's `prompts/reading/phrases.json` is looked up only when a reply was not the object
asked for: a profile that lacks one of its thirteen sentences raises `LookupError`
naming it there (`reading.phrases`).

Answers are deliberately not cached: a follow-up is context-dependent,
and a cache keyed on the question text alone would misfit a later
conversation (`request_log.py:9-11`). The only cache in the path is the
query embedding, reported in `cache_hit` but never used to skip
retrieval or the LLM call.

## Measured behaviour

Reconstructing a document's candidate vectors as one batched call rather
than one `reconstruct()` per vector matters at scale: a plan carries
about 470 candidate vectors, and the batched call measured 0.421 to
0.277 seconds over 50 repetitions, 8.4 milliseconds per document instead
of 5.5 (`faiss_store.py:76-81`).

The grounding gate's floor, the rule `quote_min_chars` (12 characters, shared with the harvest; `llm_client.py:269-280`), and
the image-reading floor of 8 characters (`llm_client.py:720-743`) are
sized the same way, long enough to reject a short stray word standing
in for evidence; the code names "GmbH" as the concrete case the
12-character floor rejects.

`pdf_locate`'s match floor, `MIN_SCORE = 55.0` (`pdf_locate.py:27`), is a
`rapidfuzz.fuzz.partial_ratio_alignment` score, not a percentage of the
page: the corpus text is never byte-identical to what PyMuPDF reads off
the page, and the floor is tuned to survive that drift, not to demand
an exact match.

## Modules

`__init__.py` re-exports `Corpus` and `answer_question`, the package's
only public surface, and loads them on first use and not when the package is
imported: a command that builds the word index or reads harvested values has
no use for the answer loop and the libraries it brings. `answer.py` holds
both, the turn's entry point and the dataclass every step reads. `answer_question` is called directly by
`docpipe/app/app.py` and by the chat's drawing (`chatflow`), which also runs the comparison, the graph route and the harvest's answer as steps with the decisions they always had.

`catalog.py` holds the generic `Catalog` class, `load_catalog`,
`facet_options` and `apply_filters`. `profiles/kwp/catalog.py` and
`profiles/scenarios/catalog.py` each extend `Catalog` with their own
facets; the app calls `load_catalog` to pick between them. `Catalog.name` is what
a document is called in a line about it, without date or version, as the values
index asks for it (`values_index.document_names`). The words the
generic label needs, the tag after a document's name (`version_current`,
`version_old`) and the noun for a document where a profile names none
(`document_noun_fallback`), are not in the module: it reads them from the
chat words of the profile it is given (`prompts/chat/phrases.json`), through `wording.ui`, so the
built-in profile says `(current)` and `(old)` and `kwp` `(aktuell)` and `(alt)`.

`chunker.py` holds `pack_chunks`, the token-budgeted batching,
`citation_label`, the source label the answer text and model's excerpt
prompt use, and `get_tokenizer`, the real tokenizer `pack_chunks`
prefers over the char-count heuristic. `answer.py` calls all three; the
app also calls `citation_label` directly.

`llm_client.py` holds every call to the LLM endpoint: `make_search_phrase`,
`answer_from_sources`, the grounding checks `grounded_quote` and
`visual_reading`, `read_off_image`, `format_as_json`, `repeats_among`,
`compare_answers`, `pick_values` and `choose`, and for the drawing's output
boxes `format_by_schema`, `reshape_answer` and `merge_answers`. `get_client` hands out the client behind the pool
(`pool.over`), and `together` is `pool.together` with the faults of each thread
kept apart. It holds the way a reply is asked for and read as well: `_chat_json`
and `_ask`, `ReplyError`, and the record of unreadable requests, `collecting`,
`note_fault` and `describe_faults` (see Method). `answer.py` calls all of it
except `compare_answers`, `pick_values` and `choose`; the chat's drawing
(`chatflow`) calls `compare_answers` in its comparison step, which opens its
own `collecting`, `choose` in its graph and choice steps and the calls of its
output boxes, and the app calls `choose`, `pick_values` and
`describe_faults` directly.

`statements.py` holds what a model's statements go through between the model and
the reader: `back`, the check of each statement against its passage, `texts`,
the checked statements as `prior` for the next batch, `blocks_named`,
`citations_of` and `assemble`, which make the citations and the answer from the
statements that stood, `repeated`, which reads the pairs of the repeats request,
and `WHY`, the five causes of a drop. It asks no model and reads no file. Called
by `answer.py` only.

`pool.py` holds the places of the chat's requests: `over`, `turn`, `together`,
`in_order` (the batches sent ahead) and `room`, as described in Method. Its queue
is the harvest's, `Scheduler` in `docpipe/extraction/scheduler.py`, in which
`Ticket(ahead=True)` marks a request that waits behind every other until
`promote`. Called by `llm_client.py`, `answer.py`, `compare.py` and the app.

`faiss_store.py` holds `load_global_index`, `retrieve` and
`build_subindex`, the only code touching the global FAISS index. The app
calls `load_global_index` at startup; `answer.py` calls `retrieve`, and
so does the extraction stage's `runner.py`.

`db.py` holds the SQL: `connect_readonly`, `available_scopes` (the search
scopes whose embedding types the `Embeddings` table holds, in the order of
`ALL_SCOPES`), `index_model_notice` (the profile's sentence when the database
records another embedding model than the one that embeds the queries, else
`None`), the candidate-vector query
`faiss_store.py` reconstructs from, `fetch_owner_content` and
`request_item`, and `PerThread`, the connection that is one per thread. Called by
`faiss_store.py`, `answer.py`, the app, and
the extraction stage's `runner.py` (as `inference_db`).

`wording.py` holds `REQUIRED`, `phrases` and `readoff`, the profile's
phrase contract described in Method and Failure modes, and `chat_profile`, `chat_words`,
`ui`, `axis_names`, `graph_notes` and `CHAT_REQUIRED` for the profile the chat answers in and the words
of its pages, its axes and its graph route.
Called by `answer.py`, `chunker.py` and, on first use, `llm_client.py`.

`code_exec.py` holds `is_enabled` and `run_code`, the sandbox client.
Called by `answer.py` and, for the same feature, `runner.py`.

`compare.py` holds `summary` and `plan_answers`, the multi-document
helpers. Called by the chat's drawing.

`kg_route.py` holds `hooks`, `load_graph`,
`by_axis`, `trust_level`, `coordinates_of` (the closed questions of the
coordinates, asked side by side) and `REASONS`, the graph-route contract
described in Method. Called by the chat's drawing, and `coordinates_of` by `values_route.py`.

`hybrid.py` holds `retrieve`, the one ranking out of the search by meaning
and the search by word, over one document or all; `answer.py` calls it.
`lexical.py` builds and asks the word index (`docpipe lexical`), called by
`hybrid.py` and the app. `pages.py` builds and asks the page index (`docpipe pages`), called by the harvest's search (`runner.make_more_sources`). `values_route.py` answers a question for a number
from the harvest, by meaning or by closed questions, called only by the app.
`values_index.py` builds and asks the vectors of the harvest's values
(`docpipe values-index`), called by the app. `replies.py` holds the reply schema of
every chat request, which is sent as the grammar of that request, and `needs`,
which says from the schema which key the reader requires of a reply.

`request_log.py` holds the `requests` table, its two migrations and
`log_request`. `log_request` is called by `answer.py`'s `_log` helper; the app
opens the log with `connect`.

`query_cache.py` holds the `query_cache` table, `get`, `put` and
`make_key`, whose keyword-only `model` and `dim` default to the configured
embedding model and vector size. Called by the app and, for the same lookup,
`runner.py`.

`pdf_locate.py` holds `_have_deps`, `quote_rects`, `page_words` and
`rects_from_words`, the quote-to-rectangle match described in Failure
modes. Called by `docpipe/app/pdf_link.py` and the extraction
stage's `runner.py`.

`config.py` holds every name in the Configuration table above, read once
at import by every module in the package;
`docpipe/app/config.py` re-exports the names the app reads.

## Module reference

The docstring of each module of this stage, verbatim from the code and generated by `scripts/build_docs.py`. The chapter above is the account; this is the reference. Edit the docstring, not this page.

<details>
<summary><code>docpipe/inference/__init__.py</code></summary>

__init__.py: Retrieval and grounded answering, usable from a UI or
from a batch job.

`Corpus` and `answer_question` are loaded when they are first asked for and
not when the package is. A command that builds the word index (`lexical.py`)
or reads harvested values has no use for the answer loop and the libraries
it brings, and a module run as a command must not have been imported by its
own package before it runs.

</details>

<details>
<summary><code>docpipe/inference/answer.py</code></summary>

answer.py: Runs one retrieval and answer turn, with no user interface
attached.

The chat app and the batch runner ask the same question of the same
corpus. Only what they do with the progress and the result differs,
so everything the turn needs from outside is passed in: the open
corpus, how to embed a query, where an image lives, and an optional
progress reporter.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/inference/catalog.py</code></summary>

catalog.py: Presents a corpus for selection.

Retrieval only ever needs a document id. Everything around that id,
what a document is called in the picker, which filters make sense
over the corpus, what to show about the selected one, is project
knowledge. The core supplies a plain default over the `Documents`
table; a profile replaces it with its own
(`profiles/<name>/catalog.py: CATALOG`) and fills the facets it
declared.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/inference/faiss_store.py</code></summary>

faiss_store.py: Loads the global index and runs scoped retrieval
against an ephemeral sub-index.

The corpus is one global FAISS `IndexIDMap(IndexFlatIP)`. A search is
scoped to a document and a set of embedding types by reconstructing
only the candidate vectors into a small in-memory `IndexFlatIP` and
searching that.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/inference/pdf_locate.py</code></summary>

pdf_locate.py: Locates where a quote sits on the page of the source
PDF.

One implementation serves two callers: the app highlights the
passage it shows, and the extraction stage records the same
rectangles as the provenance of a value. A second implementation
would give two answers to where a value comes from, the one question
the whole evidence chain exists to answer.

The match is fuzzy on purpose. The corpus text has passed through
extraction and refinement, so it is never byte-identical to what
PyMuPDF reads off the page: ligatures, hyphenation, running heads and
column order all differ. Alignment finds the passage anyway; the
score floor keeps it from pointing at something else (rules
`locate_min_score`, `locate_max_lines` and `locate_match`, read when a quote
is placed).

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/inference/code_exec.py</code></summary>

code_exec.py: Client for the sandboxed code execution service.

The module posts LLM-written Python to `sandbox_service.py` at the
address `CODE_EXEC_URL` names. It never raises: a sandbox outage
degrades to no calculation rather than breaking a query. The feature
stays off unless `CODE_EXEC_URL` is set, which `is_enabled()` reports.

</details>

<details>
<summary><code>docpipe/inference/kg_route.py</code></summary>

kg_route.py: Answers a question from the graph the harvest wrote,
before the documents are searched.

`--serialize` turns a plan's harvested numbers into Turtle: one value
node per coordinate tuple (the part of the plan it hangs under, the
quantity class, the carrier, the sector, the year, the aggregation),
with the trust line and the evidence the serializer wrote as comments
above each node. A question that names those coordinates has an
answer in that graph, one no retrieval has to find and no model has
to read off a page: the number, its unit, and how far the run stands
behind it.

The route does not guess. Every coordinate is one closed question
over the spec's own list (one request per field, the harvest's own
rule); an answer outside the list leaves the axis unbound, and an
unbound axis adds no constraint. A value with no trust line is not
shown with a blank badge: the route states why it did not answer,
and the caller falls back to the documents.

Which graph, which query and which axes are the profile's own.
`Hooks` carries them the way `answer.Corpus` carries the corpus, and
this module imports neither `profiles` nor `streamlit`. The graph is a
pyoxigraph store, imported inside the functions that need it, the convention
`docpipe/ontology.py` states: the batch path never touches this
module, and the check that does can run without it.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/inference/hybrid.py</code></summary>

hybrid.py: One ranking out of two searches, over one document or all.

The chat used to search one document by meaning. Two things were missing:
a search over the whole corpus, and a search by word for the questions a
vector is weak at (`lexical.py` says why). This module is both.

    by meaning   the query vector against the passages' vectors: the
                 document's own sub-index as before, or the global index
                 when no document is named
    by word      the question's words against the word index, where there
                 is one

and the two rankings merged by reciprocal rank: a passage's score is the
sum of 1 / (60 + its rank) over the searches that found it. Ranks, not
scores, because a cosine and a BM25 number share no scale; 60 is the
constant of the method's paper and nothing here was tuned on it.

Without a word index, or for a question that is an image, the result is
the search by meaning alone, in its order and with its scores: what the
chat did before.

Over the whole corpus only the current version of a document answers. An
older version of the same plan would otherwise put two numbers for one
place into one answer.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/inference/lexical.py</code></summary>

lexical.py: A word index over the corpus, beside the vector index.

The vector search finds a passage by what it means. It is weak exactly
where a question is most specific: a name, an abbreviation, a number, a
place. "Stadtwerke Marburg" and "Stadtwerke Kassel" are neighbours in the
embedding space and different words on the page, and a search over a whole
corpus that cannot tell them apart answers from the wrong document. A word
index can, so the chat asks both and merges the two rankings
(`hybrid.py`).

The index is a file of its own beside the corpus database
(`<name>.lexical.db`), built from it and never written into it: the corpus
database stays what the chunk stage made, and the chat keeps opening it
read-only.

    docpipe lexical DB          build it, or build it again
    docpipe lexical DB --check  say whether it is there and current

It holds one row per section, table and figure with its title and text
(SQLite FTS5). It notes a digest of the passages it was built from; a
database whose passages have since changed makes it stale, and a stale
index is not asked: a hit for a passage that no longer exists, or for a
word it no longer has, would be worse than none.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/inference/values_route.py</code></summary>

values_route.py: Answers a question for a number from the harvest, before
the documents are searched.

A question like "how much gas in 2030?" names a parameter and some of its
coordinates. The harvest has read exactly those out of the documents, each
with its quote, its page and a trust level. So the number is not looked for
a second time and not written by a model: the question is turned into the
parameter and the coordinates it names, and the values the harvest holds
for them are shown as they are (`docpipe/serve/values.py`).

The route does not guess. Which parameter and which coordinates the
question names is one closed question each over the spec's own lists (the
harvest's rule: one request per field, chosen from the list). An answer
outside the list leaves the coordinate open, and an open coordinate narrows
nothing. A question that names no parameter is not one for this route, and
the caller searches the documents as before.

Unlike `kg_route` this needs no graph and no query of the profile's: the
harvest and the spec are enough, so it works for every profile that has
both, across one document or all of them.

Where the harvest has its vectors (`values_index.py`) the chat takes the
other way in, `answer_from_index`: the values nearest to the question's
search anchor are put before the model as a list, and it chooses. No word of
the question has to land on a list entry, and the closed questions are not
asked. The way in by closed questions stays for a harvest without vectors,
and the exact filter behind it for the API and the export.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/inference/values_index.py</code></summary>

values_index.py: Finds harvested values by what they mean.

A question names a value in a person's words, and the harvest holds it in the
plan's words and the spec's lists. Closed questions have to land on exactly
what was read there, and a word they miss leaves nothing. So every value gets
a line of words (`entry_text`) and a vector of that line, the chat looks for
the lines nearest to its search anchor, and the model chooses among them
(`values_route.answer_from_index`).

The vectors are a file of their own beside the harvest
(`<harvest>.values.db`), built from it and never written into it:

    docpipe values-index HARVEST          build it, or bring it up to date
    docpipe values-index HARVEST --check  say whether it is there and current

A vector is filed under a digest of its line. So a line that stayed keeps its
vector through a new harvest, two values that read alike share one, and a
build that stopped goes on where it stopped: what it finished stays in the
`.building` file beside the index, and two builds on two machines can be
poured into one.

A value without a vector, or vectors of another model, make the index stale.
A stale index is not asked: a value it does not hold could never be found, and
nobody would see that it is missing. The chat then asks its closed questions,
and the log says why.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/inference/wording.py</code></summary>

wording.py: What the answer loop says around the prompts.

The prompts belong to the profile; so does everything the loop wraps around
them: the heading over the user's task, the labels inside the history block,
the sentence that tells the model to answer NOW. The core assembles those
pieces and does not write them: it cannot know whether the reader is holding a
German heat plan or an English scenario study.

A profile writes them in `profiles/<name>/prompts/inference/phrases.json`
(`docpipe/phrases.py`; a table in its `inference.py` until 2026-11-10). A
profile that extends another one writes only the pieces it words
differently: its file is laid over those of the profile it extends.

The words of the app's pages come the same way, from the profile's
`prompts/chat/phrases.json` (`CHAT`; its `inference.py` until 2026-11-19,
owner request A2: so that they have a place in the page and are edited
where the other sentences are). A person reads them where a model reads the
sentences: the labels of the pages and of the picker, the tag after a
document's name and the noun for one (`UI_REQUIRED`), the name of each axis
of the spec where the chat shows a value's coordinates (`axis_<axis>`), why
the graph route did not answer (`graph_note_<reason>`), and the marker and
note of a value read off a figure (`readoff_marker`, `readoff_note`). Both
tables are checked for the entries the core asks for (`REQUIRED`,
`CHAT_REQUIRED`).

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/inference/replies.py</code></summary>

replies.py: The reply each chat request asks for, as a JSON schema.

Every chat request names its reply as the grammar of the request (see
`docpipe.providers.grammar`). The prompts state the same shapes in words;
nothing here is a check, and what a reply says is verified afterwards.

The answer is a list of statements. Each one carries its own evidence, so
that each can be checked against the passage it cites on its own: a text
statement a `quote` and the `index` of its excerpt, a statement read off a
picture the `reading` and the `index` of the crop that was attached (or the
`block` of a crop the model asked for), a statement about a calculated value
the `run` that printed it and a `quote` of its inputs. There is no prose
answer beside them: what the reader is shown is made of the statements that
stood the check.

One request has no schema: the answer reformatted into a JSON shape the user
wrote into the task. That shape is the user's and only exists as prose.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/inference/statements.py</code></summary>

statements.py: Which of the statements a model made the reader is shown.

The answer of the chat is a list of statements, each with its own evidence
(`replies.answer`). A statement is shown only if its evidence stands, and the
reader is told how many were not (`back`). What a statement has to show is
the existing rule and nothing beyond it:

  text      its quote stands in the excerpt it cites, whole, and is at least
            as long as a quote has to be (`llm_client.grounded_quote`)
  image     the crop it reads off was attached to this call, or is one the
            model asked for and got, and it names what it read
            (`llm_client.visual_reading`)
  computed  its quote stands in the excerpt that holds the inputs AND the run
            it names is a run of this call that ran without an error

Whether a statement says what its quote says is reading, not a check (the
harvest's second half has no counterpart here). Nothing in this module asks
a model anything or reads a file.

Statements are carried forward as checked and never rewritten: what a later
batch is shown of the earlier ones is `texts`, and what it adds is appended.
A batch sent ahead did not see them and can say the same thing again from
another source; `repeated` reads which ones a model names as such, and those
leave the answer while the others stay as they were checked.

Author: Felix Vossel

</details>

<details>
<summary><code>docpipe/inference/request_log.py</code></summary>

request_log.py: Request logging in a separate SQLite file.

One line per chat turn: which document was asked (none for a question to
the whole corpus), the question, the scopes, how long it took and how many
passages, citations and statements it had (`n_statements` is what the model
wrote, `n_dropped` how many of those did not stand their check).

Answers are deliberately NOT cached: follow-up queries ("schau noch einmal
nach") are context-dependent, and a cache keyed on the query text alone serves
an answer from a different conversation.

Author: Felix Vossel

</details>

<details>
<summary><code>scripts/chat_search_recall.py</code></summary>

chat_search_recall.py - How often the chat's search puts the passage and the
page a harvested value was read from among its hits.

The harvest read every accepted value from one passage, and its two checks
(the quote stands in a shown passage, the answer stands in the quote) already
say that passage carries the value. That is a target nobody has to judge. For
each accepted value this script puts the spec's question for the value's
parameter, the parameter's label, to the chat's own search path: the search
sentence the model writes, its embedding, and the hybrid search over the
scopes the index holds. It then counts whether the value's passage, and the
page that passage starts on, are among the first hits the chat reads and
among all the hits it retrieves.

    python scripts/chat_search_recall.py data/extraction/corpus --profile kwp
    python scripts/chat_search_recall.py <harvest dir> --db <db> --index <index>
    python scripts/chat_search_recall.py <harvest dir> --whole-corpus

The counts are split by how the harvest came to read the passage, as far as
its trace says: found by a search of its own (the plan listed the passage as a
retrieval hit), or by the document's structure (the plan listed it so and not
as a hit). A passage the harvest found by search is one a search is likely to
find again, so that row reads better than the other and the two are not one
number. Two more rows hold what the trace does not say: a passage that no plan
event of its document lists (read after the plan, for instance from a search
the model asked for, so not a finding by structure either) and a document
without a plan in the trace.

It stops after the search. No passage is read, no answer is written, nothing
judges a number, and so nothing here says whether the chat answers right. A
passage is named by the database's own ids, which are counters: a database
built again since the harvest needs `python -m docpipe.extraction.identity`
first, or a value's passage is another one. A value whose passage is not in the
database under its document is counted and left out. Where the search sentence
is the question itself, the model did not answer and the chat's own fallback
searched with the question: that is counted and said, not hidden.

Needs the model server and the embedder, and reads the corpus database and
index read-only. The vectors are not cached, so a run measures the embedder
that is configured now.

Author: Felix Vossel

</details>

[Back to the index](../README.md)
