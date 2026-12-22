"""Mengirim tautan password lewat SMTP."""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from ..config import settings

log = logging.getLogger(__name__)


def link(token: str) -> str:
    # Token ditaruh setelah '#', jadi tidak terkirim ke server dan tidak masuk log akses atau Referer.
    return f"{settings.public_url}/masuk#token={token}"


def send_reset(email: str, token: str) -> None:
    pesan = EmailMessage()
    pesan["Subject"], pesan["From"], pesan["To"] = "Ganti password Medasst", settings.smtp_from, email
    pesan.set_content(f"Buka tautan ini untuk membuat password baru. Berlaku 30 menit dan hanya sekali pakai.\n\n"
                      f"{link(token)}\n\nAbaikan email ini bila kamu tidak memintanya.")
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(pesan)
    except (OSError, smtplib.SMTPException) as e:
        log.error("Email reset password gagal dikirim: %s", type(e).__name__)
