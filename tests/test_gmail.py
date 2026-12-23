"""Gmail connector checks using the real poller and an in-memory mailbox."""

import base64
from email import message_from_bytes
from unittest.mock import Mock

from channel.adapters import FakeAdapter, GmailAdapter
from channel.main import create_app
from channel.models import SCHEMA, Base, Message
from channel.poller import poll_once
from common.config import Settings
from common.db import create_db_engine, init_db, make_session_factory
from fastapi.testclient import TestClient
from sqlalchemy import select


def gmail_adapter(monkeypatch):
    api = Mock()
    monkeypatch.setattr("google.oauth2.credentials.Credentials.from_authorized_user_file", Mock())
    monkeypatch.setattr("googleapiclient.discovery.build", Mock(return_value=api))
    adapter = GmailAdapter("token.json", "in:inbox label:social-inbox-test")
    return adapter, api.users()


def test_gmail_acknowledges_after_storage_and_recovers_a_failed_dispatch(monkeypatch):
    adapter, users = gmail_adapter(monkeypatch)
    mailbox = users.messages()
    mailbox.list.return_value.execute.side_effect = [{"messages": [{"id": "abc"}]}] * 2 + [{}]
    mailbox.get.return_value.execute.return_value = {
        "id": "abc",
        "threadId": "thread-a",
        "internalDate": "1797450000000",
        "payload": {
            "headers": [{"name": "From", "value": "Sara <sara@example.com>"}],
            "mimeType": "text/plain",
            "body": {"data": base64.urlsafe_b64encode(b"Please send me my invoice").decode()},
        },
    }
    users.labels().list.return_value.execute.return_value = {"labels": []}
    users.labels().create.return_value.execute.return_value = {"id": "Label_42"}

    engine = create_db_engine("sqlite://", SCHEMA)
    init_db(engine, Base.metadata, SCHEMA)
    sessions = make_session_factory(engine)
    dispatch = Mock(side_effect=[ConnectionError("Broker unavailable"), None])
    publish = Mock()

    assert poll_once(sessions, {"email": adapter}, dispatch, publish) == 0
    mailbox.modify.assert_not_called()
    publish.assert_not_called()
    with sessions() as db:
        message = db.scalars(select(Message)).one()
        assert message.text == "Please send me my invoice"
        assert message.conversation_id == "gm:thread-a"

    assert poll_once(sessions, {"email": adapter}, dispatch, publish) == 0
    assert poll_once(sessions, {"email": adapter}, dispatch, publish) == 0
    assert [call.args[0] for call in dispatch.call_args_list] == [message.id, message.id]
    publish.assert_called_once()
    mailbox.modify.assert_called_once_with(userId="me", id="abc", body={"addLabelIds": ["Label_42"]})
    assert mailbox.list.call_args.kwargs["q"] == "in:inbox label:social-inbox-test -label:SocialInboxImported"


def test_gmail_replies_in_the_original_thread_and_reports_authorized_account(monkeypatch):
    adapter, users = gmail_adapter(monkeypatch)
    users.getProfile.return_value.execute.return_value = {"emailAddress": "test-inbox@example.com"}
    settings = Settings(database_url="sqlite://", internal_api_key="internal-test-key")
    app = create_app(settings, adapters={"email": adapter})
    adapter.send(
        {"thread_id": "thread-a", "message_id_header": "<original@example.com>", "from": "sara@example.com"},
        "Here is your invoice.",
        "Invoice",
    )
    body = users.messages().send.call_args.kwargs["body"]
    reply = message_from_bytes(base64.urlsafe_b64decode(body["raw"]))
    assert body["threadId"] == "thread-a"
    assert reply["To"] == "sara@example.com"
    assert reply["Subject"] == "Re: Invoice"
    assert reply["In-Reply-To"] == reply["References"] == "<original@example.com>"

    with TestClient(app, headers={"X-Internal-Key": settings.internal_api_key}) as client:
        result = client.post("/internal/channels/ch_email/test").json()
        assert result["ok"] and result["account"] == "test-inbox@example.com"


def test_a_fake_mailbox_is_reported_as_demo_and_fails_the_real_connection_test():
    settings = Settings(database_url="sqlite://", internal_api_key="internal-test-key")
    app = create_app(settings, adapters={"email": FakeAdapter("email")})
    with TestClient(app, headers={"X-Internal-Key": settings.internal_api_key}) as client:
        assert client.get("/internal/channels").json()[0]["status"] == "demo"
        assert not client.post("/internal/channels/ch_email/test").json()["ok"]
