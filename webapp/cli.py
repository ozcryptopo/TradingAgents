"""Command line for the hosted dashboard: serve it and manage accounts.

    tradingagents-web serve
    tradingagents-web create-user owner@example.com --admin
    tradingagents-web reset-password client@example.com
    tradingagents-web list-users
"""

from __future__ import annotations

import argparse
import getpass
import logging
import secrets
import sys

from webapp.config import Settings
from webapp.db import Database
from webapp.jobs import ensure_dirs
from webapp.security import hash_password, password_problem
from webapp.validation import clean_email


def _read_password(args) -> str:
    if args.generate:
        return secrets.token_urlsafe(12)
    if args.password_stdin:
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("Password: ")
    if first != getpass.getpass("Repeat password: "):
        raise SystemExit("Passwords do not match.")
    return first


def _db() -> Database:
    settings = Settings.from_env()
    ensure_dirs(settings)
    return Database(settings.db_path)


def cmd_serve(args) -> int:
    import uvicorn

    from webapp.app import create_app

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = create_app(Settings.from_env())
    uvicorn.run(app, host=args.host, port=args.port, proxy_headers=True,
                forwarded_allow_ips=args.forwarded_allow_ips, log_level="info")
    return 0


def cmd_create_user(args) -> int:
    db = _db()
    email = clean_email(args.email)
    if db.get_user_by_email(email):
        raise SystemExit(f"An account for {email} already exists.")
    password = _read_password(args)
    problem = password_problem(password)
    if problem:
        raise SystemExit(problem)
    db.create_user(email, hash_password(password), is_admin=args.admin)
    print(f"Created {'admin' if args.admin else 'client'} account for {email}.")
    if args.generate:
        print(f"Temporary password: {password}")
    return 0


def cmd_reset_password(args) -> int:
    db = _db()
    user = db.get_user_by_email(args.email)
    if user is None:
        raise SystemExit(f"No account for {args.email}.")
    password = _read_password(args)
    problem = password_problem(password)
    if problem:
        raise SystemExit(problem)
    db.set_password(user["id"], hash_password(password))
    print(f"Password reset for {user['email']}.")
    if args.generate:
        print(f"Temporary password: {password}")
    return 0


def cmd_list_users(args) -> int:
    for u in _db().list_users():
        role = "admin " if u["is_admin"] else "client"
        state = "active  " if u["is_active"] else "disabled"
        print(f"{u['id']:>4}  {role}  {state}  {u['run_count']:>5} reports  {u['email']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tradingagents-web", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Run the web dashboard")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--forwarded-allow-ips", default="127.0.0.1",
                       help="Reverse proxies trusted for X-Forwarded-* headers")
    serve.set_defaults(func=cmd_serve)

    for name, func, help_text in (
        ("create-user", cmd_create_user, "Create an account"),
        ("reset-password", cmd_reset_password, "Set a new password for an account"),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("email")
        if name == "create-user":
            p.add_argument("--admin", action="store_true", help="Can manage client accounts")
        group = p.add_mutually_exclusive_group()
        group.add_argument("--generate", action="store_true", help="Generate and print a password")
        group.add_argument("--password-stdin", action="store_true", help="Read the password from stdin")
        p.set_defaults(func=func)

    sub.add_parser("list-users", help="List accounts").set_defaults(func=cmd_list_users)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    sys.exit(main())
