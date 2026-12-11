# docpipe.counting

`docpipe/counting.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

counting.py: Counts the tokens of texts in worker processes, for a tokenizer
that counts one text at a time in a process.

A tokenizer of transformers without a fast part (a slow one, such as
Qwen4-35B-A3B's, which is program code of its model's repository) is not safe
to share between threads that encode at once, and it holds the interpreter
lock while its Python part runs, so the threads of a run that share it count
one prompt after the other. Each worker here loads the tokenizer once and
counts whole texts; a thread hands its text over and waits only for its own
count. With 16 threads, Qwen4's tokenizer counted 107 search prompts of 3,000
tokens a second under one lock, against 1,758 for a fast tokenizer of the same
words (owner decision 2026-12-11, "Eigene Prozesse").

The workers are spawned, not forked: a fork would copy the locks the run's
threads hold. A spawned worker imports the main program again, as Python does
for every start method but fork; every `__main__.py` of docpipe is guarded,
and a program read from stdin cannot start workers at all (as in
`preprocessing.rendering`). A worker imports this module and what its loader
needs, nothing of the run.

## Classes

### Workers

```python
class Workers
```

Worker processes that count with the tokenizer *load* returns, as many
as *processes*, or as the job has cores but two, one at least. A worker
starts when a text finds none idle and stays for every later text.

#### Workers.\_\_init\_\_

```python
def __init__(self, load: Callable, processes: Optional[int] = None)
```

#### Workers.count

```python
def count(self, text: str) -> int
```

The tokens of *text*, counted by a worker.

#### Workers.close

```python
def close(self) -> None
```

Ends the workers; a count still waiting is cancelled.

## Functions

### pretrained

```python
def pretrained(name: str, trust_remote_code: bool)
```

The tokenizer of the model *name* from the local model cache, loaded
with its repository's code only where *trust_remote_code* allows it.

### cores

```python
def cores() -> int
```

The cores this process may run on, as the job's cgroup grants them.

[Back to the index](../README.md)
