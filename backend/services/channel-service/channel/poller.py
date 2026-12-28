"""Polling loop for Telegram (long polling) and Gmail.

Run in its own container: python -m channel.poller
Polling needs no public URL, which is why it was chosen over webhooks for a
local project (a webhook would need HTTPS exposed on the internet).
"""

import logging
import time

from common.config import Settings, get_settings
from common.db import create_db_engine, init_db, make_session_factory
from common.events import make_redis_publisher

from channel.adapters import GmailAdapter, TelegramAdapter, build_adapters, refresh_gmail_adapter
from channel.attachments import process_pending_pdfs
from channel.ingest import ingest, retry_pending
from channel.main import make_dispatcher
from channel.models import SCHEMA, Base, Cursor

logging.basicConfig(level=logging.INFO, format="%(asctime)s poller %(message)s")
log = logging.getLogger("poller")


def poll_once(session_factory, adapters, dispatch, publish, settings: Settings | None = None) -> int:
    """One round over every real adapter. Returns the number of new messages."""
    created = 0
    with session_factory() as db:
        try:
            retry_pending(db, dispatch, publish)
        except Exception as exc:
            log.warning("could not queue pending messages: %s", type(exc).__name__)
            return 0
    for channel, adapter in adapters.items():
        if not isinstance(adapter, TelegramAdapter | GmailAdapter):
            continue  # fake adapter: nothing to poll
        poll_failed = False
        with session_factory() as db:
            cursor = db.get(Cursor, channel) or Cursor(channel=channel, value="")
            offset = int(cursor.value) if cursor.value else None
            try:
                items, next_offset = adapter.fetch(offset)
                for item in items:
                    _, is_new = ingest(db, item, dispatch, publish)
                    created += is_new
                    if isinstance(adapter, GmailAdapter):
                        adapter.acknowledge(item.external_id)
                if next_offset is not None:
                    cursor.value = str(next_offset)
                    db.add(cursor)
                    db.commit()
            except Exception as exc:
                poll_failed = True
                log.warning("%s poll failed: %s", channel, type(exc).__name__)
        if isinstance(adapter, GmailAdapter):
            process_pending_pdfs(session_factory, adapter, settings or get_settings(), publish)
        if isinstance(adapter, GmailAdapter) and not poll_failed:
            with session_factory() as db:
                try:
                    retry_pending(db, dispatch, publish)
                except Exception as exc:
                    log.warning("could not queue scanned messages: %s", type(exc).__name__)
    return created


def main() -> None:
    settings = get_settings()
    engine = create_db_engine(settings.database_url, SCHEMA)
    init_db(engine, Base.metadata, SCHEMA)
    session_factory = make_session_factory(engine)
    adapters = build_adapters(settings)
    dispatch = make_dispatcher(settings)
    publish = make_redis_publisher(settings.redis_url)
    real = [c for c, a in adapters.items() if isinstance(a, TelegramAdapter | GmailAdapter)]
    log.info("polling channels: %s", real or "none (demo mode, use the fake channel)")
    while True:
        refresh_gmail_adapter(adapters, settings)
        n = poll_once(session_factory, adapters, dispatch, publish, settings)
        if n:
            log.info("%d new message(s)", n)
        # Telegram long polling already waits up to 25 s; Gmail needs a pause.
        time.sleep(settings.poll_interval_seconds if isinstance(adapters.get("email"), GmailAdapter) else 1)


if __name__ == "__main__":
    main()
