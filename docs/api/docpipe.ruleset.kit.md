# docpipe.ruleset.kit

`docpipe/ruleset/kit.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

kit.py: what a rule is, the tabs and kinds of a rule, and the kinds of
steps that read rules.

The modules of the ruleset make their rules with `rule` while rules.py
gathers them, so they import these from here and nothing of docpipe:
whichever of them is imported first, neither waits for the other.
rules.py names them again, as it always did.

## Classes

### Rule

```python
@dataclass(frozen=True)
class Rule
```

One rule a run follows: what the code knows of it.

Fields:

- `name: str`
- `tab: str`
- `group: str`
- `kind: str`
- `help: str`
- `least: Optional[float] = None`
- `most: Optional[float] = None`
- `choices: tuple = ()`
- `columns: tuple = ()`: a table's columns
- `of: str = "text"`: a map's values: text, texts, whole
- `empty: bool = False`: an empty text, list or map; no range
- `env: Optional[str] = None`: the setting that wins over the file
- `env_flag: tuple = ()`: (the value where that setting is off,
- `decided: str = ""`: the owner's decisions that set it
- `where: str = ""`: where the code applies it
- `steps: tuple = ()`: the kinds of steps that read it
- `stages: tuple = ()`: the stages before the harvest whose
- `harvest: Optional[bool] = None`: whether the documents read from now
- `machine: bool = False`: a value of the machine (a server's
- `secret: bool = False`: a key: set at the start only (.env),
- `title: str = ""`: its name in words, as the page shows
- `words: tuple = ()`: of a choice rule: (choice, name,

## Functions

### rule

```python
def rule(name, tab, group, kind, help, **more) -> Rule
```

### choice_words

```python
def choice_words(table: dict) -> tuple
```

((choice, name, sentence), ...) of {choice: (name, sentence)}.

### with_words

```python
def with_words(rules: tuple, tables: dict) -> tuple
```

*rules* with the words of *tables* ({rule name: {choice: (name,
sentence)}}) set on the rules they name.

### with_general

```python
def with_general(steps: tuple, searching: bool = False) -> tuple
```

*steps* and every general step that does the work of one of them:
the asking (`STANDS_FOR`), and the searching for a rule of the search
(*searching*, `SEARCH_STANDS_FOR`).

[Back to the index](../README.md)
