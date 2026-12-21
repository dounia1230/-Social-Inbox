"""Real-time events for the frontend (Contrat d'API, section 05).

Services publish small JSON events on a Redis pub/sub channel; the api-gateway
subscribes and forwards them to browsers as Server-Sent Events on GET /events.
"""

import json
import logging

EVENTS_CHANNEL = "social-inbox:events"
log = logging.getLogger(__name__)


def make_redis_publisher(redis_url: str):
    """Return publish(event, data). Never raises: a lost toast must not lose a message."""
    import redis

    client = redis.Redis.from_url(redis_url)

    def publish(event: str, data: dict) -> None:
        try:
            client.publish(EVENTS_CHANNEL, json.dumps({"event": event, "data": data}))
        except Exception as exc:  # Redis down: the frontend falls back to polling
            log.warning("could not publish %s: %s", event, exc)

    return publish


class ListPublisher:
    """Test double: keeps published events in memory."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def __call__(self, event: str, data: dict) -> None:
        self.events.append((event, data))
