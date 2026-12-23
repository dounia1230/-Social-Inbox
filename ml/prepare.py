"""Split train / val / test by conversation and by date. DVC stage `prepare`.

Why by conversation: two messages of the same conversation look alike; if one
is in train and the other in test, the test score is too optimistic.
Why by date: in production the model always predicts the future. So the most
recent conversations go to test, the ones before to validation.

French importance labels are mapped to the English values of the API here.

    python -m ml.prepare data/messages.csv data/prepared
"""

import sys
from pathlib import Path

import pandas as pd

IMPORTANCE_FR_TO_API = {"faible": "low", "moyen": "medium", "élevé": "high", "critique": "critical"}
VAL_SHARE, TEST_SHARE = 0.15, 0.15


def split(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    df = df.copy()
    df["importance"] = df["importance"].map(IMPORTANCE_FR_TO_API)
    # Order conversations by their first message date
    first = df.groupby("conversation_id")["date"].min().sort_values()
    convs = list(first.index)
    n = len(convs)
    n_test, n_val = int(n * TEST_SHARE), int(n * VAL_SHARE)
    test_ids = set(convs[n - n_test :])
    val_ids = set(convs[n - n_test - n_val : n - n_test])
    part = df["conversation_id"].map(lambda c: "test" if c in test_ids else "val" if c in val_ids else "train")
    return {name: df[part == name] for name in ["train", "val", "test"]}


def main() -> None:
    src = sys.argv[1] if len(sys.argv) > 1 else "data/messages.csv"
    out = Path(sys.argv[2] if len(sys.argv) > 2 else "data/prepared")
    out.mkdir(parents=True, exist_ok=True)
    parts = split(pd.read_csv(src, dtype=str))
    for name, part in parts.items():
        part.to_csv(out / f"{name}.csv", index=False, lineterminator="\n")
        print(f"{name}: {len(part)} rows")


if __name__ == "__main__":
    main()
