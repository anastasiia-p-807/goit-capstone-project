from contextlib import contextmanager
from pathlib import Path
import sqlite3


class Database:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS entries (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    entry_date TEXT NOT NULL,
                    mood INTEGER CHECK (mood BETWEEN 1 AND 5),
                    topic TEXT,
                    analysis TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            connection.execute("CREATE INDEX IF NOT EXISTS entry_date_idx ON entries(entry_date)")
            # Additive migration: legacy journal text stays intact and unassigned.
            columns = {row[1] for row in connection.execute("PRAGMA table_info(entries)")}
            if "user_id" not in columns:
                connection.execute("ALTER TABLE entries ADD COLUMN user_id TEXT")
            connection.execute("CREATE INDEX IF NOT EXISTS entry_owner_idx ON entries(user_id, entry_date)")
            connection.execute("""CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL, created_at TEXT NOT NULL)""")
            connection.execute("""CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL,
                expires_at INTEGER NOT NULL)""")
            has_daily_moods = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='daily_moods'"
            ).fetchone()
            if not has_daily_moods:
                connection.execute("""CREATE TABLE daily_moods (
                    user_id TEXT NOT NULL REFERENCES users(id),
                    date TEXT NOT NULL,
                    mood INTEGER NOT NULL CHECK (mood BETWEEN 1 AND 5),
                    PRIMARY KEY (user_id, date)
                )""")
                self.copy_legacy_moods(connection)

    @staticmethod
    def copy_legacy_moods(connection, new_owner: str | None = None):
        # If multiple legacy entries share a day, the first (latest) mood wins.
        connection.execute("""
            INSERT INTO daily_moods (user_id, date, mood)
            SELECT COALESCE(user_id, ?), entry_date, mood FROM entries
            WHERE (user_id IS NULL) = ? AND mood BETWEEN 1 AND 5
            ORDER BY updated_at DESC, created_at DESC, id DESC
            ON CONFLICT (user_id, date) DO NOTHING
        """, (new_owner, new_owner is not None))

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

