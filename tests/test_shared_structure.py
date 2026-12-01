"""Every thing threads share is built through docpipe/shared.py (owner
request 2026-12-01: "sorg dafür, dass alle solche Stellen durch eine
geeignete Code Struktur zusammengefasst und allgemein gelöst werden").

The structure holds only as long as no new place builds shared state its
own way. So the code is read, and three ways of doing it are refused:

1. A function that rebinds a module-level name with `global` after testing
   it ("if X is None: X = ..."): a lazy one-time build, which belongs in
   `shared.Once`.
2. A function that fills a module-level dict or list after testing whether
   a key is in it ("if key not in CACHE: CACHE[key] = ..."): a memo, which
   belongs in `shared.PerKey`.
3. A function that imports a third-party library: a thread that imports a
   library first can meet it half imported (httpx, 2026-11-25), so a library
   is imported at the top of its module. A library on the list below is
   exempt, each with its reason, and so is an import a `try` makes whose
   `except` takes the ImportError: that is the check whether an optional
   library is there at all, and what to do without it.

4. A request sent with `httpx.post`, `httpx.get` or another function of the
   module httpx itself: it builds a client of its own for one request, about
   0.3 s of CPU each (2026-12-01: the embedding step spent 31 of 38 s so).
   A request goes through the one client of `docpipe.httpclient`, or through
   a client its module builds once.
5. A memo looked up and then filled (`peek`, then `put` on the same one):
   two threads that ask at once both build, and a build that asks a server
   asks it twice (2026-12-01: Stage 4 counted 167 texts and frames at the
   server where 88 did). A memo is filled through `get(key, build)`, where
   one thread builds and the others wait for it, or its fill stands under
   the lock of its key (`with locks.held(key):`).

A place that must stay as it is goes on a list below, with its reason, in
the open. Each rule has a case built to break it.
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STD = set(sys.stdlib_module_names)

# Libraries a function may import: heavy or optional ones, never imported
# first by the threads of a stage.
LIBRARIES_IN_FUNCTIONS = {
    "torch": "the local models only; loaded once in the main thread",
    "transformers": "the local models only; loaded once in the main thread",
    "openai": "the client library, imported whole at the top of "
              "docpipe.providers before any client is built",
    "rdflib": "the graph, written after the harvest in the main thread",
    "pyshacl": "the graph's shapes, checked in the main thread",
    "pyoxigraph": "the graph's store, read in the main thread",
}

# Functions that rebind a module-level name after testing it, and why
# they may: (path, function, name) -> reason.
GLOBALS_ALLOWED: dict = {
    ("docpipe/extraction/runner.py", "take_flow", "_flow_logged"):
        "the flow last logged, so that only a change is logged; take_flow "
        "runs in the main thread before any pool starts",
    ("docpipe/usage.py", "flush", "_warned"):
        "a failed write is said once; flush sets it under _flush_lock, "
        "which one thread holds at a time",
}

# Functions that fill a module-level collection after testing a key in it:
# (path, function, collection) -> reason.
FILLS_ALLOWED: dict = {}


def sources():
    for folder in ("docpipe", "profiles"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if "/ui/" in rel:
                continue
            yield rel, ast.parse(path.read_text(encoding="utf-8"))


def functions(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node


def module_collections(tree) -> set:
    """Names bound at module level to an empty dict, list or set."""
    out = set()
    for node in tree.body:
        targets, value = [], None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        empty = (isinstance(value, (ast.Dict, ast.List, ast.Set))
                 and not getattr(value, "keys", getattr(value, "elts", None))) \
            or (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
                and value.func.id in ("dict", "list", "set", "OrderedDict",
                                      "defaultdict") and not value.args)
        if empty:
            out.update(t.id for t in targets if isinstance(t, ast.Name))
    return out


def lazy_globals(tree):
    """(function, name) of each function that declares `global name` and
    assigns it inside an `if` whose test reads the name."""
    for fn in functions(tree):
        declared = {n for node in ast.walk(fn) if isinstance(node, ast.Global)
                    for n in node.names}
        for node in ast.walk(fn):
            if not isinstance(node, ast.If):
                continue
            tested = {n.id for n in ast.walk(node.test)
                      if isinstance(n, ast.Name)}
            for inner in ast.walk(node):
                if isinstance(inner, ast.Assign):
                    for target in inner.targets:
                        if isinstance(target, ast.Name) \
                                and target.id in declared & tested:
                            yield fn.name, target.id


def memo_fills(tree):
    """(function, collection) of each function that tests `key in C` or
    `key not in C` and stores into C, C a module-level collection."""
    collections_ = module_collections(tree)
    for fn in functions(tree):
        for node in ast.walk(fn):
            if not isinstance(node, ast.If):
                continue
            tested = {n.comparators[0].id for n in ast.walk(node.test)
                      if isinstance(n, ast.Compare)
                      and isinstance(n.ops[0], (ast.In, ast.NotIn))
                      and isinstance(n.comparators[0], ast.Name)}
            for inner in ast.walk(node):
                if isinstance(inner, ast.Assign):
                    for target in inner.targets:
                        if isinstance(target, ast.Subscript) \
                                and isinstance(target.value, ast.Name) \
                                and target.value.id in tested & collections_:
                            yield fn.name, target.value.id


def _catches_import_error(handler) -> bool:
    names = handler.type.elts if isinstance(handler.type, ast.Tuple) \
        else [handler.type]
    return any(isinstance(n, ast.Name)
               and n.id in ("ImportError", "ModuleNotFoundError")
               for n in names)


def library_imports(tree):
    """(function, library, line) of each third-party import in a function,
    but for one a `try` makes that catches the ImportError."""
    for fn in functions(tree):
        optional = {id(inner) for node in ast.walk(fn)
                    if isinstance(node, ast.Try)
                    and any(_catches_import_error(h) for h in node.handlers)
                    for statement in node.body
                    for inner in ast.walk(statement)}
        for node in ast.walk(fn):
            if id(node) in optional:
                continue
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 \
                    and node.module:
                names = [node.module]
            for name in names:
                top = name.split(".")[0]
                if top not in STD and top not in ("docpipe", "profiles",
                                                  "__future__"):
                    yield fn.name, top, node.lineno


# -- 1. lazy one-time builds --------------------------------------------------------

def test_no_function_builds_a_module_name_lazily_outside_shared():
    found = [f"{path}: {fn} builds {name} lazily"
             for path, tree in sources()
             for fn, name in lazy_globals(tree)
             if (path, fn, name) not in GLOBALS_ALLOWED]
    assert found == [], "\n".join(found)


def test_the_lazy_build_is_found_where_it_is_written():
    tree = ast.parse("_X = None\n"
                     "def x():\n"
                     "    global _X\n"
                     "    if _X is None:\n"
                     "        _X = object()\n"
                     "    return _X\n")
    assert list(lazy_globals(tree)) == [("x", "_X")]


# -- 2. memos -------------------------------------------------------------------------------

def test_no_function_fills_a_module_memo_outside_shared():
    found = [f"{path}: {fn} fills {name} per key"
             for path, tree in sources()
             for fn, name in memo_fills(tree)
             if (path, fn, name) not in FILLS_ALLOWED]
    assert found == [], "\n".join(found)


def test_the_memo_is_found_where_it_is_written():
    tree = ast.parse("_CACHE: dict = {}\n"
                     "def get(key):\n"
                     "    if key not in _CACHE:\n"
                     "        _CACHE[key] = len(key)\n"
                     "    return _CACHE[key]\n")
    assert list(memo_fills(tree)) == [("get", "_CACHE")]


# -- 3. libraries -------------------------------------------------------------------------

def test_no_function_imports_a_library_a_thread_could_import_first():
    found = [f"{path}:{line}: {fn} imports {library}"
             for path, tree in sources()
             for fn, library, line in library_imports(tree)
             if library not in LIBRARIES_IN_FUNCTIONS]
    assert found == [], "\n".join(found)


HTTPX_SENDS = ("post", "get", "put", "patch", "delete", "head", "options",
               "request", "stream")


def client_per_request(tree):
    """(function, call, line) of each request sent with a function of the
    module httpx itself, which builds a client for that one request."""
    for fn in functions(tree):
        for node in ast.walk(fn):
            if isinstance(node, ast.Call) \
                    and isinstance(node.func, ast.Attribute) \
                    and isinstance(node.func.value, ast.Name) \
                    and node.func.value.id == "httpx" \
                    and node.func.attr in HTTPX_SENDS:
                yield fn.name, f"httpx.{node.func.attr}", node.lineno


def test_no_request_builds_a_client_of_its_own():
    found = [f"{path}:{line}: {fn} sends with {call}"
             for path, tree in sources()
             for fn, call, line in client_per_request(tree)]
    assert found == [], "\n".join(found)


def test_the_request_with_a_client_of_its_own_is_found_where_it_is_written():
    tree = ast.parse("def ask(url):\n"
                     "    client.post(url)\n"
                     "    return httpx.post(url, json={})\n")
    assert list(client_per_request(tree)) == [("ask", "httpx.post", 3)]


def test_each_library_let_through_is_still_imported_in_a_function():
    """The list says only what still is: a library that moved to the top of
    its modules leaves it."""
    imported = {library for _path, tree in sources()
                for _fn, library, _line in library_imports(tree)}
    assert sorted(set(LIBRARIES_IN_FUNCTIONS) - imported) == []


def test_the_import_in_a_function_is_found_where_it_is_written():
    tree = ast.parse("def ask():\n"
                     "    import httpx\n"
                     "    import json\n"
                     "    return httpx.get\n")
    assert list(library_imports(tree)) == [("ask", "httpx", 2)]


def test_only_the_check_for_an_optional_library_is_let_through():
    tree = ast.parse("def ask():\n"
                     "    try:\n"
                     "        import fitz\n"
                     "    except ImportError:\n"
                     "        return None\n"
                     "    try:\n"
                     "        import httpx\n"
                     "    except ValueError:\n"
                     "        return None\n")
    assert list(library_imports(tree)) == [("ask", "httpx", 7)]


# -- 5. a memo is filled by one thread ---------------------------------------------

def _receiver(call) -> str:
    return ast.unparse(call.func.value)


def _under_held(node, parents) -> bool:
    """Whether *node* stands inside a `with` whose item is a call of
    `.held(...)` (the lock of its key)."""
    while node in parents:
        node = parents[node]
        if isinstance(node, ast.With) and any(
                isinstance(item.context_expr, ast.Call)
                and isinstance(item.context_expr.func, ast.Attribute)
                and item.context_expr.func.attr == "held"
                for item in node.items):
            return True
    return False


def unlocked_fills(tree):
    """(function, memo, line) of each `put` into a memo the same function
    looked up with `peek`, outside the lock of a key."""
    for fn in functions(tree):
        parents = {child: node for node in ast.walk(fn)
                   for child in ast.iter_child_nodes(node)}
        calls = [node for node in ast.walk(fn) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Attribute)]
        peeked = {_receiver(c) for c in calls if c.func.attr == "peek"}
        for call in calls:
            if (call.func.attr == "put" and _receiver(call) in peeked
                    and not _under_held(call, parents)):
                yield fn.name, _receiver(call), call.lineno


def test_no_memo_is_looked_up_and_then_filled_outside_the_lock_of_its_key():
    found = [f"{path}:{line}: {fn} fills {memo} after looking it up"
             for path, tree in sources()
             for fn, memo, line in unlocked_fills(tree)]
    assert found == [], "\n".join(found)


def test_the_fill_after_a_look_up_is_found_where_it_is_written():
    tree = ast.parse("def tokens(self, text):\n"
                     "    known = self.memo.peek(text)\n"
                     "    if known is None:\n"
                     "        known = self.memo.put(text, count(text))\n"
                     "    return known\n"
                     "def frames(key):\n"
                     "    with LOCKS.held(key):\n"
                     "        made = MEMO.peek(key)\n"
                     "        if made is None:\n"
                     "            made = MEMO.put(key, build())\n"
                     "    return made\n")
    assert list(unlocked_fills(tree)) == [("tokens", "self.memo", 4)]
