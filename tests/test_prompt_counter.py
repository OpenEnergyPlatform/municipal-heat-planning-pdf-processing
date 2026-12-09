"""Every request of a run is sized with the served model's tokenizer before it
is sent (`runner.PromptCounter`), so threads count side by side: counted one
at a time, the node check of a rehearsal kept 216 rows open and two
requests in flight.

Promises, each with a case that breaks it by construction:

1. A prompt is counted as its tokenizer counts the text of the chat
   template, the template's own words with it.
2. Threads count side by side: one thread's count does not wait for
   another's.
"""
import threading
from types import SimpleNamespace

from docpipe.extraction import runner
from conftest import joined


# -- 1. the count is the tokenizer's ----------------------------------------------

TEMPLATE = ("{% for m in messages %}<|{{ m.role }}|> {{ m.content }} "
            "{% endfor %}{% if add_generation_prompt %}<|assistant|>"
            "{% endif %}")


def fast_tokenizer():
    """A fast tokenizer made in memory: one token per word of its list."""
    from tokenizers import Tokenizer, models, pre_tokenizers
    from transformers import PreTrainedTokenizerFast
    words = "<|system|> <|user|> <|assistant|> count every word of it".split()
    vocab = {"[UNK]": 0, **{word: at for at, word in enumerate(words, 1)}}
    rust = Tokenizer(models.WordLevel(vocab, unk_token="[UNK]"))
    rust.pre_tokenizer = pre_tokenizers.WhitespaceSplit()
    fast = PreTrainedTokenizerFast(tokenizer_object=rust, unk_token="[UNK]")
    fast.chat_template = TEMPLATE
    return fast


def test_a_prompt_is_counted_as_its_tokenizer_counts_the_template_s_text():
    fast = fast_tokenizer()
    system, conversation = "count every", [{"role": "user",
                                            "content": "word of it"}]
    text = fast.apply_chat_template(
        [{"role": "system", "content": system}, *conversation],
        tokenize=False, add_generation_prompt=True)
    counted = runner.PromptCounter(fast)(system, conversation)
    assert counted == len(fast.encode(text, add_special_tokens=False)) == 8
    # the messages without the template: three tokens short
    assert len(fast.encode("count every word of it",
                           add_special_tokens=False)) == counted - 3


# -- 2. threads count side by side --------------------------------------------------

class Backend:
    """A fast tokenizer's own part, one token per word, that waits inside
    every count until a second thread is inside one (*meet*)."""

    def __init__(self, meet: threading.Barrier):
        self.meet = meet

    def encode_batch(self, texts, add_special_tokens=True):
        self.meet.wait()
        return [SimpleNamespace(ids=text.split()) for text in texts]


class Template:
    """The chat template of a tokenizer; a slow tokenizer's own count where
    it has no fast part (*meet* as in `Backend`)."""

    def __init__(self, backend=None, meet=None):
        if backend is not None:
            self.backend_tokenizer = backend
        self.meet = meet

    def apply_chat_template(self, messages, tokenize, add_generation_prompt,
                            **kwargs):
        return " ".join(m["content"] for m in messages)

    def encode(self, text, add_special_tokens=True):
        self.meet.wait()
        return text.split()


def two_counts_at_once(tokenizer) -> tuple:
    """(counts, failures) of two threads that count at once."""
    counter = runner.PromptCounter(tokenizer)
    counts, failures = [], []

    def count():
        try:
            counts.append(counter("a b", [{"role": "user", "content": "c"}]))
        except threading.BrokenBarrierError as exc:
            failures.append(exc)
    threads = [threading.Thread(target=count, name=f"count {n}")
               for n in range(2)]
    for thread in threads:
        thread.start()
    joined(*threads)
    return counts, failures


def test_threads_count_side_by_side():
    counts, failures = two_counts_at_once(
        Template(Backend(threading.Barrier(2, timeout=30))))
    assert counts == [3, 3] and not failures
    # a tokenizer that counts one prompt at a time, as every count did under
    # one lock: the second thread never comes in while the first waits
    counts, failures = two_counts_at_once(
        Template(meet=threading.Barrier(2, timeout=1)))
    assert len(failures) == 2 and not counts
