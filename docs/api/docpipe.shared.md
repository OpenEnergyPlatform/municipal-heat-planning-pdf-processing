# docpipe.shared

`docpipe/shared.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

What threads share: a thing built once, values built once per key, and
state several threads change.

Every stage works on documents in threads: refinement and the visuals stage
on several documents at a time, chunking builds the inputs of several
documents at once, embedding sends several requests at once, the harvest
reads documents and asks questions in pools. A thing built the first time it
is asked for (a client, the library of steps with the presets of the
profiles, a flow read from its files, the rules of a profile) is asked for by
several of these threads at once. Built without care, a second thread sees
it before it is whole. That happened twice: on 2026-11-25 a thread of Stage 4
found the module httpx half imported, and on 2026-12-01 the embedding of the
scenarios pre-run found the library of steps marked as loaded before the
presets of the scenario profile were in it ("there is no preset 'works'"),
and the job ended after five stages had run. Every such thing is built here,
by one rule:

1. A thing built once is built by one thread. Every other thread that asks
   for it meanwhile waits, and sees it only when it is whole.
2. A build that fails leaves nothing behind: the next thread to ask builds it
   again and meets the failure itself, rather than a half-made thing.
3. A build that asks for itself fails at once, rather than seeing itself half
   made or waiting for itself.
4. State several threads change is changed under one lock, and a reader gets
   a copy taken under that lock, never the state while another thread
   changes it.
5. A library a thread uses is imported with the module that uses it, at the
   top of that module, not inside the function a thread runs: a thread that
   imports a library first can meet it half imported by another thread
   (httpx on 2026-11-25).

`Once` holds one thing, `PerKey` one thing per key (with a bound on how many
it keeps, the oldest dropped first), `Locks` one lock per key (a file, a
document) and `Shared` state that threads change. A module keeps its thing
in one of them at module level, created at import, so that no `global`
statement and no flag decides whether it is built.

## Classes

### BuiltFromItself

```python
class BuiltFromItself(RuntimeError)
```

A build asked, in its own thread, for the thing it builds.

### Once

```python
class Once(Generic[T])
```

One thing, built the first time a thread asks for it (`get`), by
that thread alone; every other thread asking meanwhile waits for it to
be whole. A build that raises leaves nothing behind.

#### Once.\_\_init\_\_

```python
def __init__(self, build: Callable[[], T], name: str)
```

#### Once.get

```python
def get(self) -> T
```

The thing, built now if no thread has built it yet.

#### Once.built

```python
def built(self) -> bool
```

Is the thing built (and whole)?

#### Once.peek

```python
def peek(self, default: Any = None) -> Any
```

The thing where it is built, else *default*; never builds.

#### Once.reset

```python
def reset(self) -> None
```

Forget the thing, so that the next `get` builds it anew (for
tests, and where what it is built from has changed). Waits for a
build another thread is running.

### PerKey

```python
class PerKey(Generic[T])
```

Things built once per key: the first thread asking for a key builds
it, every other thread asking for the same key meanwhile waits for it,
and threads asking for other keys build theirs at the same time. At most
*kept* things are kept, the oldest dropped first (None: all; 0: none, so
every thread builds its own); oldest by when it was built, or with
*by_use* by when it was last asked for. A build that raises leaves
nothing behind for its key.

#### PerKey.\_\_init\_\_

```python
def __init__(self, name: str, kept: Optional[int] = None,
             by_use: bool = False)
```

#### PerKey.kept

```python
@property
def kept(self) -> Optional[int]
```

How many things are kept at most (None: all).

#### PerKey.kept

```python
@kept.setter
def kept(self, kept: Optional[int]) -> None
```

#### PerKey.get

```python
def get(self, key: Hashable, build: Callable[[], T]) -> T
```

The thing for *key*, built now with *build* if no thread has
built it yet. A thing kept is read without the lock where things
are dropped by when they were built: it is whole when it is kept,
and reading it changes nothing.

#### PerKey.peek

```python
def peek(self, key: Hashable, default: Any = None) -> Any
```

The thing for *key* where it is built, else *default*; never
builds. Read without the lock where things are dropped by when they
were built, as `get` reads them.

#### PerKey.put

```python
def put(self, key: Hashable, value: T) -> T
```

Keep *value* as the thing for *key* (a value computed elsewhere,
whole when it is put).

#### PerKey.forget

```python
def forget(self, key: Hashable) -> None
```

Drop the thing for *key*, if it is kept.

#### PerKey.clear

```python
def clear(self) -> None
```

Drop every thing kept (builds running in other threads still
finish and keep theirs).

#### PerKey.keys

```python
def keys(self) -> list
```

The keys kept, oldest first (a copy).

#### PerKey.items

```python
def items(self) -> list
```

(key, thing) of everything kept, oldest first (a copy).

### Locks

```python
class Locks
```

One lock per key, made the first time the key is asked for: what two
threads must not do at once for the same key (write the same file, ask
the same question of the same document), they do one after the other,
and for different keys at the same time.

#### Locks.\_\_init\_\_

```python
def __init__(self, name: str)
```

#### Locks.of

```python
def of(self, key: Hashable)
```

The lock of *key* (the same one for every thread).

#### Locks.held

```python
@contextmanager
def held(self, key: Hashable) -> Iterator[None]
```

Hold the lock of *key* until the block ends.

### Shared

```python
class Shared(Generic[T])
```

State several threads change: each change is made under one lock
(`changing`), and a reader gets a copy taken under it (`copy`), never
the state while another thread changes it.

#### Shared.\_\_init\_\_

```python
def __init__(self, value: T, name: str)
```

#### Shared.changing

```python
@contextmanager
def changing(self) -> Iterator[T]
```

The state, held for this thread alone until the block ends.

#### Shared.copy

```python
def copy(self, deep: bool = False) -> T
```

A copy of the state as it is between two changes.

#### Shared.set

```python
def set(self, value: T) -> T
```

Put *value* in place of the state; the state before returned.

[Back to the index](../README.md)
