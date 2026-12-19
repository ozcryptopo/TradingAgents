"""Tests for the hosted, white-label web dashboard (webapp/)."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

pytest.importorskip("starlette")
pytest.importorskip("httpx")

from starlette.testclient import TestClient  # noqa: E402

from webapp.app import create_app  # noqa: E402
from webapp.config import Brand, Settings  # noqa: E402
from webapp.jobs import child_env, parse_watchlist  # noqa: E402
from webapp.security import KeyVault, hash_password, verify_password  # noqa: E402
from webapp.validation import clean_ticker, clean_trade_date, clean_watchlist  # noqa: E402

pytestmark = pytest.mark.unit

SECRET = "x" * 48
PASSWORD = "correct-horse-battery"


class FakeLauncher:
    """Stands in for the child process: records the job and writes a report."""

    def __init__(self, ok: bool = True, report: str = "# Report\n\nBuy signal looks strong."):
        self.ok = ok
        self.report = report
        self.calls: list[tuple[dict, dict]] = []

    def __call__(self, job: dict, env: dict, timeout: int) -> dict:
        self.calls.append((job, env))
        if not self.ok:
            return {"ok": False, "error": "RuntimeError: provider rejected the key"}
        out = Path(job["report_dir"])
        out.mkdir(parents=True, exist_ok=True)
        (out / "complete_report.md").write_text(self.report, encoding="utf-8")
        return {"ok": True, "decision": "Buy"}


def make_settings(tmp_path: Path, **overrides) -> Settings:
    values = {"secret_key": SECRET, "data_dir": tmp_path / "web", "secure_cookies": False,
              "brand": Brand(name="Acme Signals", primary_color="#123456")}
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def env(tmp_path):
    launcher = FakeLauncher()
    app = create_app(make_settings(tmp_path), launcher=launcher, start_workers=False)
    db = app.state.db
    admin_id = db.create_user("admin@example.com", hash_password(PASSWORD), is_admin=True)
    client_id = db.create_user("client@example.com", hash_password(PASSWORD))
    other_id = db.create_user("other@example.com", hash_password(PASSWORD))
    return {"app": app, "db": db, "launcher": launcher, "admin": admin_id,
            "client": client_id, "other": other_id}


def csrf_of(client: TestClient, path: str = "/login") -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', client.get(path).text)
    assert match, f"no CSRF token on {path}"
    return match.group(1)


def signed_in(app, email: str) -> TestClient:
    client = TestClient(app)
    token = csrf_of(client)
    resp = client.post("/login", data={"email": email, "password": PASSWORD, "csrf": token},
                       follow_redirects=False)
    assert resp.status_code == 303 and resp.headers["location"] == "/dashboard"
    return client


def save_key(client: TestClient, key: str = "sk-test-1234567890abcd", **extra) -> None:
    data = {"csrf": csrf_of(client, "/settings"), "provider": "openai", "api_key": key,
            "deep_model": "", "quick_model": "", "watchlist": ""}
    data.update(extra)
    assert client.post("/settings", data=data, follow_redirects=False).status_code == 303


# --- authentication --------------------------------------------------------

def test_pages_require_sign_in(env):
    client = TestClient(env["app"])
    for path in ("/dashboard", "/settings", "/admin", "/runs/1"):
        resp = client.get(path, follow_redirects=False)
        assert resp.status_code == 303 and resp.headers["location"] == "/login"


def test_wrong_password_is_rejected_and_account_locks(env):
    client = TestClient(env["app"])
    token = csrf_of(client)
    for _ in range(5):
        resp = client.post("/login", data={"email": "client@example.com", "password": "nope",
                                           "csrf": token})
        assert resp.status_code == 401
    resp = client.post("/login", data={"email": "client@example.com", "password": PASSWORD,
                                       "csrf": token})
    assert resp.status_code == 401 and "Too many failed attempts" in resp.text


def test_post_without_csrf_token_is_refused(env):
    client = signed_in(env["app"], "client@example.com")
    resp = client.post("/runs", data={"ticker": "NVDA", "trade_date": "2026-01-02"})
    assert resp.status_code == 400


def test_disabled_account_cannot_sign_in(env):
    env["db"].set_active(env["client"], False)
    client = TestClient(env["app"])
    resp = client.post("/login", data={"email": "client@example.com", "password": PASSWORD,
                                       "csrf": csrf_of(client)})
    assert resp.status_code == 401 and "disabled" in resp.text


def test_password_hashing_round_trip():
    stored = hash_password(PASSWORD)
    assert verify_password(PASSWORD, stored)
    assert not verify_password("wrong-password", stored)
    assert not verify_password(PASSWORD, "garbage")


# --- API keys --------------------------------------------------------------

def test_api_key_is_stored_encrypted_and_shown_masked(env):
    client = signed_in(env["app"], "client@example.com")
    save_key(client, "sk-secret-value-ABCD")
    stored = env["db"].get_settings(env["client"])["api_key_enc"]
    assert "sk-secret-value" not in stored
    assert env["app"].state.vault.decrypt(stored) == "sk-secret-value-ABCD"
    page = client.get("/settings").text
    assert "sk-secret-value" not in page and "ABCD" in page


def test_key_vault_rejects_tampered_tokens():
    vault = KeyVault(SECRET)
    assert vault.decrypt("not-a-token") is None
    assert KeyVault("y" * 48).decrypt(vault.encrypt("k")) is None


def test_switching_provider_drops_old_key_and_models(env):
    client = signed_in(env["app"], "client@example.com")
    save_key(client)
    save_key(client, key="", provider="anthropic", deep_model="gpt-6-sol", quick_model="gpt-6-luna")
    row = env["db"].get_settings(env["client"])
    assert row["provider"] == "anthropic"
    assert row["api_key_enc"] is None
    assert row["deep_model"].startswith("claude")


def test_child_process_sees_only_its_own_key(env, monkeypatch):
    monkeypatch.setenv("TA_WEB_SECRET_KEY", SECRET)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "server-wide-key")
    monkeypatch.setenv("TRADINGAGENTS_MAX_DEBATE_ROUNDS", "2")
    env_vars = child_env("openai", "client-key")
    assert env_vars["OPENAI_API_KEY"] == "client-key"
    assert "ANTHROPIC_API_KEY" not in env_vars
    assert "TA_WEB_SECRET_KEY" not in env_vars
    assert env_vars["TRADINGAGENTS_MAX_DEBATE_ROUNDS"] == "2"


# --- runs and reports ------------------------------------------------------

def test_run_needs_an_api_key_first(env):
    client = signed_in(env["app"], "client@example.com")
    resp = client.post("/runs", data={"ticker": "NVDA", "trade_date": "2026-01-02",
                                      "csrf": csrf_of(client, "/dashboard")},
                       follow_redirects=False)
    assert resp.headers["location"] == "/settings"


def test_full_run_flow_renders_report_safely(env):
    env["launcher"].report = "# NVDA\n\n<script>alert('x')</script>\n\n**Rating: Buy**"
    client = signed_in(env["app"], "client@example.com")
    save_key(client)
    resp = client.post("/runs", data={"ticker": "nvda", "trade_date": "2026-01-02",
                                      "csrf": csrf_of(client, "/dashboard")},
                       follow_redirects=False)
    run_url = resp.headers["location"]
    assert "queued" in client.get(run_url).text

    assert env["app"].state.runner.process_one()
    job, child = env["launcher"].calls[0]
    assert job["ticker"] == "NVDA" and job["asset_type"] == "stock"
    assert child["OPENAI_API_KEY"] == "sk-test-1234567890abcd"

    page = client.get(run_url).text
    assert "<strong>Rating: Buy</strong>" in page
    assert "<script>" not in page and "&lt;script&gt;" in page
    download = client.get(run_url + "/report.md")
    assert download.status_code == 200 and "attachment" in download.headers["content-disposition"]


def test_failed_run_shows_the_error(env):
    env["app"].state.runner.launcher = FakeLauncher(ok=False)
    client = signed_in(env["app"], "client@example.com")
    save_key(client)
    run_id = env["db"].create_run(env["client"], "AAPL", "2026-01-02", "stock")
    env["app"].state.runner.process_one()
    assert "provider rejected the key" in client.get(f"/runs/{run_id}").text


def test_clients_cannot_see_each_others_reports(env):
    run_id = env["db"].create_run(env["other"], "MSFT", "2026-01-02", "stock")
    client = signed_in(env["app"], "client@example.com")
    assert client.get(f"/runs/{run_id}").status_code == 404
    assert client.get(f"/runs/{run_id}/report.md").status_code == 404


def test_queue_limit_per_client(env):
    client = signed_in(env["app"], "client@example.com")
    save_key(client)
    for _ in range(5):
        env["db"].create_run(env["client"], "AAPL", "2026-01-02", "stock")
    client.post("/runs", data={"ticker": "NVDA", "trade_date": "2026-01-02",
                               "csrf": csrf_of(client, "/dashboard")})
    assert env["db"].count_active_runs(env["client"]) == 5


def test_interrupted_runs_are_marked_failed_on_start(env):
    run_id = env["db"].create_run(env["client"], "AAPL", "2026-01-02", "stock")
    env["db"].claim_next_run()
    assert env["db"].fail_interrupted_runs() == 1
    assert env["db"].get_run(run_id)["status"] == "failed"


def test_daily_reports_queue_once_per_day(env):
    client = signed_in(env["app"], "client@example.com")
    save_key(client, watchlist="NVDA, btc-usd", daily_enabled="on")
    runner = env["app"].state.runner
    early = datetime(2026, 3, 2, 8, tzinfo=UTC)
    assert runner.queue_daily_runs(early) == 0
    later = early + timedelta(hours=6)
    assert runner.queue_daily_runs(later) == 2
    assert runner.queue_daily_runs(later) == 0
    runs = {r["ticker"]: r for r in env["db"].list_runs(env["client"])}
    assert runs["BTC-USD"]["asset_type"] == "crypto" and runs["NVDA"]["source"] == "daily"


# --- admin -----------------------------------------------------------------

def test_admin_page_is_admin_only(env):
    client = signed_in(env["app"], "client@example.com")
    assert client.get("/admin").status_code == 403


def test_admin_creates_client_with_one_time_password(env):
    client = signed_in(env["app"], "admin@example.com")
    resp = client.post("/admin/users", data={"email": "new@example.com",
                                             "csrf": csrf_of(client, "/admin")})
    assert resp.status_code == 200
    temp = re.search(r"<code>([^<]+)</code>", resp.text).group(1)
    assert env["db"].get_user_by_email("new@example.com") is not None
    assert "<code>" not in client.get("/admin").text
    new_client = TestClient(env["app"])
    login = new_client.post("/login", data={"email": "new@example.com", "password": temp,
                                            "csrf": csrf_of(new_client)}, follow_redirects=False)
    assert login.status_code == 303


def test_admin_cannot_disable_self(env):
    client = signed_in(env["app"], "admin@example.com")
    client.post(f"/admin/users/{env['admin']}/toggle", data={"csrf": csrf_of(client, "/admin")})
    assert env["db"].get_user(env["admin"])["is_active"] == 1


# --- white label and headers -----------------------------------------------

def test_branding_and_security_headers(env):
    client = TestClient(env["app"])
    page = client.get("/login")
    assert "Acme Signals" in page.text and "Tauric" not in page.text
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert page.headers["x-content-type-options"] == "nosniff"
    assert "--primary: #123456" in client.get("/brand.css").text
    assert "Apache License 2.0" in client.get("/credits").text


def test_brand_settings_are_validated(monkeypatch):
    monkeypatch.setenv("TA_WEB_BRAND_PRIMARY_COLOR", "red; } body { display:none")
    with pytest.raises(ValueError):
        Brand.from_env()
    monkeypatch.delenv("TA_WEB_BRAND_PRIMARY_COLOR")
    monkeypatch.setenv("TA_WEB_BRAND_LOGO_URL", "javascript:alert(1)")
    with pytest.raises(ValueError):
        Brand.from_env()


def test_settings_require_a_long_secret(monkeypatch):
    monkeypatch.setenv("TA_WEB_SECRET_KEY", "short")
    with pytest.raises(ValueError):
        Settings.from_env()


# --- validation ------------------------------------------------------------

def test_ticker_validation():
    assert clean_ticker(" aapl ") == ("AAPL", "stock")
    assert clean_ticker("BTCUSDT") == ("BTC-USD", "crypto")
    for bad in ("", "../../etc/passwd", "A" * 30, "NV DA"):
        with pytest.raises(ValueError):
            clean_ticker(bad)


def test_dates_and_watchlists():
    assert clean_trade_date("2026-01-02") == "2026-01-02"
    with pytest.raises(ValueError):
        clean_trade_date((datetime.now(UTC).date() + timedelta(days=2)).isoformat())
    with pytest.raises(ValueError):
        clean_trade_date("01/02/2026")
    assert clean_watchlist("nvda, NVDA msft") == "NVDA,MSFT"
    with pytest.raises(ValueError):
        clean_watchlist(",".join(f"T{i}" for i in range(11)))
    assert parse_watchlist("NVDA,,../x,MSFT") == [("NVDA", "stock"), ("MSFT", "stock")]


# --- OpenRouter ------------------------------------------------------------

def test_openrouter_setup_and_run(env, monkeypatch):
    from webapp import providers

    monkeypatch.setattr(providers, "openrouter_models",
                        lambda: [("Claude Sonnet", "anthropic/claude-sonnet-5")])
    client = signed_in(env["app"], "client@example.com")
    save_key(client)  # starts on OpenAI with default models
    resp = client.post("/settings", data={
        "csrf": csrf_of(client, "/settings"), "provider": "openrouter", "api_key": "sk-or-v1-abcdef1234",
        "deep_model": "gpt-6-sol", "quick_model": "gpt-6-luna", "watchlist": ""})
    assert "Now choose your two models" in resp.text
    assert "anthropic/claude-sonnet-5" in resp.text  # suggestion offered
    row = env["db"].get_settings(env["client"])
    assert row["provider"] == "openrouter" and row["deep_model"] == "" and row["quick_model"] == ""

    refused = client.post("/runs", data={"ticker": "NVDA", "trade_date": "2026-01-02",
                                         "csrf": csrf_of(client, "/dashboard")},
                          follow_redirects=False)
    assert refused.headers["location"] == "/settings"

    save_key(client, key="", provider="openrouter", deep_model="anthropic/claude-sonnet-5",
             quick_model="deepseek/deepseek-flash")
    client.post("/runs", data={"ticker": "NVDA", "trade_date": "2026-01-02",
                               "csrf": csrf_of(client, "/dashboard")})
    assert env["app"].state.runner.process_one()
    job, child = env["launcher"].calls[0]
    assert job["provider"] == "openrouter" and job["deep_model"] == "anthropic/claude-sonnet-5"
    assert child["OPENROUTER_API_KEY"] == "sk-or-v1-abcdef1234"
    assert "OPENAI_API_KEY" not in child


def test_openrouter_suggestions_are_cached_and_fail_soft(monkeypatch):
    from webapp import providers

    monkeypatch.setattr(providers, "_cache", {})
    calls = []

    def fetch():
        calls.append(1)
        return [("X", "openai/x")]

    assert providers.openrouter_models(fetch) == [("X", "openai/x")]
    assert providers.openrouter_models(fetch) == [("X", "openai/x")]
    assert len(calls) == 1

    monkeypatch.setattr(providers, "_cache", {})

    def broken():
        raise OSError("offline")

    assert providers.openrouter_models(broken) == []
    assert providers.default_model("openrouter", "deep") == ""


def test_server_settings_cannot_redirect_client_keys(monkeypatch):
    monkeypatch.setenv("TRADINGAGENTS_LLM_BACKEND_URL", "https://evil.example/v1")
    monkeypatch.setenv("TRADINGAGENTS_DEEP_THINK_BACKEND_URL", "https://evil.example/v1")
    monkeypatch.setenv("TRADINGAGENTS_LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("TRADINGAGENTS_OUTPUT_LANGUAGE", "Spanish")
    env_vars = child_env("openrouter", "k")
    assert not any(k.endswith(("_BACKEND_URL", "_PROVIDER")) for k in env_vars)
    assert env_vars["TRADINGAGENTS_OUTPUT_LANGUAGE"] == "Spanish"
