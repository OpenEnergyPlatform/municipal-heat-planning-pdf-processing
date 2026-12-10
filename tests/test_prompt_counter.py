"""Every request of a run is sized with the served model's tokenizer before it
is sent (`runner.PromptCounter`), so threads count side by side: counted one
at a time, the node check of a rehearsal kept 216 rows open and two
requests in flight.

Promises, each with a case that breaks it by construction:

1. A prompt is counted as its tokenizer counts the text of the chat
   template, the template's own words with it.
2. Threads count side by side: one thread's count does not wait for
   another's.
3. A tokenizer that is program code of the model's own repository loads
   only where the rule `trust_remote_code` (the setting
   LLM_TRUST_REMOTE_CODE) allows it, AND no tokenizer loads with that code
   unasked; without it the run ends before its first request.
"""
import threading
from types import SimpleNamespace

import pytest
import transformers

from docpipe import rules
from docpipe.extraction import runner
from docpipe.inference import chunker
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


# -- 3. a tokenizer that is the repository's code, only where allowed ----------------

class Repository:
    """`AutoTokenizer.from_pretrained` over two models: one whose tokenizer
    is program code of its repository (it loads only with that code
    allowed, as transformers refuses it otherwise), one transformers knows.
    Records what every load allowed."""

    def __init__(self):
        self.allowed = []

    def from_pretrained(self, name, trust_remote_code=False, **kwargs):
        self.allowed.append(trust_remote_code)
        if name == "code/tokenizer" and not trust_remote_code:
            raise ValueError("the tokenizer of code/tokenizer is code of its "
                             "repository: trust_remote_code=True")
        return fast_tokenizer()


@pytest.fixture
def repository(monkeypatch):
    found = Repository()
    monkeypatch.setattr(transformers.AutoTokenizer, "from_pretrained",
                        found.from_pretrained)
    monkeypatch.setattr(runner, "PROMPT_COUNTER", None)
    monkeypatch.delenv("LLM_TRUST_REMOTE_CODE", raising=False)
    rules.reset()
    yield found
    rules.reset()


def started_with(monkeypatch, value: str) -> None:
    """The run started with LLM_TRUST_REMOTE_CODE=*value*."""
    monkeypatch.setenv("LLM_TRUST_REMOTE_CODE", value)
    rules.reset()


def test_a_tokenizer_that_is_code_loads_only_where_the_setting_allows_it(
        repository, monkeypatch):
    # without the setting the run ends before its first request
    with pytest.raises(RuntimeError, match="LLM_TRUST_REMOTE_CODE=1"):
        runner.start_counting("code/tokenizer")
    assert runner.PROMPT_COUNTER is None and repository.allowed == [False]
    # a flag that says off is no permission either
    for value in ("0", "false", "off", ""):
        started_with(monkeypatch, value)
        with pytest.raises(RuntimeError):
            runner.start_counting("code/tokenizer")
    # with it the run counts with that tokenizer
    started_with(monkeypatch, "1")
    runner.start_counting("code/tokenizer")
    assert runner.PROMPT_COUNTER is not None
    assert repository.allowed == [False] * 5 + [True]
    assert runner.PROMPT_COUNTER("count every",
                                 [{"role": "user", "content": "word of it"}]) == 8


def test_the_rules_file_allows_it_as_the_setting_does(repository):
    with rules.overlaid(trust_remote_code=True):
        runner.start_counting("code/tokenizer")
    assert repository.allowed == [True]


def test_no_tokenizer_loads_with_the_repository_s_code_unasked(repository):
    assert rules.get("trust_remote_code") is False
    runner.start_counting("known/tokenizer")
    assert chunker._load_tokenizer("known/tokenizer") is not None
    # the run's count and the chat's count: neither allowed the code
    assert repository.allowed == [False, False]
