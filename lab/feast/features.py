from datetime import timedelta
from pathlib import Path

from feast import Entity, FeatureView, Field, FileSource
from feast.types import Int64
from feast.value_type import ValueType

NAMES = ["text_length", "word_count", "has_amount", "has_link"]
SOURCE_PATH = Path(__file__).resolve().parent / "data" / "message_features.parquet"

message = Entity(name="message", join_keys=["message_id"], value_type=ValueType.STRING)
message_features = FeatureView(
    name="message_features",
    entities=[message],
    ttl=timedelta(0),
    schema=[Field(name=name, dtype=Int64) for name in NAMES],
    source=FileSource(path=str(SOURCE_PATH), timestamp_field="event_timestamp"),
    online=True,
)
