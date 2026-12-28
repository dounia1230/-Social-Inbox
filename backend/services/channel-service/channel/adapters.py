"""One adapter per channel: fetch new messages, send a reply.

Each adapter returns `Incoming` objects; ingest.py stores them. Adding a channel
(WhatsApp later) = writing one more adapter, nothing else changes.
"""

import base64
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.mime.text import MIMEText
from email.utils import parseaddr
from pathlib import Path

import httpx
from common.config import Settings


@dataclass(frozen=True)
class IncomingPDF:
    part_id: str
    provider_id: str | None
    filename: str
    size: int


@dataclass
class Incoming:
    channel: str
    external_id: str
    conversation_id: str
    contact_name: str
    handle: str
    text: str
    subject: str = ""
    received_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    raw: dict = field(default_factory=dict)
    attachments: list[IncomingPDF] = field(default_factory=list)


class SendError(Exception):
    pass


# --------------------------------------------------------------------------- Telegram
class TelegramAdapter:
    """Telegram Bot API with long polling (getUpdates), no public URL needed."""

    channel = "telegram"

    def __init__(self, token: str, http: httpx.Client | None = None):
        self.base = f"https://api.telegram.org/bot{token}"
        self.http = http or httpx.Client(timeout=40)

    def fetch(self, offset: int | None) -> tuple[list[Incoming], int | None]:
        """Return new messages and the next offset (last update_id + 1)."""
        params = {"timeout": 25, "allowed_updates": '["message"]'}
        if offset is not None:
            params["offset"] = offset
        r = self.http.get(f"{self.base}/getUpdates", params=params)
        r.raise_for_status()
        items, next_offset = [], offset
        for update in r.json().get("result", []):
            next_offset = update["update_id"] + 1
            msg = update.get("message") or {}
            text = msg.get("text") or msg.get("caption")
            if not text:  # stickers, photos without caption... ignored for now
                continue
            sender = msg.get("from", {})
            name = " ".join(filter(None, [sender.get("first_name"), sender.get("last_name")]))
            items.append(
                Incoming(
                    channel=self.channel,
                    external_id=str(update["update_id"]),
                    conversation_id=f"tg:{msg['chat']['id']}",
                    contact_name=name or sender.get("username", "Telegram"),
                    handle=f"@{sender['username']}" if sender.get("username") else "",
                    text=text,
                    received_at=datetime.fromtimestamp(msg.get("date", time.time()), UTC),
                    raw={"chat_id": msg["chat"]["id"], "message_id": msg.get("message_id")},
                )
            )
        return items, next_offset

    def send(self, raw: dict, text: str, subject: str = "") -> None:
        r = self.http.post(
            f"{self.base}/sendMessage",
            json={"chat_id": raw["chat_id"], "text": text, "reply_to_message_id": raw.get("message_id")},
        )
        if r.status_code != 200 or not r.json().get("ok"):
            raise SendError(f"telegram: {r.text[:200]}")

    def test(self) -> None:
        self.http.get(f"{self.base}/getMe").raise_for_status()


