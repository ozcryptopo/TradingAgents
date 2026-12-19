"""SQLite storage for accounts, client settings and analysis runs."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    failed_logins INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS client_settings (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    provider TEXT NOT NULL DEFAULT 'openai',
    deep_model TEXT NOT NULL DEFAULT '',
    quick_model TEXT NOT NULL DEFAULT '',
    api_key_enc TEXT,
    watchlist TEXT NOT NULL DEFAULT '',
    daily_enabled INTEGER NOT NULL DEFAULT 0,
    email_reports INTEGER NOT NULL DEFAULT 0,
    last_daily_date TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    ticker TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    asset_type TEXT NOT NULL DEFAULT 'stock',
    source TEXT NOT NULL DEFAULT 'manual',
    status TEXT NOT NULL DEFAULT 'queued',
    decision TEXT,
    report_dir TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS runs_by_user ON runs(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS runs_by_status ON runs(status, created_at);
"""


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # --- users -------------------------------------------------------------

    def create_user(self, email: str, password_hash: str, is_admin: bool = False) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO users (email, password_hash, is_admin, created_at) VALUES (?, ?, ?, ?)",
                (email.strip().lower(), password_hash, int(is_admin), now_iso()),
            )
            user_id = cur.lastrowid
            conn.execute(
                "INSERT INTO client_settings (user_id, updated_at) VALUES (?, ?)",
                (user_id, now_iso()),
            )
            return user_id

    def get_user(self, user_id: int) -> sqlite3.Row | None:
        with self.connect() as conn:
            return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

    def get_user_by_email(self, email: str) -> sqlite3.Row | None:
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM users WHERE email = ?", (email.strip().lower(),)
            ).fetchone()

    def list_users(self) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                "SELECT u.*, (SELECT COUNT(*) FROM runs r WHERE r.user_id = u.id) AS run_count "
                "FROM users u ORDER BY u.created_at"
            ).fetchall()

    def set_password(self, user_id: int, password_hash: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE users SET password_hash = ?, failed_logins = 0, locked_until = NULL "
                "WHERE id = ?",
                (password_hash, user_id),
            )

    def set_active(self, user_id: int, active: bool) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE users SET is_active = ? WHERE id = ?", (int(active), user_id))

    def record_login_failure(self, user_id: int, lock_after: int, lock_until: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE users SET failed_logins = failed_logins + 1, "
                "locked_until = CASE WHEN failed_logins + 1 >= ? THEN ? ELSE locked_until END "
                "WHERE id = ?",
                (lock_after, lock_until, user_id),
            )

    def record_login_success(self, user_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE users SET failed_logins = 0, locked_until = NULL WHERE id = ?", (user_id,)
            )

    # --- client settings ---------------------------------------------------

    def get_settings(self, user_id: int) -> sqlite3.Row:
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM client_settings WHERE user_id = ?", (user_id,)
            ).fetchone()

    def update_settings(self, user_id: int, **fields) -> None:
        allowed = {
            "provider", "deep_model", "quick_model", "api_key_enc", "watchlist",
            "daily_enabled", "email_reports", "last_daily_date",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"unknown settings: {sorted(unknown)}")
        if not fields:
            return
        assignments = ", ".join(f"{name} = ?" for name in fields)
        with self.connect() as conn:
            conn.execute(
                f"UPDATE client_settings SET {assignments}, updated_at = ? WHERE user_id = ?",
                (*fields.values(), now_iso(), user_id),
            )

    def daily_candidates(self, today: str) -> list[sqlite3.Row]:
        """Active clients with daily reports on who have not had today's batch yet."""
        with self.connect() as conn:
            return conn.execute(
                "SELECT s.*, u.email FROM client_settings s JOIN users u ON u.id = s.user_id "
                "WHERE u.is_active = 1 AND s.daily_enabled = 1 AND s.watchlist != '' "
                "AND s.api_key_enc IS NOT NULL "
                "AND (s.last_daily_date IS NULL OR s.last_daily_date < ?)",
                (today,),
            ).fetchall()

    # --- runs --------------------------------------------------------------

    def create_run(self, user_id: int, ticker: str, trade_date: str, asset_type: str,
                   source: str = "manual") -> int:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO runs (user_id, ticker, trade_date, asset_type, source, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, ticker, trade_date, asset_type, source, now_iso()),
            )
            return cur.lastrowid

    def get_run(self, run_id: int, user_id: int | None = None) -> sqlite3.Row | None:
        with self.connect() as conn:
            if user_id is None:
                return conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            return conn.execute(
                "SELECT * FROM runs WHERE id = ? AND user_id = ?", (run_id, user_id)
            ).fetchone()

    def list_runs(self, user_id: int, limit: int = 50) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM runs WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)
            ).fetchall()

    def count_active_runs(self, user_id: int) -> int:
        with self.connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM runs WHERE user_id = ? AND status IN ('queued', 'running')",
                (user_id,),
            ).fetchone()[0]

    def claim_next_run(self) -> sqlite3.Row | None:
        """Atomically move the oldest queued run to running and return it."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM runs WHERE status = 'queued' ORDER BY id LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE runs SET status = 'running', started_at = ? WHERE id = ?",
                (now_iso(), row["id"]),
            )
            return row

    def finish_run(self, run_id: int, *, status: str, decision: str | None = None,
                   report_dir: str | None = None, error: str | None = None) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE runs SET status = ?, decision = ?, report_dir = ?, error = ?, "
                "finished_at = ? WHERE id = ?",
                (status, decision, report_dir, error, now_iso(), run_id),
            )

    def fail_interrupted_runs(self) -> int:
        """Runs left 'running' by a restart can never finish; mark them failed."""
        with self.connect() as conn:
            cur = conn.execute(
                "UPDATE runs SET status = 'failed', error = 'Interrupted by a server restart.', "
                "finished_at = ? WHERE status = 'running'",
                (now_iso(),),
            )
            return cur.rowcount
