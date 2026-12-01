"""Clients asked for at the same moment are built one after the other, and
each only after the libraries it is built from are imported whole.

The stages build their clients in the threads of their documents. A client
library that looks at a module another thread is still importing finds it
half made and fails ("partially initialized module ... has no attribute"):
every document that started in that moment was lost.
"""
import importlib
import importlib.abc
import importlib.util
import sys
import threading
import time
import types

from docpipe import providers

ASKED_AT_ONCE = 8


class _Counting:
    """A client library whose client says how many are being built at once."""

    def __init__(self):
        self.guard = threading.Lock()
        self.inside = 0
        self.most = 0
        counting = self

        class Client:
            def __init__(self, **kwargs):
                with counting.guard:
                    counting.inside += 1
                    counting.most = max(counting.most, counting.inside)
                time.sleep(0.02)
                with counting.guard:
                    counting.inside -= 1

        self.module = types.ModuleType("openai")
        self.module.OpenAI = Client


def _at_once(ask) -> None:
    """*ask* from several threads that all start in the same moment."""
    start = threading.Barrier(ASKED_AT_ONCE)

    def one():
        start.wait(5)
        ask()

    threads = [threading.Thread(target=one) for _ in range(ASKED_AT_ONCE)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)


def _own_server(monkeypatch, library) -> None:
    # the library as the module reads it: imported at its top
    monkeypatch.setitem(sys.modules, "openai", library)
    monkeypatch.setattr(providers, "openai", library)
    monkeypatch.setattr(providers, "provider",
                        lambda role: providers.OPENAI_COMPATIBLE)


def test_clients_asked_for_at_the_same_moment_are_built_one_at_a_time(
        monkeypatch):
    counting = _Counting()
    _own_server(monkeypatch, counting.module)
    monkeypatch.setattr(providers, "BUILT_FROM", ())

    _at_once(lambda: providers.client("llm", base_url="http://none/v1"))

    assert counting.most == 1


def test_the_same_asks_past_the_provider_are_built_side_by_side():
    """What the test above would see without the lock: the count can tell."""
    counting = _Counting()

    _at_once(lambda: counting.module.OpenAI(base_url="http://none/v1"))

    assert counting.most > 1


class _HalfMade(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """A library whose import stays half made until the test lets it end."""
    NAME = "client_library_probe"

    def __init__(self):
        self.entered = threading.Event()
        self.end = threading.Event()

    def find_spec(self, name, path=None, target=None):
        if name == self.NAME:
            return importlib.util.spec_from_loader(name, self)
        return None

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        self.entered.set()
        self.end.wait(5)
        module.URL = object()


def _whole(name: str) -> bool:
    return hasattr(sys.modules.get(name), "URL")


def test_a_client_is_built_only_after_its_library_is_imported_whole(
        monkeypatch):
    library = _HalfMade()
    monkeypatch.setattr(sys, "meta_path", [library, *sys.meta_path])
    monkeypatch.delitem(sys.modules, library.NAME, raising=False)
    found: list = []

    class Client:
        def __init__(self, **kwargs):
            found.append(_whole(library.NAME))

    module = types.ModuleType("openai")
    module.OpenAI = Client
    _own_server(monkeypatch, module)
    monkeypatch.setattr(providers, "BUILT_FROM", (library.NAME,))

    importing = threading.Thread(
        target=lambda: importlib.import_module(library.NAME))
    importing.start()
    try:
        assert library.entered.wait(5)
        # Another thread is in the middle of the import: the module is
        # there and half made.
        assert library.NAME in sys.modules and not _whole(library.NAME)
        asking = threading.Thread(
            target=lambda: providers.client("llm", base_url="http://none/v1"))
        asking.start()
        asking.join(0.2)
        assert found == []              # it waits for the import to end
    finally:
        library.end.set()
    importing.join(10)
    asking.join(10)
    sys.modules.pop(library.NAME, None)

    assert found == [True]


def test_a_client_built_past_the_import_finds_the_library_half_made(
        monkeypatch):
    """What the test above would see without the import: the half made
    module, which is the failure this guards against."""
    library = _HalfMade()
    monkeypatch.setattr(sys, "meta_path", [library, *sys.meta_path])
    monkeypatch.delitem(sys.modules, library.NAME, raising=False)
    found: list = []

    class Client:
        def __init__(self, **kwargs):
            found.append(_whole(library.NAME))

    module = types.ModuleType("openai")
    module.OpenAI = Client
    _own_server(monkeypatch, module)
    monkeypatch.setattr(providers, "BUILT_FROM", ())

    importing = threading.Thread(
        target=lambda: importlib.import_module(library.NAME))
    importing.start()
    try:
        assert library.entered.wait(5)
        providers.client("llm", base_url="http://none/v1")
    finally:
        library.end.set()
    importing.join(10)
    sys.modules.pop(library.NAME, None)

    assert found == [False]
