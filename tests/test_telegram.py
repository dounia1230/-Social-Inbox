"""Telegram adapter + poller with a fake Bot API (no network)."""

import httpx
from channel.adapters import TelegramAdapter
from channel.models import SCHEMA, Base, Cursor, Message
from channel.poller import poll_once
from common.db import create_db_engine, init_db, make_session_factory
from sqlalchemy import func, select

UPDATES = {
    "ok": True,
    "result": [
        {
            "update_id": 100,
            "message": {
                "message_id": 7,
                "date": 1797450000,
                "chat": {"id": 555},
                "from": {"first_name": "Sara", "last_name": "Benali", "username": "sara"},
                "text": "Ma commande #4821 est arrivée endommagée",
            },
        },
        {
            "update_id": 101,
            "message": {
                "message_id": 8,
                "date": 1797450001,
                "chat": {"id": 555},
                "from": {"first_name": "Sara"},
                "sticker": {},
            },
        },  # no text: ignored
    ],
}


def fake_bot(sent: list) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/getUpdates"):
            offset = request.url.params.get("offset")
            return httpx.Response(200, json={"ok": True, "result": []} if offset == "102" else UPDATES)
        sent.append(request.content)
        return httpx.Response(200, json={"ok": True})

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_poller_stores_each_update_once_and_moves_the_offset():
    engine = create_db_engine("sqlite://", SCHEMA)
    init_db(engine, Base.metadata, SCHEMA)
    sessions = make_session_factory(engine)
    sent, dispatched, events = [], [], []
    adapters = {"telegram": TelegramAdapter("TOKEN", http=fake_bot(sent))}

    assert poll_once(sessions, adapters, dispatched.append, lambda e, d: events.append(e)) == 1
    assert poll_once(sessions, adapters, dispatched.append, lambda e, d: events.append(e)) == 0  # offset moved
    with sessions() as db:
        msg = db.scalar(select(Message))
        assert db.scalar(select(func.count()).select_from(Message)) == 1
        assert (msg.contact_name, msg.handle, msg.conversation_id) == ("Sara Benali", "@sara", "tg:555")
        assert db.get(Cursor, "telegram").value == "102"
    assert dispatched == [msg.id] and events == ["message.new"]

    adapters["telegram"].send(msg.raw, "Bonjour Sara")
    assert b'"chat_id":555' in sent[0].replace(b" ", b"")
