import re
import sqlite3
from pathlib import Path

from security import hash_password, verify_password


class Database:

    def __init__(self, path: Path):
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                size INTEGER NOT NULL,
                location TEXT NOT NULL,
                owner_id INTEGER NOT NULL REFERENCES users(id),
                deleted_at TEXT
            );
            CREATE UNIQUE INDEX IF NOT EXISTS active_file_name
                ON files(owner_id, name) WHERE deleted_at IS NULL;
            CREATE TABLE IF NOT EXISTS operations (
                id INTEGER PRIMARY KEY,
                timestamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                operation_type TEXT NOT NULL,
                file_id INTEGER REFERENCES files(id),
                user_id INTEGER REFERENCES users(id),
                details TEXT NOT NULL DEFAULT ''
            );
            """
        )

    def close(self) -> None:
        self.connection.close()

    def log(self, user_id: int | None, action: str,
            file_id: int | None = None, details: str = "") -> None:
        with self.connection:
            self.connection.execute(
                "INSERT INTO operations(operation_type, file_id, user_id, details) "
                "VALUES (?, ?, ?, ?)", (action, file_id, user_id, details)
            )

    def register(self, username: str, password: str) -> int:
        if not re.fullmatch(r"[A-Za-z0-9_]{3,30}", username):
            raise ValueError("Логин: 3–30 латинских букв, цифр или _.")
        if len(password) < 8:
            raise ValueError("Пароль должен содержать не менее 8 символов.")
        duplicate_message = "Логин уже занят. Выберите другой или войдите."
        existing = self.connection.execute(
            "SELECT 1 FROM users WHERE username = ?", (username,)
        ).fetchone()
        if existing is not None:
            raise ValueError(duplicate_message)
        with self.connection:
            try:
                cursor = self.connection.execute(
                    "INSERT INTO users(username, password_hash) VALUES (?, ?)",
                    (username, hash_password(password)),
                )
            except sqlite3.IntegrityError as error:
                raise ValueError(duplicate_message) from error
            user_id = cursor.lastrowid
            self.connection.execute(
                "INSERT INTO operations(operation_type, user_id) VALUES (?, ?)",
                ("register", user_id),
            )
        return user_id

    def authenticate(self, username: str, password: str) -> int | None:
        row = self.connection.execute(
            "SELECT id, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
        if row is None or not verify_password(password, row["password_hash"]):
            self.log(None, "login_failed", details=username)
            return None
        self.log(row["id"], "login")
        return row["id"]

    def active_file(self, user_id: int, name: str):
        return self.connection.execute(
            "SELECT * FROM files WHERE owner_id = ? AND name = ? AND deleted_at IS NULL",
            (user_id, name),
        ).fetchone()

    def list_files(self, user_id: int):
        self.log(user_id, "list_files")
        return self.connection.execute(
            "SELECT name, size, created_at FROM files "
            "WHERE owner_id = ? AND deleted_at IS NULL ORDER BY name", (user_id,)
        ).fetchall()

    def list_operations(self, user_id: int):
        self.log(user_id, "view_log")
        return self.connection.execute(
            "SELECT timestamp, operation_type, details FROM operations "
            "WHERE user_id = ? ORDER BY id DESC LIMIT 30", (user_id,)
        ).fetchall()
