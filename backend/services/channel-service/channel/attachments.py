"""Process stored Gmail PDF references without blocking message ingestion."""

import logging
import re
import socket
import struct
import subprocess
import sys
from pathlib import Path

from common.config import Settings
from common.risk_rules import normalize
from googleapiclient.errors import HttpError
from sqlalchemy import select

from channel.adapters import GmailAdapter
from channel.models import Attachment, Message

log = logging.getLogger(__name__)
MAX_PDF_BYTES = 10 * 1024 * 1024
CV_CONTEXT = re.compile(r"\b(cv|curriculum vitae|resume|candidature|job application)\b")
CV_SECTIONS = (
    re.compile(r"\b(experiences?|parcours professionnel|employment history)\b"),
    re.compile(r"\b(formations?|education|diplomes?)\b"),
    re.compile(r"\b(competences|skills|qualifications)\b"),
)


def looks_like_cv(filename: str, subject: str, text: str) -> bool:
    context = normalize(f"{filename} {subject}").replace("_", " ")
    sample = normalize(text)
    explicit = CV_CONTEXT.search(context) or CV_CONTEXT.search(sample)
    if not explicit and re.search(r"\b(facture|invoice|receipt|devis|bon de commande)\b", context):
        return False
    sections = sum(bool(section.search(sample)) for section in CV_SECTIONS)
    return sections == len(CV_SECTIONS) or (bool(explicit) and sections >= 2)


def scan_pdf(data: bytes, host: str, port: int) -> bool:
    """Return True only for an explicit clean result from ClamAV."""
    with socket.create_connection((host, port), timeout=8) as connection:
        connection.sendall(b"zINSTREAM\x00")
        for start in range(0, len(data), 65536):
            chunk = data[start : start + 65536]
            connection.sendall(struct.pack("!I", len(chunk)) + chunk)
        connection.sendall(struct.pack("!I", 0))
        with connection.makefile("rb") as response:
            result = response.read(512).rstrip(b"\x00\r\n")
    if result == b"stream: OK":
        return True
    if result.endswith(b" FOUND"):
        return False
    raise OSError("Unexpected ClamAV scan response")


def process_pdf(attachment: Attachment, message: Message, gmail: GmailAdapter, settings: Settings) -> None:
    if attachment.size > MAX_PDF_BYTES:
        attachment.status = "too_large"
        return
    try:
        data = gmail.fetch_pdf(message.external_id, attachment.part_id, attachment.provider_id, MAX_PDF_BYTES)
    except ValueError:
        attachment.status = "invalid"
        return
    if len(data) > MAX_PDF_BYTES:
        attachment.status = "too_large"
        return
    if not data.startswith(b"%PDF-"):
        attachment.status = "invalid"
        return
    if not scan_pdf(data, settings.clamav_host, settings.clamav_port):
        attachment.status = "blocked"
        return

    try:
        result = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("pdf_text.py"))],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10, check=True,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        attachment.status = "unreadable"
        return
    attachment.status = "ready"
    attachment.content = data
    if looks_like_cv(attachment.filename, message.subject, result.stdout.decode("utf-8")):
        attachment.candidate_status = "suggested"


def process_pending_pdfs(session_factory, gmail: GmailAdapter, settings: Settings, publish) -> None:
    """Scan a few pending PDFs per poll. Failed scans stay unavailable and can be retried."""
    with session_factory() as db:
        ids = db.scalars(
            select(Attachment.id).join(Message).where(Attachment.status == "pending")
            .order_by(Message.received_at, Attachment.id).limit(5)
        ).all()
        for attachment_id in ids:
            attachment = db.get(Attachment, attachment_id, with_for_update={"skip_locked": True})
            if attachment is None or attachment.status != "pending":
                continue
            message = db.get(Message, attachment.message_id)
            try:
                process_pdf(attachment, message, gmail, settings)
            except HttpError as exc:
                if exc.resp.status not in (404, 410):
                    log.warning("Google could not supply a pending PDF (status %s)", exc.resp.status)
                    return
                attachment.status = "unavailable"
            except OSError as exc:
                log.warning("PDF processing unavailable (%s)", type(exc).__name__)
                return
            db.commit()
            publish("attachment.updated", {"messageId": attachment.message_id})
