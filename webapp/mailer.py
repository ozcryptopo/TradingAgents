"""Optional email notifications when a report is ready."""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from webapp.config import Settings

log = logging.getLogger(__name__)


def send(settings: Settings, to: str, subject: str, body: str) -> bool:
    if not settings.email_enabled:
        return False
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        context = ssl.create_default_context()
        if settings.smtp_port == 465:
            server = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, context=context,
                                      timeout=30)
        else:
            server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30)
            server.starttls(context=context)
        with server:
            if settings.smtp_user:
                server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(msg)
        return True
    except (OSError, smtplib.SMTPException):
        log.exception("Could not send email to %s", to)
        return False


def report_ready_email(settings: Settings, run, summary: str) -> tuple[str, str]:
    brand = settings.brand
    link = f"{settings.base_url}/runs/{run['id']}" if settings.base_url else ""
    subject = f"{brand.name}: {run['ticker']} report ready ({run['decision'] or 'see report'})"
    lines = [
        f"Your {run['ticker']} research report for {run['trade_date']} is ready.",
        f"Rating: {run['decision'] or 'see report'}",
        "",
    ]
    if link:
        lines += [f"Read it here: {link}", ""]
    lines += [
        summary,
        "",
        "For research and education only. Not financial advice.",
        f"— {brand.name}",
    ]
    return subject, "\n".join(lines)
