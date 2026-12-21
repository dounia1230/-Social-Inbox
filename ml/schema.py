"""Data contract of data/messages.csv (Pandera). DVC stage `validate`.

If a row breaks the contract (unknown label, empty text, duplicate id...),
the pipeline stops here: no model is trained on bad data.

    python -m ml.schema data/messages.csv
"""

import sys

import pandas as pd
import pandera.pandas as pa

schema = pa.DataFrameSchema(
    {
        "message_id": pa.Column(str, unique=True),
        "conversation_id": pa.Column(str),
        "date": pa.Column(str, pa.Check.str_matches(r"^\d{4}-\d{2}-\d{2}")),
        "channel": pa.Column(str, pa.Check.isin(["email", "telegram", "whatsapp", "instagram", "linkedin"])),
        "text": pa.Column(str, pa.Check(lambda s: s.str.strip().str.len() > 0, error="empty text")),
        "spam_label": pa.Column(str, pa.Check.isin(["ham", "spam", "phishing"])),
        "importance": pa.Column(str, pa.Check.isin(["faible", "moyen", "élevé", "critique"])),
        "category": pa.Column(
            str, pa.Check.isin(["support", "commande", "facture", "reclamation", "vente", "question"])
        ),
    },
    strict=True,  # no unexpected column
    coerce=True,
)


def validate(path: str) -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str)
    return schema.validate(df, lazy=True)  # lazy: report every error at once


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "data/messages.csv"
    df = validate(path)
    print(f"OK: {len(df)} rows respect the contract")
