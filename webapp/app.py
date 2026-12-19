"""The dashboard's web routes."""

from __future__ import annotations

import contextlib
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from webapp import providers
from webapp.config import Settings
from webapp.db import Database
from webapp.jobs import JobRunner, Launcher, ensure_dirs, subprocess_launcher
from webapp.reports import render_markdown, report_file
from webapp.security import (
    KeyVault,
    csrf_matches,
    hash_password,
    mask_key,
    new_csrf_token,
    password_problem,
    verify_password,
)
from webapp.validation import clean_email, clean_ticker, clean_trade_date, clean_watchlist

HERE = Path(__file__).parent
MAX_ACTIVE_RUNS_PER_CLIENT = 5
LOCK_AFTER_FAILURES = 5
LOCK_MINUTES = 15
# A real hash, so a login for an unknown email costs the same time as a wrong password.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def _security_headers(response: Response) -> Response:
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' https: data:; style-src 'self'; "
        "script-src 'none'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def create_app(settings: Settings, launcher: Launcher = subprocess_launcher,
               start_workers: bool = True) -> Starlette:
    ensure_dirs(settings)
    db = Database(settings.db_path)
    vault = KeyVault(settings.secret_key)
    runner = JobRunner(settings, db, vault, launcher=launcher)
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    templates.env.globals["brand"] = settings.brand

    # --- helpers -----------------------------------------------------------

    def csrf_token(request: Request) -> str:
        token = request.session.get("csrf")
        if not token:
            token = request.session["csrf"] = new_csrf_token()
        return token

    def render(request: Request, name: str, status_code: int = 200, **context) -> Response:
        context.update(user=current_user(request), csrf=csrf_token(request))
        response = templates.TemplateResponse(request, name, context, status_code=status_code)
        return _security_headers(response)

    def redirect(url: str, flash: str | None = None, request: Request | None = None) -> Response:
        if flash and request is not None:
            request.session["flash"] = flash
        return _security_headers(RedirectResponse(url, status_code=303))

    def current_user(request: Request):
        user_id = request.session.get("uid")
        if not user_id:
            return None
        user = db.get_user(user_id)
        if user is None or not user["is_active"]:
            request.session.clear()
            return None
        return user

    def require_user(request: Request, admin: bool = False):
        user = current_user(request)
        if user is None:
            raise HTTPException(status_code=303, headers={"Location": "/login"})
        if admin and not user["is_admin"]:
            raise HTTPException(status_code=403, detail="Admins only.")
        return user

    async def form_with_csrf(request: Request):
        form = await request.form()
        if not csrf_matches(request.session.get("csrf"), form.get("csrf")):
            raise HTTPException(status_code=400, detail="Your session expired. Go back and try again.")
        return form

    def pop_flash(request: Request) -> str | None:
        return request.session.pop("flash", None)

    # --- pages -------------------------------------------------------------

    async def home(request: Request):
        return redirect("/dashboard" if current_user(request) else "/login")

    async def login(request: Request):
        if request.method == "GET":
            if current_user(request):
                return redirect("/dashboard")
            return render(request, "login.html", flash=pop_flash(request))
        form = await form_with_csrf(request)
        email = str(form.get("email", "")).strip().lower()
        password = str(form.get("password", ""))
        user = db.get_user_by_email(email) if email else None
        error = "Wrong email or password."
        if user is None:
            verify_password(password, _DUMMY_HASH)
        elif user["locked_until"] and user["locked_until"] > datetime.now(UTC).isoformat():
            error = f"Too many failed attempts. Try again in {LOCK_MINUTES} minutes."
        elif not user["is_active"]:
            error = "This account is disabled. Contact support."
        elif verify_password(password, user["password_hash"]):
            db.record_login_success(user["id"])
            request.session.clear()
            request.session["uid"] = user["id"]
            return redirect("/dashboard")
        else:
            lock_until = (datetime.now(UTC) + timedelta(minutes=LOCK_MINUTES)).isoformat()
            db.record_login_failure(user["id"], LOCK_AFTER_FAILURES, lock_until)
        return render(request, "login.html", status_code=401, error=error, email=email)

    async def logout(request: Request):
        await form_with_csrf(request)
        request.session.clear()
        return redirect("/login")

    async def dashboard(request: Request):
        user = require_user(request)
        client = db.get_settings(user["id"])
        return render(
            request, "dashboard.html",
            runs=db.list_runs(user["id"]),
            has_key=bool(client["api_key_enc"]),
            watchlist=[t for t in client["watchlist"].split(",") if t],
            today=datetime.now(UTC).date().isoformat(),
            flash=pop_flash(request),
        )

    async def create_run(request: Request):
        user = require_user(request)
        form = await form_with_csrf(request)
        client = db.get_settings(user["id"])
        if not client["api_key_enc"]:
            return redirect("/settings", "Add your AI provider API key before running an analysis.",
                            request)
        if not (client["deep_model"] and client["quick_model"]):
            return redirect("/settings", "Choose your AI models before running an analysis.",
                            request)
        try:
            ticker, asset_type = clean_ticker(str(form.get("ticker", "")))
            trade_date = clean_trade_date(str(form.get("trade_date", "")))
        except ValueError as exc:
            return redirect("/dashboard", str(exc), request)
        if db.count_active_runs(user["id"]) >= MAX_ACTIVE_RUNS_PER_CLIENT:
            return redirect("/dashboard", f"You already have {MAX_ACTIVE_RUNS_PER_CLIENT} analyses "
                                          "waiting. Wait for one to finish.", request)
        run_id = db.create_run(user["id"], ticker, trade_date, asset_type)
        runner.notify()
        return redirect(f"/runs/{run_id}")

    def own_run(request: Request):
        user = require_user(request)
        run = db.get_run(int(request.path_params["run_id"]), user_id=user["id"])
        if run is None:
            raise HTTPException(status_code=404, detail="Report not found.")
        return run

    async def run_detail(request: Request):
        run = own_run(request)
        report_html = None
        if run["status"] == "done":
            path = report_file(settings.runs_dir, run["report_dir"])
            if path:
                report_html = render_markdown(path.read_text(encoding="utf-8"))
        return render(request, "run.html", run=run, report_html=report_html,
                      refresh=run["status"] in ("queued", "running"))

    async def run_markdown(request: Request):
        run = own_run(request)
        path = report_file(settings.runs_dir, run["report_dir"])
        if path is None:
            raise HTTPException(status_code=404, detail="Report not found.")
        filename = f"{run['ticker']}_{run['trade_date']}_report.md".replace("^", "")
        return _security_headers(PlainTextResponse(
            path.read_text(encoding="utf-8"),
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            media_type="text/markdown; charset=utf-8",
        ))

    async def settings_page(request: Request):
        user = require_user(request)
        client = db.get_settings(user["id"])
        if request.method == "POST":
            form = await form_with_csrf(request)
            provider = str(form.get("provider", ""))
            deep = str(form.get("deep_model", "")).strip()
            quick = str(form.get("quick_model", "")).strip()
            old = client["provider"]
            if provider != old and old in providers.PROVIDERS:
                # The old provider's model names (as the form showed them) will not
                # work with the new one, so fall back to the new provider's defaults.
                if deep == (client["deep_model"] or providers.default_model(old, "deep")):
                    deep = ""
                if quick == (client["quick_model"] or providers.default_model(old, "quick")):
                    quick = ""
            if provider in providers.PROVIDERS:
                deep = deep or providers.default_model(provider, "deep")
                quick = quick or providers.default_model(provider, "quick")
            new_key = str(form.get("api_key", "")).strip()
            try:
                if provider not in providers.PROVIDERS:
                    raise ValueError("Pick an AI provider.")
                for model in (deep, quick):
                    # A live-listed provider (OpenRouter) may be saved before models are
                    # picked; runs are refused until both are set.
                    if model and not providers.valid_model_id(model):
                        raise ValueError("Model names may only use letters, numbers and . _ : / -")
                    if not model and provider not in providers.LIVE_LISTED:
                        raise ValueError("Enter both model names.")
                watchlist = clean_watchlist(str(form.get("watchlist", "")))
                if new_key and len(new_key) > 500:
                    raise ValueError("That API key is too long.")
            except ValueError as exc:
                return redirect("/settings", str(exc), request)
            fields = {
                "provider": provider, "deep_model": deep, "quick_model": quick, "watchlist": watchlist,
                "daily_enabled": int(form.get("daily_enabled") == "on"),
                "email_reports": int(form.get("email_reports") == "on"),
            }
            if provider != client["provider"] and not new_key:
                fields["api_key_enc"] = None  # a key for the old provider will not work
            if new_key:
                fields["api_key_enc"] = vault.encrypt(new_key)
            if form.get("remove_key") == "on":
                fields["api_key_enc"] = None
            db.update_settings(user["id"], **fields)
            if not (deep and quick):
                return redirect("/settings", "Saved. Now choose your two models below "
                                             "(see openrouter.ai/models for names).", request)
            return redirect("/settings", "Settings saved.", request)

        key = vault.decrypt(client["api_key_enc"]) if client["api_key_enc"] else None
        provider = client["provider"] if client["provider"] in providers.PROVIDERS else "openai"
        return render(
            request, "settings.html",
            client=client,
            provider=provider,
            providers=providers.PROVIDERS,
            deep_model=client["deep_model"] or providers.default_model(provider, "deep"),
            quick_model=client["quick_model"] or providers.default_model(provider, "quick"),
            deep_choices=await run_in_threadpool(providers.model_choices, provider, "deep"),
            quick_choices=await run_in_threadpool(providers.model_choices, provider, "quick"),
            live_listed=provider in providers.LIVE_LISTED,
            key_hint=mask_key(key) if key else None,
            email_enabled=settings.email_enabled,
            daily_hour=settings.daily_run_hour_utc,
            flash=pop_flash(request),
        )

    async def change_password(request: Request):
        user = require_user(request)
        if request.method == "GET":
            return render(request, "password.html", flash=pop_flash(request))
        form = await form_with_csrf(request)
        current = str(form.get("current_password", ""))
        new = str(form.get("new_password", ""))
        if not verify_password(current, user["password_hash"]):
            return redirect("/account/password", "Your current password is wrong.", request)
        problem = password_problem(new)
        if problem:
            return redirect("/account/password", problem, request)
        if new != str(form.get("confirm_password", "")):
            return redirect("/account/password", "The new passwords do not match.", request)
        db.set_password(user["id"], hash_password(new))
        return redirect("/dashboard", "Password changed.", request)

    # --- admin -------------------------------------------------------------

    async def admin(request: Request):
        require_user(request, admin=True)
        return render(request, "admin.html", users=db.list_users(), flash=pop_flash(request),
                      temp_password=request.session.pop("temp_password", None))

    async def admin_create_user(request: Request):
        require_user(request, admin=True)
        form = await form_with_csrf(request)
        try:
            email = clean_email(str(form.get("email", "")))
        except ValueError as exc:
            return redirect("/admin", str(exc), request)
        if db.get_user_by_email(email):
            return redirect("/admin", "An account with that email already exists.", request)
        temp = secrets.token_urlsafe(12)
        db.create_user(email, hash_password(temp), is_admin=form.get("is_admin") == "on")
        request.session["temp_password"] = {"email": email, "password": temp}
        return redirect("/admin", f"Account created for {email}.", request)

    async def admin_toggle_user(request: Request):
        me = require_user(request, admin=True)
        await form_with_csrf(request)
        user = db.get_user(int(request.path_params["user_id"]))
        if user is None:
            raise HTTPException(status_code=404)
        if user["id"] == me["id"]:
            return redirect("/admin", "You cannot disable your own account.", request)
        db.set_active(user["id"], not user["is_active"])
        state = "enabled" if not user["is_active"] else "disabled"
        return redirect("/admin", f"{user['email']} {state}.", request)

    async def admin_reset_password(request: Request):
        require_user(request, admin=True)
        await form_with_csrf(request)
        user = db.get_user(int(request.path_params["user_id"]))
        if user is None:
            raise HTTPException(status_code=404)
        temp = secrets.token_urlsafe(12)
        db.set_password(user["id"], hash_password(temp))
        request.session["temp_password"] = {"email": user["email"], "password": temp}
        return redirect("/admin", f"Password reset for {user['email']}.", request)

    # --- misc --------------------------------------------------------------

    async def credits(request: Request):
        return render(request, "credits.html")

    async def brand_css(request: Request):
        b = settings.brand
        css = f":root {{ --primary: {b.primary_color}; --accent: {b.accent_color}; }}\n"
        return _security_headers(Response(css, media_type="text/css",
                                          headers={"Cache-Control": "public, max-age=300"}))

    async def healthz(request: Request):
        return PlainTextResponse("ok")

    async def http_error(request: Request, exc: HTTPException):
        if exc.status_code == 303 and exc.headers:
            return redirect(exc.headers["Location"])
        return render(request, "error.html", status_code=exc.status_code,
                      message=exc.detail or "Something went wrong.")

    @contextlib.asynccontextmanager
    async def lifespan(app):
        if start_workers:
            runner.start()
        yield
        runner.stop()

    routes = [
        Route("/", home),
        Route("/login", login, methods=["GET", "POST"]),
        Route("/logout", logout, methods=["POST"]),
        Route("/dashboard", dashboard),
        Route("/runs", create_run, methods=["POST"]),
        Route("/runs/{run_id:int}", run_detail),
        Route("/runs/{run_id:int}/report.md", run_markdown),
        Route("/settings", settings_page, methods=["GET", "POST"]),
        Route("/account/password", change_password, methods=["GET", "POST"]),
        Route("/admin", admin),
        Route("/admin/users", admin_create_user, methods=["POST"]),
        Route("/admin/users/{user_id:int}/toggle", admin_toggle_user, methods=["POST"]),
        Route("/admin/users/{user_id:int}/reset-password", admin_reset_password, methods=["POST"]),
        Route("/credits", credits),
        Route("/brand.css", brand_css),
        Route("/healthz", healthz),
        Mount("/static", StaticFiles(directory=str(HERE / "static")), name="static"),
    ]
    middleware = [
        Middleware(
            SessionMiddleware,
            secret_key=settings.secret_key,
            session_cookie="ta_session",
            max_age=12 * 3600,
            same_site="lax",
            https_only=settings.secure_cookies,
        )
    ]
    app = Starlette(routes=routes, middleware=middleware, lifespan=lifespan,
                    exception_handlers={HTTPException: http_error})
    app.state.db = db
    app.state.runner = runner
    app.state.vault = vault
    return app
