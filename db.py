"""SQLite-хранилище: предметы, пары, задания, настройки."""
from __future__ import annotations

import sqlite3
from typing import List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS subjects (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS classes (
    id INTEGER PRIMARY KEY,
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    weekday INTEGER NOT NULL,
    time TEXT NOT NULL,
    room TEXT
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY,
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('hw', 'exam')),
    due TEXT NOT NULL,
    text TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS subject_codes (
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    code TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS seen_emails (
    id TEXT PRIMARY KEY,
    seen_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


class DB:
    def __init__(self, path: str = "tracker.db"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        cols = [r["name"] for r in self.conn.execute("PRAGMA table_info(tasks)")]
        if "uid" not in cols:  # миграция: id события из Moodle, чтобы не плодить дубли
            with self.conn:
                self.conn.execute("ALTER TABLE tasks ADD COLUMN uid TEXT")
                self.conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS tasks_uid ON tasks(uid)")
        # миграция: подробности задания (полное описание, время, ссылка, откуда, свои заметки)
        for col in ("details", "due_time", "link", "source", "notes"):
            if col not in cols:
                with self.conn:
                    self.conn.execute(f"ALTER TABLE tasks ADD COLUMN {col} TEXT")

    # --- settings ---
    def get(self, key: str) -> Optional[str]:
        row = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    # --- subjects ---
    def add_subject(self, name: str) -> bool:
        try:
            with self.conn:
                self.conn.execute("INSERT INTO subjects(name) VALUES (?)", (name,))
            return True
        except sqlite3.IntegrityError:
            return False

    def rename_subject(self, subject_id: int, name: str) -> bool:
        try:
            with self.conn:
                return self.conn.execute("UPDATE subjects SET name = ? WHERE id = ?", (name, subject_id)).rowcount > 0
        except sqlite3.IntegrityError:
            return False

    def subjects(self) -> List[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM subjects ORDER BY name").fetchall()

    def find_subject(self, query: str) -> List[sqlite3.Row]:
        """Точное совпадение (без регистра), иначе все предметы, начинающиеся с query."""
        exact = self.conn.execute("SELECT * FROM subjects WHERE name = ?", (query,)).fetchall()
        if exact:
            return exact
        return self.conn.execute(
            "SELECT * FROM subjects WHERE lower(name) LIKE lower(?) || '%'", (query,)
        ).fetchall()

    @staticmethod
    def norm_code(s: str) -> str:
        return "".join(ch for ch in s.lower() if ch.isalnum())

    def add_code(self, subject_id: int, code: str) -> None:
        """Код курса (BUS-284), по которому задания из Moodle попадают в этот предмет."""
        with self.conn:
            self.conn.execute(
                "INSERT OR IGNORE INTO subject_codes(subject_id, code) VALUES (?, ?)",
                (subject_id, self.norm_code(code)),
            )

    def subject_by_course(self, course: str) -> Optional[int]:
        """Предмет, чей код содержится в названии курса Moodle ('LAS/BUS-284 Fall 2026' → bus284)."""
        n = self.norm_code(course)
        best = None
        for r in self.conn.execute("SELECT subject_id, code FROM subject_codes"):
            if r["code"] and r["code"] in n and (best is None or len(r["code"]) > len(best[1])):
                best = (r["subject_id"], r["code"])
        return best[0] if best else None

    def has_class(self, subject_id: int, weekday: int, time: str) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM classes WHERE subject_id = ? AND weekday = ? AND time = ?",
            (subject_id, weekday, time),
        ).fetchone() is not None

    def delete_subject(self, subject_id: int) -> bool:
        with self.conn:
            return self.conn.execute("DELETE FROM subjects WHERE id = ?", (subject_id,)).rowcount > 0

    # --- classes ---
    def add_class(self, subject_id: int, weekday: int, time: str, room: str = "") -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO classes(subject_id, weekday, time, room) VALUES (?, ?, ?, ?)",
                (subject_id, weekday, time, room),
            )
        return cur.lastrowid

    def classes(self) -> List[sqlite3.Row]:
        return self.conn.execute(
            "SELECT c.*, s.name AS subject FROM classes c JOIN subjects s ON s.id = c.subject_id "
            "ORDER BY c.weekday, c.time"
        ).fetchall()

    def delete_class(self, class_id: int) -> bool:
        with self.conn:
            return self.conn.execute("DELETE FROM classes WHERE id = ?", (class_id,)).rowcount > 0

    # --- tasks ---
    def add_task(self, subject_id: int, kind: str, due: str, text: str) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO tasks(subject_id, kind, due, text) VALUES (?, ?, ?, ?)",
                (subject_id, kind, due, text),
            )
        return cur.lastrowid

    def upsert_external_task(self, uid: str, subject_id: int, kind: str, due: str, text: str,
                             details: Optional[str] = None, due_time: Optional[str] = None,
                             link: Optional[str] = None, source: Optional[str] = None) -> str:
        """Задание из Moodle/почты: 'new', 'updated' (сдвинули срок/переименовали) или 'same'.
        Отметку «сделано», ручные удаления и заметки не трогаем; подробности дополняем молча."""
        row = self.conn.execute("SELECT * FROM tasks WHERE uid = ?", (uid,)).fetchone()
        with self.conn:
            if row is None:
                self.conn.execute(
                    "INSERT INTO tasks(subject_id, kind, due, text, uid, details, due_time, link, source) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (subject_id, kind, due, text, uid, details, due_time, link, source),
                )
                return "new"
            extra = {"details": details, "due_time": due_time, "link": link, "source": source}
            for k, v in extra.items():
                if v is not None and row[k] != v:
                    self.conn.execute(f"UPDATE tasks SET {k} = ? WHERE uid = ?", (v, uid))
            if row["due"] != due or row["text"] != text:
                self.conn.execute("UPDATE tasks SET due = ?, text = ? WHERE uid = ?", (due, text, uid))
                return "updated"
        return "same"

    def set_task_fields(self, task_id: int, **fields) -> bool:
        allowed = {"details", "due_time", "link", "source", "notes", "text", "due"}
        fields = {k: v for k, v in fields.items() if k in allowed}
        if not fields:
            return False
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self.conn:
            return self.conn.execute(f"UPDATE tasks SET {sets} WHERE id = ?", (*fields.values(), task_id)).rowcount > 0

    def pending_tasks(self) -> List[sqlite3.Row]:
        return self.conn.execute(
            "SELECT t.*, s.name AS subject FROM tasks t JOIN subjects s ON s.id = t.subject_id "
            "WHERE t.done = 0 ORDER BY t.due, t.id"
        ).fetchall()

    def mark_done(self, task_id: int) -> bool:
        with self.conn:
            return self.conn.execute(
                "UPDATE tasks SET done = 1 WHERE id = ? AND done = 0", (task_id,)
            ).rowcount > 0

    def mark_undone(self, task_id: int) -> bool:
        with self.conn:
            return self.conn.execute("UPDATE tasks SET done = 0 WHERE id = ?", (task_id,)).rowcount > 0

    def delete_task(self, task_id: int) -> bool:
        # Задания из Moodle помечаем сделанными, а не удаляем — иначе следующая синхронизация вернёт их
        with self.conn:
            cur = self.conn.execute("DELETE FROM tasks WHERE id = ? AND uid IS NULL", (task_id,))
            if cur.rowcount:
                return True
            return self.conn.execute("UPDATE tasks SET done = 1 WHERE id = ?", (task_id,)).rowcount > 0
