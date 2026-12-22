"""Mengirim tautan password lewat SMTP."""
from __future__ import annotations

import logging
import smtplib
import ssl
from datetime import date
from email.message import EmailMessage

from ..config import settings

log = logging.getLogger(__name__)


def link(token: str) -> str:
    # Token ditaruh setelah '#', jadi tidak terkirim ke server dan tidak masuk log akses atau Referer.
    return f"{settings.public_url}/masuk#token={token}"


def send_reset(email: str, token: str) -> None:
    _send(email, "Ganti password Medasst",
          f"Buka tautan ini untuk membuat password baru. Berlaku 30 menit dan hanya sekali pakai.\n\n{link(token)}\n\n"
          "Abaikan email ini bila kamu tidak memintanya.")


def send_invite(email: str, token: str) -> None:
    _send(email, "Undangan Medasst",
          f"Kamu diundang memakai Medasst. Buka tautan ini untuk membuat password. Berlaku 3 hari.\n\n{link(token)}")


def send_expiring(email: str, fitur: str, akhir: date, sisa: int) -> None:
    kapan = "hari ini" if sisa == 0 else f"{sisa} hari lagi"
    _send(email, f"Paket Medasst berakhir {kapan}",
          f"Fitur {fitur} berakhir {kapan}, yaitu pada {akhir:%d-%m-%Y}. Hubungi Medasst untuk memperpanjang.\n\n"
          "Pencatatan manual, peringatan keselamatan, log audit, dan ekspor data tetap bisa dipakai.")


def send_alert(email: str, tingkat: str, judul: str) -> None:
    _send(email, f"Peringatan keamanan Medasst ({tingkat})",
          f"{judul}.\n\nBuka menu Keamanan di {settings.public_url} untuk memeriksanya.")


def _send(email: str, judul: str, isi: str) -> None:
    pesan = EmailMessage()
    pesan["Subject"], pesan["From"], pesan["To"] = judul, settings.smtp_from, email
    pesan.set_content(isi)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(pesan)
    except (OSError, smtplib.SMTPException) as e:
        log.error("Email gagal dikirim: %s", type(e).__name__)
