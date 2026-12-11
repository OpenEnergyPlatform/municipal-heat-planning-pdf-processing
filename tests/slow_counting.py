"""A slow tokenizer for the worker processes of `docpipe.counting` in the
tests: a module of its own, so a spawned worker imports it and nothing else
of the tests."""
import multiprocessing


class Slow:
    """A tokenizer without a fast part: one token per word, the chat template
    the words of the messages. Every count waits inside until *meet* has as
    many counts inside as it was made for."""

    def __init__(self, meet=None):
        self.meet = meet

    def apply_chat_template(self, messages, tokenize, add_generation_prompt,
                            **kwargs):
        return " ".join(m["content"] for m in messages)

    def encode(self, text, add_special_tokens=True):
        if self.meet is not None:
            self.meet.wait()
        return text.split()


def load(meet=None) -> Slow:
    return Slow(meet)


def loads(name, trust_remote_code) -> Slow:
    """`counting.pretrained` of a model whose slow tokenizer the run and its
    workers load."""
    return Slow()


def workers_cannot_load(name, trust_remote_code) -> Slow:
    """`counting.pretrained` of a model whose slow tokenizer the run loads
    and its workers cannot."""
    if multiprocessing.parent_process() is not None:
        raise OSError(f"a worker cannot load the tokenizer of {name}")
    return Slow()
