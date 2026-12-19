"""Background workers: run queued analyses and queue daily watchlist reports."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from webapp import mailer
from webapp.config import Settings
from webapp.db import Database
from webapp.providers import api_key_env
from webapp.reports import report_file, summary_text
from webapp.run_job import RESULT_PREFIX
from webapp.security import KeyVault

log = logging.getLogger(__name__)

# Server-wide settings a run may see. Provider API keys are deliberately absent:
# a run only ever gets the key of the client it belongs to.
_PASSTHROUGH_ENV = (
    "PATH", "HOME", "LANG", "LC_ALL", "TZ", "PYTHONPATH", "VIRTUAL_ENV",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
    "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE",
    "FRED_API_KEY", "ALPHA_VANTAGE_API_KEY", "TYPESAFE_API_KEY",
)
_TRADINGAGENTS_PREFIX = "TRADINGAGENTS_"
# Server-wide defaults must never redirect where a client's key is sent, or which
# provider gets it: each run uses only its client's own provider and endpoint.
_BLOCKED_SUFFIXES = ("_BACKEND_URL", "_PROVIDER")

Launcher = Callable[[dict, dict, int], dict]


def subprocess_launcher(job: dict, env: dict, timeout_seconds: int) -> dict:
    """Run webapp.run_job in a child process and return its JSON result."""
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "webapp.run_job"],
            input=json.dumps(job), capture_output=True, text=True,
            env=env, timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"The analysis took longer than {timeout_seconds // 60} "
                                      "minutes and was stopped."}
    for line in reversed(proc.stdout.splitlines()):
        if line.startswith(RESULT_PREFIX):
            return json.loads(line[len(RESULT_PREFIX):])
    tail = (proc.stderr or "").strip().splitlines()[-5:]
    return {"ok": False, "error": "The analysis stopped unexpectedly. " + " | ".join(tail)[:1500]}


def child_env(provider: str, api_key: str) -> dict:
    env = {k: v for k, v in os.environ.items()
           if k in _PASSTHROUGH_ENV
           or (k.startswith(_TRADINGAGENTS_PREFIX) and not k.endswith(_BLOCKED_SUFFIXES))}
    env["PYTHONUNBUFFERED"] = "1"
    env[api_key_env(provider)] = api_key
    return env


class JobRunner:
    def __init__(self, settings: Settings, db: Database, vault: KeyVault,
                 launcher: Launcher = subprocess_launcher):
        self.settings = settings
        self.db = db
        self.vault = vault
        self.launcher = launcher
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._threads: list[threading.Thread] = []

    # --- lifecycle ---------------------------------------------------------

    def start(self) -> None:
        interrupted = self.db.fail_interrupted_runs()
        if interrupted:
            log.warning("Marked %d interrupted run(s) as failed", interrupted)
        for n in range(self.settings.max_concurrent_runs):
            self._spawn(self._worker_loop, f"ta-web-worker-{n}")
        self._spawn(self._scheduler_loop, "ta-web-scheduler")

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def notify(self) -> None:
        """Wake a worker now that a run was queued."""
        self._wake.set()

    def _spawn(self, target, name: str) -> None:
        thread = threading.Thread(target=target, name=name, daemon=True)
        thread.start()
        self._threads.append(thread)

    # --- running analyses --------------------------------------------------

    def _worker_loop(self) -> None:
        while not self._stop.is_set():
            if not self.process_one():
                self._wake.wait(timeout=5)
                self._wake.clear()

    def process_one(self) -> bool:
        """Run the oldest queued analysis, if any. Returns whether one ran."""
        run = self.db.claim_next_run()
        if run is None:
            return False
        try:
            self._execute(run)
        except Exception as exc:  # noqa: BLE001 - a worker thread must never die
            log.exception("Run %s failed", run["id"])
            self.db.finish_run(run["id"], status="failed", error=f"Internal error: {exc}"[:2000])
        return True

    def _execute(self, run) -> None:
        settings_row = self.db.get_settings(run["user_id"])
        api_key = self.vault.decrypt(settings_row["api_key_enc"]) if settings_row["api_key_enc"] else None
        if not api_key:
            self.db.finish_run(run["id"], status="failed",
                               error="No API key saved. Add one under Settings.")
            return
        if not (settings_row["deep_model"] and settings_row["quick_model"]):
            self.db.finish_run(run["id"], status="failed",
                               error="No AI models chosen. Pick them under Settings.")
            return

        user_dir = self.settings.runs_dir / str(run["user_id"])
        report_dir = user_dir / str(run["id"])
        job = {
            "ticker": run["ticker"],
            "trade_date": run["trade_date"],
            "asset_type": run["asset_type"],
            "provider": settings_row["provider"],
            "deep_model": settings_row["deep_model"],
            "quick_model": settings_row["quick_model"],
            "report_dir": str(report_dir),
            "results_dir": str(user_dir / "logs"),
            "memory_log_path": str(user_dir / "memory" / "trading_memory.md"),
            "cache_dir": str(self.settings.data_dir / "cache"),
        }
        result = self.launcher(job, child_env(settings_row["provider"], api_key),
                               self.settings.run_timeout_minutes * 60)
        if result.get("ok"):
            self.db.finish_run(run["id"], status="done", decision=result.get("decision"),
                               report_dir=str(report_dir))
            self._maybe_email(run["id"])
        else:
            self.db.finish_run(run["id"], status="failed",
                               error=str(result.get("error") or "Unknown error")[:2000])

    def _maybe_email(self, run_id: int) -> None:
        run = self.db.get_run(run_id)
        if not self.settings.email_enabled or not self.db.get_settings(run["user_id"])["email_reports"]:
            return
        user = self.db.get_user(run["user_id"])
        path = report_file(self.settings.runs_dir, run["report_dir"])
        summary = summary_text(path.read_text(encoding="utf-8")) if path else ""
        subject, body = mailer.report_ready_email(self.settings, run, summary)
        mailer.send(self.settings, user["email"], subject, body)

    # --- daily watchlist reports -------------------------------------------

    def _scheduler_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.queue_daily_runs(datetime.now(UTC))
            except Exception:  # noqa: BLE001
                log.exception("Daily scheduler failed")
            self._stop.wait(timeout=60)

    def queue_daily_runs(self, now: datetime) -> int:
        """Queue today's watchlist runs once the configured hour has passed."""
        if now.hour < self.settings.daily_run_hour_utc:
            return 0
        today = now.date().isoformat()
        queued = 0
        for row in self.db.daily_candidates(today):
            for ticker, asset_type in parse_watchlist(row["watchlist"]):
                self.db.create_run(row["user_id"], ticker, today, asset_type, source="daily")
                queued += 1
            self.db.update_settings(row["user_id"], last_daily_date=today)
        if queued:
            self.notify()
        return queued


def parse_watchlist(raw: str) -> list[tuple[str, str]]:
    """Stored watchlist text to (ticker, asset type) pairs, skipping bad entries."""
    from webapp.validation import clean_ticker

    pairs = []
    for item in raw.split(","):
        try:
            pairs.append(clean_ticker(item))
        except ValueError:
            continue
    return pairs


def ensure_dirs(settings: Settings) -> None:
    for path in (settings.data_dir, settings.runs_dir, settings.data_dir / "cache"):
        Path(path).mkdir(parents=True, exist_ok=True)
    os.chmod(settings.data_dir, 0o700)
