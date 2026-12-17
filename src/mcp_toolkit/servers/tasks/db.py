"""SQLite storage for the tasks server. Every statement is a constant with `?` parameters."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  done INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1))
)"""


@dataclass(frozen=True)
class Task:
    id: int
    title: str
    done: bool


def _task(row: tuple[int, str, int]) -> Task:
    return Task(id=row[0], title=row[1], done=bool(row[2]))


class TaskStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        with self._db() as con:
            con.execute(SCHEMA)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.path, timeout=5.0)
        try:
            with con:
                yield con
        finally:
            con.close()

    def add(self, title: str) -> Task:
        with self._db() as con:
            cur = con.execute("INSERT INTO tasks (title, done) VALUES (?, 0)", (title,))
            task_id = cur.lastrowid
        assert task_id is not None
        return Task(id=task_id, title=title, done=False)

    def get(self, task_id: int) -> Task | None:
        with self._db() as con:
            row = con.execute(
                "SELECT id, title, done FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()
        return None if row is None else _task(row)

    def page(self, done: bool | None, after_id: int, limit: int) -> list[Task]:
        """Tasks with id > after_id in id order; done=None means open and done."""
        flag = None if done is None else int(done)
        with self._db() as con:
            rows = con.execute(
                "SELECT id, title, done FROM tasks WHERE id > ? AND (? IS NULL OR done = ?) "
                "ORDER BY id LIMIT ?",
                (after_id, flag, flag, limit),
            ).fetchall()
        return [_task(r) for r in rows]

    def complete(self, task_id: int) -> tuple[Task, bool] | None:
        """Mark done; returns (task, changed) or None when the id does not exist."""
        with self._db() as con:
            cur = con.execute("UPDATE tasks SET done = 1 WHERE id = ? AND done = 0", (task_id,))
            changed = cur.rowcount == 1
        task = self.get(task_id)
        return None if task is None else (task, changed)

    def delete(self, task_id: int) -> bool:
        with self._db() as con:
            cur = con.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            return cur.rowcount == 1

    def rows(self) -> list[Task]:
        with self._db() as con:
            rows = con.execute("SELECT id, title, done FROM tasks ORDER BY id").fetchall()
        return [_task(r) for r in rows]

    def table_exists(self) -> bool:
        with self._db() as con:
            row = con.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?", ("tasks",)
            ).fetchone()
        return row is not None
