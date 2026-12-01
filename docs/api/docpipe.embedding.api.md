# docpipe.embedding.api

`docpipe/embedding/api.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

api.py: Embeds items by calling an embeddings API.

ApiEmbedder is for deployments without a GPU, or for a deployment
where the embedding model is served centrally. Which API it calls is
the provider of the `embedding` role (EMBEDDING_PROVIDER, see
docpipe/providers): an OpenAI-compatible /v1/embeddings endpoint, or
a hosted one. It batches items into groups of batch_size before
calling it, and asks a hosted API again that answers "not now".

The OpenAI request has no place for an image, so in that form
(EMBEDDING_API_FORMAT=input) embed() is text only: an item carrying an
image is refused with a ValueError rather than silently embedded as
text. A vLLM server also takes the item as a chat
(EMBEDDING_API_FORMAT=messages): the instruction, the picture and the
text in the turns the model's own code builds (`conversation`), which
embeds a figure with its picture.

Author: Felix Vossel

## Classes

### ApiEmbedder

```python
class ApiEmbedder
```

#### ApiEmbedder.\_\_init\_\_

```python
def __init__(self, base_url: Optional[str] = None, api_key: Optional[str] = None,
             model: Optional[str] = None, batch_size: Optional[int] = None,
             form: Optional[str] = None, post=None)
```

#### ApiEmbedder.text_only

```python
@property
def text_only(self) -> bool
```

Whether a picture has no place in this embedder's requests.

#### ApiEmbedder.timeout

```python
@staticmethod
def timeout() -> float
```

What one request waits for its answer (rule `embed_timeout_s`):
a busy server answers late, and a request that gives up too soon
is asked again from the start.

#### ApiEmbedder.client

```python
def client(self)
```

#### ApiEmbedder.one_by_one

```python
@property
def one_by_one(self) -> bool
```

Whether each item is a request of its own (the messages form), so
that a stream of items keeps the server's places open (`one`).

#### ApiEmbedder.one

```python
def one(self, item: dict) -> list
```

The unit vector of one item, a request of its own (the messages
form); raises what its request raised.

#### ApiEmbedder.embed_each

```python
def embed_each(self, items: Sequence[dict]) -> list
```

One vector or the exception of its request for each item, in
order: in the messages form one item that the server refuses costs
that item alone, not the others of the call (owner decision
2026-11-17: a refused input lost the whole batch of 32). The OpenAI
form sends a batch in one request, so it answers for it as one.

#### ApiEmbedder.window

```python
def window(self)
```

What one item holds (`docpipe.window.Window`): the window the
server reports for the model, else EMBEDDING_MAX_TOKEN_LENGTH; in
the messages form the frame of an item counted by the server's own
template, its tokenizer for a text and a picture at most as the
model's processor scales it; in the OpenAI form texts bounded by
their bytes.

#### ApiEmbedder.embed

```python
def embed(self, items: Sequence[dict]) -> list
```

#### ApiEmbedder.embed_one

```python
def embed_one(self, item: dict) -> list
```

## Functions

### data_uri

```python
def data_uri(image) -> str
```

A picture as the URL a chat message carries: a file as a data URI, a
URL as it is.

### conversation

```python
def conversation(item: dict) -> list
```

The chat one item is embedded as, in the messages form.

The turns of Qwen3VLEmbedder.format_model_input: the instruction as the
system turn (a full stop added where it ends without punctuation), the
picture before the text in the user turn, "NULL" for an item with
neither. The empty assistant turn is continued by the request
(`continue_final_message`), so the prompt ends where the model's own code
ends it with `add_generation_prompt`, and the pooled last token is the
same one.

### unit_rows

```python
def unit_rows(vectors) -> list
```

Each vector scaled to length one: the index is an inner-product index
of unit vectors, and the model's own code hands out unit vectors.

[Back to the index](../README.md)
