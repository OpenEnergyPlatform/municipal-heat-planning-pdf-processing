"""What a test makes for its own use lies in pytest's temporary folder of the
run, which pytest clears, and not in the system's, which nothing clears
(`conftest.empty_db`): an empty database is a new one each time, with no
table, AND it lies in the run's folder."""
import shutil
import sqlite3
import tempfile
from pathlib import Path

from conftest import empty_db


def in_the_run(path: Path, tmp_path_factory) -> bool:
    return path.resolve().is_relative_to(
        tmp_path_factory.getbasetemp().resolve())


def test_an_empty_database_lies_in_the_run_s_temporary_folder(
        tmp_path_factory):
    assert in_the_run(empty_db(), tmp_path_factory)


def test_a_folder_of_the_system_s_temporary_folder_is_not_the_run_s(
        tmp_path_factory):
    # By construction: made as the helper made its databases until
    # 2026-12-08, a folder of its own in the system's temporary folder.
    folder = Path(tempfile.mkdtemp())
    try:
        assert not in_the_run(folder / "empty.db", tmp_path_factory)
    finally:
        shutil.rmtree(folder)


def test_each_empty_database_is_a_new_one_without_a_table():
    first, second = empty_db(), empty_db()
    assert first != second
    for path in (first, second):
        connection = sqlite3.connect(path)
        try:
            assert connection.execute(
                "SELECT count(*) FROM sqlite_master").fetchone() == (0,)
        finally:
            connection.close()