# --------------------------------------------------------------------------- Gmail
class GmailAdapter:
    """Gmail API polling for the locally authorized mailbox."""

    channel = "email"
    import_label = "SocialInboxImported"

    def __init__(self, token_path: str, query: str = "in:inbox is:unread"):
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        creds = Credentials.from_authorized_user_file(token_path)
        self.api = build("gmail", "v1", credentials=creds, cache_discovery=False)
        self.query = query
        self.import_label_id: str | None = None
        self.account = creds.account if isinstance(creds.account, str) else ""
        self.token_version: tuple[Path, int, int] | None = None

    def fetch(self, _cursor=None) -> tuple[list[Incoming], None]:
        query = f"{self.query} -label:{self.import_label}".strip()
        res = self.api.users().messages().list(userId="me", q=query, maxResults=20)
        items = []
        for ref in res.execute().get("messages", []):
            full = self.api.users().messages().get(userId="me", id=ref["id"], format="full").execute()
            payload = full["payload"]
            headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
            name, address = parseaddr(headers.get("from", ""))
            items.append(
                Incoming(
                    channel=self.channel,
                    external_id=full["id"],
                    conversation_id=f"gm:{full['threadId']}",
                    contact_name=name or address,
                    handle=address,
                    subject=headers.get("subject", ""),
                    text=_gmail_body(payload) or full.get("snippet", ""),
                    received_at=datetime.fromtimestamp(int(full["internalDate"]) / 1000, UTC),
                    raw={
                        "thread_id": full["threadId"],
                        "message_id_header": headers.get("message-id", ""),
                        "from": address,
                    },
                    attachments=[
                        IncomingPDF(part_id, part["body"].get("attachmentId"), _pdf_name(part), part["body"]["size"])
                        for part_id, part in _gmail_pdf_parts(payload)
                    ],
                )
            )
        return items, None

    def fetch_pdf(self, message_id: str, part_id: str, provider_id: str | None, size_limit: int) -> bytes:
        messages = self.api.users().messages()
        if provider_id:
            body = messages.attachments().get(userId="me", messageId=message_id, id=provider_id).execute()
        else:
            payload = messages.get(userId="me", id=message_id, format="full").execute()["payload"]
            body = next((part["body"] for key, part in _gmail_pdf_parts(payload) if key == part_id), {})
        encoded = body.get("data", "")
        if len(encoded) > ((size_limit + 2) // 3) * 4:
            raise ValueError("PDF too large")
        return base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)

    def acknowledge(self, message_id: str) -> None:
        """Exclude a queued message from the next poll without changing its read status."""
        if self.import_label_id is None:
            labels = self.api.users().labels()
            existing = next(
                (label for label in labels.list(userId="me").execute().get("labels", [])
                 if label["name"] == self.import_label),
                None,
            )
            if existing is None:
                existing = labels.create(userId="me", body={"name": self.import_label}).execute()
            self.import_label_id = existing["id"]
        try:
            self.api.users().messages().modify(
                userId="me", id=message_id, body={"addLabelIds": [self.import_label_id]}
            ).execute()
        except Exception:
            self.import_label_id = None  # the label may have been removed in Gmail
            raise

    def send(self, raw: dict, text: str, subject: str = "") -> None:
        mime = MIMEText(text, "plain", "utf-8")
        mime["To"] = raw["from"]
        mime["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
        if raw.get("message_id_header"):  # keeps the reply in the same Gmail thread
            mime["In-Reply-To"] = raw["message_id_header"]
            mime["References"] = raw["message_id_header"]
        body = {
            "raw": base64.urlsafe_b64encode(mime.as_bytes()).decode(),
            "threadId": raw["thread_id"],
        }
        self.api.users().messages().send(userId="me", body=body).execute()

    def test(self) -> str:
        return self.api.users().getProfile(userId="me").execute()["emailAddress"]


def _gmail_body(payload: dict) -> str:
    """First text/plain part of a Gmail message."""
    if payload.get("mimeType") == "text/plain" and payload.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", "replace")
    for part in payload.get("parts", []) or []:
        text = _gmail_body(part)
        if text:
            return text
    return ""


def _gmail_pdf_parts(payload: dict, path: str = "") -> Iterator[tuple[str, dict]]:
    filename = payload.get("filename", "")
    if payload.get("body", {}).get("size", 0) and (
        payload.get("mimeType") == "application/pdf" or filename.lower().endswith(".pdf")
    ):
        yield payload.get("partId", path), payload
    for index, part in enumerate(payload.get("parts", [])):
        yield from _gmail_pdf_parts(part, f"{path}.{index}")


def _pdf_name(part: dict) -> str:
    name = part.get("filename", "").replace("\\", "/").rsplit("/", 1)[-1]
    return "".join(c for c in name if c.isprintable())[:255] or "document.pdf"


# --------------------------------------------------------------------------- Fake
class FakeAdapter:
    """Fake channel for tests and demos: 'sending' just records the reply."""

    def __init__(self, channel: str = "telegram"):
        self.channel = channel
        self.sent: list[dict] = []

    def send(self, raw: dict, text: str, subject: str = "") -> None:
        self.sent.append({"raw": raw, "text": text})

    def test(self) -> None:
        return None


def build_adapters(settings: Settings) -> dict[str, object]:
    """Real adapters when configured; otherwise the fake one (demo mode)."""
    adapters: dict[str, object] = {}
    if settings.telegram_bot_token:
        adapters["telegram"] = TelegramAdapter(settings.telegram_bot_token)
    refresh_gmail_adapter(adapters, settings)
    if settings.fake_channel_enabled:
        adapters.setdefault("telegram", FakeAdapter("telegram"))
    return adapters


def gmail_token_file(settings: Settings) -> Path:
    managed = Path(settings.gmail_managed_token_path)
    return managed if managed.is_file() else Path(settings.gmail_token_path)


def refresh_gmail_adapter(adapters: dict[str, object], settings: Settings) -> None:
    """Pick up a new OAuth token in the API and poller without a restart."""
    existing = adapters.get("email")
    path = gmail_token_file(settings)
    if path.is_file():
        try:
            stat = path.stat()
            version = (path, stat.st_mtime_ns, stat.st_ino)
            if isinstance(existing, GmailAdapter) and existing.token_version == version:
                return
            adapter = GmailAdapter(str(path), settings.gmail_query)
            adapter.token_version = version
            adapters["email"] = adapter
            return
        except (OSError, ValueError):
            pass  # bad/missing token: show the channel as disconnected or demo
    if settings.fake_channel_enabled:
        if not isinstance(existing, FakeAdapter):
            adapters["email"] = FakeAdapter("email")
    else:
        adapters.pop("email", None)
