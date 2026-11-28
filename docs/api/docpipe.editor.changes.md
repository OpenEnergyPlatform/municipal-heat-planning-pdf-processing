# docpipe.editor.changes

`docpipe/editor/changes.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

changes.py: What a save means for a harvest that exists, and the files of the
profile that differ from the last commit.

Owner request 2026-11-27, points 8 and 12 of the review of that day ("Bau
alles wie vorgeschlagen"). Two small pieces of plain logic, neither of which
checks a value of the pipeline:

* `effect_of` says, for the answer of a save, what the save does to a harvest
  that already exists: a rule, prompt, flow, graph or chat is read by the
  documents that are read from now on, the harvested ones keep their reading
  (a stamp rests on the spec alone); a rule takes effect in a stage that
  reads it when that stage is rebuilt, a rule of another tab too (owner
  request 2026-11-28). The Spec tab tells its own affected list and is
  left out. The page turns the answer into a sentence.
* `listing`, `diff_of` and `revert` read git through the callables the server
  hands in (its own helper, so nothing here starts a process of its own) and
  put the committed bytes of one file back through the editor's guarded
  write, only where the file is still as the page showed it.

Author: Felix Vossel

## Functions

### sha256

```python
def sha256(data: bytes) -> str
```

### effect_of

```python
def effect_of(path: str, answer, documents: Callable[[], Optional[int]],
              read_by: Callable[[str], tuple]) -> Optional[dict]
```

What the save at *path* that was answered with *answer* does to a
harvest that exists, or None where it says nothing: {"harvest": whether
documents read from now on are read with it, "documents": how many
harvested documents keep their reading (None where there is no harvest),
"stages": the stages whose next rebuild takes it}. *read_by(rule)* is
(whether the documents read from now on read the rule, the stages that
read it): a rule of a stage is read by its stage, a rule of another
tab by the harvest, and each by whatever else its code reads it in
(`Rule.stages`, `Rule.harvest`).

### with_effect

```python
def with_effect(path: str, answer, documents: Callable[[], Optional[int]],
                read_by: Callable[[str], tuple])
```

*answer* with its "effect" where the save has one.

### parse_status

```python
def parse_status(raw: Optional[str]) -> list
```

[(status, name)] of `git status --porcelain -z`: the two letters of
the status and the path as the working tree has it (the new one of a
rename).

### kind_of

```python
def kind_of(status: str) -> str
```

The kind of change as one word: new, deleted or changed.

### in_head

```python
def in_head(git: Callable, name: str) -> bool
```

Whether the last commit has the file (git answers a listing of it).

### diff_of

```python
def diff_of(git: Callable, name: str, status: str) -> tuple
```

(the diff against the last commit, whether it was cut short); empty
for a file the last commit does not have.

### listing

```python
def listing(git: Callable, folder: str, read: Callable[[Path], Optional[bytes]],
            top: Optional[str]) -> list
```

The files of the profile's folder that differ from the last commit,
each with its diff and the digest of the bytes it has now (the base a
revert is checked against; None for a deleted file).

### revert

```python
def revert(git: Callable, git_bytes: Callable, write: Callable,
           read: Callable[[Path], Optional[bytes]], top: str, folder: str,
           name: str, base) -> tuple
```

Put the committed bytes of *name* back. (status, answer): 404 for a
file that is not among the changed ones, 400 for one the last commit does
not have, saved False ("moved") where the file is no longer as the page
showed it (*base*), else saved True. The bytes go through *write*, the
editor's guarded write; nothing in git changes.

[Back to the index](../README.md)
