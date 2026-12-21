"""Data contract, split and promotion rules of the ML pipeline."""

import pandas as pd
import pandera.errors
import pytest

from ml.data import generate
from ml.evaluate import THRESHOLDS, check, spam_metrics
from ml.prepare import split
from ml.schema import schema


@pytest.fixture(scope="module")
def df():
    return generate(600, seed=1)


def test_generated_data_respects_the_contract(df):
    schema.validate(df.astype(str))


def test_contract_rejects_bad_rows(df):
    bad = df.astype(str).copy()
    bad.loc[0, "importance"] = "urgent"  # unknown label
    bad.loc[1, "text"] = "   "  # empty text
    with pytest.raises(pandera.errors.SchemaErrors) as err:
        schema.validate(bad, lazy=True)
    assert len(err.value.failure_cases) >= 2


def test_contract_rejects_duplicate_ids(df):
    bad = df.astype(str).copy()
    bad.loc[1, "message_id"] = bad.loc[0, "message_id"]
    with pytest.raises(pandera.errors.SchemaErrors):
        schema.validate(bad, lazy=True)


def test_split_keeps_conversations_together_and_test_is_most_recent(df):
    parts = split(df.astype(str))
    convs = [set(p["conversation_id"]) for p in parts.values()]
    assert not (convs[0] & convs[1]) and not (convs[0] & convs[2]) and not (convs[1] & convs[2])
    first_date = lambda p: p.groupby("conversation_id")["date"].min()  # noqa: E731
    assert first_date(parts["train"]).max() <= first_date(parts["test"]).min()
    assert set(parts["train"]["importance"]) <= {"low", "medium", "high", "critical"}


def test_spam_metrics_and_thresholds():
    y = pd.Series(["ham", "ham", "spam", "phishing"])
    m = spam_metrics(y, ["ham", "spam", "spam", "phishing"])
    assert m == {"spam_false_positive_rate": 0.5, "phishing_recall": 1.0}
    assert not check(m["spam_false_positive_rate"], THRESHOLDS["spam_false_positive_rate"])
    assert check(0.99, THRESHOLDS["high_critical_recall"])
    assert not check(0.84, THRESHOLDS["category_macro_f1"])
