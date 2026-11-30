from __future__ import annotations

import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.notification import Notification
from app.models.user import User


def create_notification(
    db: Session,
    recipient: User,
    event_type: str,
    title: str,
    message: str,
    settings: Settings,
    email_allowed: bool = True,
    *,
    case_id: UUID | None = None,
    pipeline_run_id: UUID | None = None,
) -> Notification:
    """Store a notification and send its e-mail when SMTP and the preference allow it."""
    notification = Notification(
        recipient_user_id=recipient.id,
        case_id=case_id,
        pipeline_run_id=pipeline_run_id,
        event_type=event_type,
        title=title,
        message=message,
        email_status="pending"
        if _smtp_ready(settings) and email_allowed
        else "disabled",
    )
    db.add(notification)
    if notification.email_status != "pending":
        return notification
    try:
        _send_email(
            settings=settings,
            to_email=recipient.email,
            subject=title,
            body=message,
        )
    except Exception as exc:
        notification.email_status = "failed"
        notification.email_error = str(exc)[:2000]
    else:
        notification.email_status = "sent"
        notification.email_sent_at = datetime.utcnow()
    return notification


def _smtp_ready(settings: Settings) -> bool:
    return bool(
        settings.notifications_email_enabled
        and settings.smtp_host
        and settings.smtp_from_email
    )


def _send_email(
    settings: Settings,
    to_email: str,
    subject: str,
    body: str,
) -> None:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.smtp_from_email or ""
    message["To"] = to_email
    message.set_content(body)

    with smtplib.SMTP(settings.smtp_host or "", settings.smtp_port, timeout=10) as smtp:
        if settings.smtp_use_tls:
            smtp.ehlo()
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
        if settings.smtp_username and settings.smtp_password:
            smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(message)

