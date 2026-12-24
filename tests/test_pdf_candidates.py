"""Gmail PDF intake, scanner failure recovery and candidate review."""

import base64
from io import BytesIO
from unittest.mock import Mock

from channel.models import Attachment
from channel.poller import poll_once
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sqlalchemy import select
from workflow.pipeline import process_message

from tests.stack import Stack
from tests.test_gmail import gmail_adapter


def pdf_bytes(lines: list[str]) -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=600, height=800)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
    })
    stream = DecodedStreamObject()
    stream.set_data(("BT /F1 14 Tf 40 740 Td " + " ".join(f"({line}) Tj 0 -24 Td" for line in lines) + " ET").encode())
    page[NameObject("/Contents")] = stream
    result = BytesIO()
    writer.write(result)
    return result.getvalue()


def test_cv_and_invoice_are_scanned_and_only_the_cv_is_suggested(monkeypatch):
    files = {
        "cv-part": pdf_bytes(["Curriculum vitae", "Experience", "Education", "Skills"]),
        "invoice-part": pdf_bytes(["Invoice", "Total: 290 MAD"]),
        "blocked-part": pdf_bytes(["Scanner test sample"]),
    }
    gmail, users = gmail_adapter(monkeypatch)
    messages = users.messages()
    messages.list.return_value.execute.side_effect = [{"messages": [{"id": "cv"}, {"id": "invoice"}]}, {}]
    users.labels().list.return_value.execute.return_value = {"labels": [{"id": "label", "name": gmail.import_label}]}

    def get_message(*, id, **_kwargs):
        attachments = ["cv-part"] if id == "cv" else ["invoice-part", "blocked-part"]
        messages.get.return_value.execute.return_value = {
            "id": id,
            "threadId": f"thread-{id}",
            "internalDate": "1797450000000",
            "payload": {
                "headers": [
                    {"name": "From", "value": "Example Sender <sender@example.com>"},
                    {"name": "Subject", "value": "Candidature" if id == "cv" else "Facture"},
                ],
                "parts": [{
                    "partId": "0", "mimeType": "text/plain",
                    "body": {"data": base64.urlsafe_b64encode(b"Bonjour, voici le document demande. Merci.").decode()},
                }, {
                    "partId": "1", "mimeType": "multipart/mixed",
                    "parts": [
                        {
                            "partId": str(index),
                            "mimeType": "application/pdf",
                            "filename": f"{provider_id}.pdf",
                            "body": {"attachmentId": provider_id, "size": len(files[provider_id])},
                        }
                        for index, provider_id in enumerate(attachments, start=2)
                    ],
                }],
            },
        }
        return messages.get.return_value

    messages.get.side_effect = get_message
    messages.attachments().get.side_effect = lambda *, id, **_: _response(
        {"data": base64.urlsafe_b64encode(files[id]).decode()}
    )

    def scanner_offline(*_args):
        raise ConnectionError("scanner unavailable")

    monkeypatch.setattr("channel.attachments.scan_pdf", scanner_offline)
    stack = Stack()
    try:
        sessions = stack.channel_app.state.session_factory
        assert poll_once(sessions, {"email": gmail}, stack.dispatched.append, stack.events) == 2
        with sessions() as db:
            assert set(db.scalars(select(Attachment.status))) == {"pending"}

        monkeypatch.setattr("channel.attachments.scan_pdf", lambda data, *_: data != files["blocked-part"])
        assert poll_once(sessions, {"email": gmail}, stack.dispatched.append, stack.events) == 0
        assert len(stack.dispatched) == 2
        for mid in stack.dispatched:
            with stack.workflow_app.state.session_factory() as db:
                process_message(db, stack.clients, stack.events, mid)

        cv_id, invoice_id = stack.dispatched
        cv = stack.api("GET", f"/messages/{cv_id}", role="admin").json()["attachments"][0]
        invoice = stack.api("GET", f"/messages/{invoice_id}", role="admin").json()["attachments"]
        statuses = {file["filename"]: file["status"] for file in invoice}
        assert statuses == {"blocked-part.pdf": "blocked", "invoice-part.pdf": "ready"}
        assert cv["candidateStatus"] == "suggested"
        fetched = stack.api("GET", "/messages", role="admin").json()["items"]
        assert {row["id"]: row["attachmentsCount"] for row in fetched} == {cv_id: 1, invoice_id: 2}

        candidates = stack.api("GET", "/candidates", role="admin").json()
        assert [(c["id"], c["messageId"]) for c in candidates] == [(cv["id"], cv_id)]
        assert stack.api("GET", "/candidates").status_code == 403
        assert stack.api("GET", f"/messages/{cv_id}").json()["attachments"] == []
        download_path = f"/attachments/{cv['id']}/download"
        assert stack.api("GET", download_path).status_code == 403
        download = stack.api("GET", download_path, role="admin")
        assert download.content == files["cv-part"]
        assert download.headers["content-disposition"].startswith("attachment;")
        blocked = next(file for file in invoice if file["status"] == "blocked")
        assert stack.api("GET", f"/attachments/{blocked['id']}/download", role="admin").status_code == 404

        reviewed = stack.api("PUT", f"/attachments/{cv['id']}/candidate", role="admin", json={"status": "confirmed"})
        assert reviewed.json()["candidateStatus"] == "confirmed"
        ordinary = next(file for file in invoice if file["status"] == "ready")
        manual = stack.api(
            "PUT", f"/attachments/{ordinary['id']}/candidate", role="admin", json={"status": "confirmed"}
        )
        assert manual.json()["candidateStatus"] == "confirmed"
    finally:
        stack.close()


def _response(payload):
    return Mock(execute=Mock(return_value=payload))
