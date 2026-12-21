"""HTTP calls from the workflow-service to the other services.

Grouped in one class so the tests can plug the real apps in (TestClient) and
the production code uses plain httpx clients.
"""

import httpx
from common.config import Settings


class ServiceClients:
    def __init__(self, channel: httpx.Client, ml: httpx.Client, draft: httpx.Client):
        self.channel, self.ml, self.draft = channel, ml, draft

    @classmethod
    def from_settings(cls, s: Settings) -> "ServiceClients":
        internal = {"X-Internal-Key": s.internal_api_key}
        return cls(
            channel=httpx.Client(base_url=s.channel_url, headers=internal, timeout=30),
            ml=httpx.Client(base_url=s.ml_url, headers={"X-API-Key": s.ml_api_key}, timeout=10),
            # Generation with a local LLM can take a while on a laptop CPU.
            draft=httpx.Client(base_url=s.draft_url, headers=internal, timeout=120),
        )

    def get_message(self, message_id: str) -> dict:
        r = self.channel.get(f"/internal/messages/{message_id}")
        r.raise_for_status()
        return r.json()

    def predict(self, text: str, channel: str, message_id: str) -> dict:
        r = self.ml.post("/predict", json={"text": text, "channel": channel, "messageId": message_id})
        r.raise_for_status()
        return r.json()

    def generate_draft(
        self, text: str, contact_name: str, category: str, instruction: str = "", risk_level: str = ""
    ) -> dict:
        r = self.draft.post(
            "/internal/generate",
            json={
                "messageText": text,
                "contactName": contact_name,
                "category": category,
                "riskLevel": risk_level,
                "instruction": instruction,
            },
        )
        r.raise_for_status()
        return r.json()

    def send(self, draft_id: str, message_id: str, text: str) -> dict:
        r = self.channel.post("/internal/send", json={"draftId": draft_id, "messageId": message_id, "text": text})
        r.raise_for_status()
        return r.json()
