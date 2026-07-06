"""Owner email for escalations (spec §7). If SMTP isn't configured (or a send fails), the
email is logged clearly instead of crashing — wire real SMTP later by filling the .env vars.
"""

import logging
import smtplib
from email.message import EmailMessage

from app.config import settings

log = logging.getLogger(__name__)


def send_email(to: str, subject: str, body: str) -> None:
    if not settings.smtp_host:
        log.warning("[EMAIL not sent — SMTP unconfigured] to=%s | subject=%s | body=%s",
                    to or "(no recipient)", subject, body)
        return
    msg = EmailMessage()
    msg["From"] = settings.smtp_user or "noreply@localhost"
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port) as s:
            s.starttls()
            if settings.smtp_user:
                s.login(settings.smtp_user, settings.smtp_pass)
            s.send_message(msg)
        log.info("[EMAIL sent] to=%s subject=%s", to, subject)
    except Exception as e:  # noqa: BLE001 — never let a notification failure break the pipeline
        log.warning("[EMAIL send failed — logging instead] to=%s | subject=%s | body=%s | err=%r",
                    to, subject, body, e)
