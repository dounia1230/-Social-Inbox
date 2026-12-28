# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["feast==0.56.0", "pandas>=2.2,<3"]
# ///

"""Publish numeric features from the versioned demo dataset and verify both Feast stores."""

import json
import sys
from datetime import timedelta
from pathlib import Path

import pandas as pd
from feast import FeatureStore
from features import NAMES, SOURCE_PATH, message, message_features

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from monitoring.drift import features  # noqa: E402


def main() -> None:
    dataset = pd.read_csv(ROOT / "data" / "messages.csv", dtype=str)
    rows = features(dataset)[NAMES].astype("int64")
    rows["message_id"] = dataset["message_id"]
    rows["event_timestamp"] = pd.to_datetime(dataset["date"], format="ISO8601", utc=True)
    SOURCE_PATH.parent.mkdir(exist_ok=True)
    rows.to_parquet(SOURCE_PATH, index=False)

    store = FeatureStore(repo_path=str(SOURCE_PATH.parent.parent))
    store.apply([message, message_features])
    references = [f"{message_features.name}:{name}" for name in NAMES]
    sample = rows.head(1)
    entity = sample[["message_id", "event_timestamp"]]
    historical = store.get_historical_features(entity_df=entity, features=references).to_df().iloc[0]
    start = rows["event_timestamp"].min().to_pydatetime()
    end = rows["event_timestamp"].max().to_pydatetime() + timedelta(seconds=1)
    store.materialize(start, end)
    online = store.get_online_features(features=references, entity_rows=entity[["message_id"]].to_dict("records"))
    values = {name: online.to_dict()[name][0] for name in NAMES}
    expected = {name: int(sample[name].iloc[0]) for name in NAMES}
    if values != expected or {name: int(historical[name]) for name in NAMES} != expected:
        raise RuntimeError("Feast retrieval does not match the prepared features")
    print(json.dumps({"rows_materialized": len(rows), "message_id": entity["message_id"].iloc[0], "features": values}))


if __name__ == "__main__":
    main()
