"""The whole backend in one process, for integration tests.

Every service runs its real FastAPI app on its own in-memory SQLite database;
they talk through TestClient instead of the network. The channels are fake
(nothing leaves the machine) and Ollama is "down", so drafts use the template
fallback: the tests are fast and need no external account.
"""

from contextlib import ExitStack

import httpx
from channel.adapters import FakeAdapter
from channel.main import create_app as channel_app
from common.config import Settings
from common.events import ListPublisher
from dashboard.main import create_app as dashboard_app
from drafts.main import Ollama
from drafts.main import create_app as draft_app
from fastapi.testclient import TestClient
from gateway.main import create_app as gateway_app
from inference.main import create_app as ml_app
from workflow.clients import ServiceClients
from workflow.main import create_app as workflow_app
from workflow.pipeline import process_message

INTERNAL = {"X-Internal-Key": "test-internal"}
ML_KEY = {"X-API-Key": "test-ml"}


def settings() -> Settings:
    return Settings(
        database_url="sqlite://",
        jwt_secret="test-secret-with-at-least-32-bytes!!",
        internal_api_key="test-internal",
        ml_api_key="test-ml",
        model_bundle_path="backend/services/ml-inference-service/models/bundle.joblib",
        kb_dir="backend/services/draft-service/kb",
        seed_admin_email="admin@test.ma",
        seed_admin_password="admin-pass",
        seed_agent_email="agent@test.ma",
        seed_agent_password="agent-pass",
        fake_channel_enabled=True,
    )


class Stack:
    def __init__(self) -> None:
        s = settings()
        self.exit = ExitStack()
        self.events = ListPublisher()
        self.dispatched: list[str] = []
        self.telegram, self.email = FakeAdapter("telegram"), FakeAdapter("email")

        def start(app, headers=None):
            client = TestClient(app, headers=headers or {}, raise_server_exceptions=False)
            return self.exit.enter_context(client)

        ollama_down = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)), base_url="http://x")
        self.ml = start(ml_app(s), ML_KEY)
        self.draft = start(draft_app(s, ollama=Ollama(s, http=ollama_down)), INTERNAL)
        self.channel_app = channel_app(
            s,
            adapters={"telegram": self.telegram, "email": self.email},
            dispatch=self.dispatched.append,
            publish=self.events,
        )
        self.channel = start(self.channel_app, INTERNAL)
        self.clients = ServiceClients(channel=self.channel, ml=self.ml, draft=self.draft)
        self.workflow_app = workflow_app(s, clients=self.clients, publish=self.events)
        self.workflow = start(self.workflow_app, INTERNAL)
        self.dashboard = start(dashboard_app(s, workflow=self.workflow), INTERNAL)
        self.gateway = start(
            gateway_app(
                s,
                services={
                    "workflow": self.workflow,
                    "channel": self.channel,
                    "dashboard": self.dashboard,
                    "ml": self.ml,
                },
            )
        )
        self.tokens = {
            "admin": self.login("admin@test.ma", "admin-pass"),
            "agent": self.login("agent@test.ma", "agent-pass"),
        }

    def login(self, email: str, password: str) -> str:
        r = self.gateway.post("/api/v1/auth/login", json={"email": email, "password": password})
        return r.json()["accessToken"]

    def api(self, method: str, path: str, role: str = "agent", **kwargs) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self.tokens[role]}"}
        return self.gateway.request(method, f"/api/v1{path}", headers=headers, **kwargs)

    def receive(
        self,
        text: str,
        channel: str = "telegram",
        name: str = "Sara Benali",
        handle: str = "@sara",
        conversation_id: str | None = None,
    ) -> str:
        """A customer writes: fake channel -> channel-service -> pipeline (run inline here)."""
        body = {"channel": channel, "contactName": name, "handle": handle, "text": text}
        if conversation_id:
            body["conversationId"] = conversation_id
        r = self.api("POST", "/dev/fake-message", role="admin", json=body)
        assert r.status_code == 200, r.text
        message_id = r.json()["id"]
        assert self.dispatched[-1] == message_id  # the Celery task was queued
        with self.workflow_app.state.session_factory() as db:
            process_message(db, self.clients, self.events, message_id)
        return message_id

    def close(self) -> None:
        self.exit.close()
