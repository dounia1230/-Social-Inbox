from types import SimpleNamespace
from unittest.mock import Mock

import joblib
import pytest

from ml import promote
from monitoring.drift import evaluated_labels


def test_quality_scores_only_labelled_fields_against_original_prediction():
    rows = [
        {
            "model_version": "v3",
            "prediction_source": "model",
            "predicted_importance": "high",
            "predicted_category": "question",
            "corrections": {"importance": "critical"},
        },
        {
            "model_version": "v3",
            "prediction_source": "model",
            "predicted_importance": "critical",
            "predicted_category": "question",
            "corrections": {},
        },
        {
            "model_version": "v3",
            "prediction_source": "workflow",
            "predicted_importance": "critical",
            "corrections": {"importance": "critical"},
        },
    ]
    report = evaluated_labels(rows)
    assert report["critical_recall"] == 0
    assert [(score["field"], score["labelled_rows"], score["critical_recall"]) for score in report["scores"]] == [
        ("importance", 1, 0),
        ("importance", 1, 1),
    ]


@pytest.mark.parametrize("tags", [{"previous_champion": "1"}, {"promoted_at": "2026-03-01"}])
def test_rollback_skips_unpromoted_registry_versions(tmp_path, monkeypatch, tags):
    client = Mock()
    client.get_model_version_by_alias.return_value = SimpleNamespace(version=3, tags=tags)
    client.search_model_versions.return_value = [
        SimpleNamespace(version=1, tags={"promoted_at": "2026-01-01"}),
        SimpleNamespace(version=2, tags={}),
    ]
    monkeypatch.setattr(promote.mlflow.sklearn, "load_model", lambda uri: uri)
    out = tmp_path / "bundle.joblib"

    promote.rollback(client, out)

    assert [call.args[2] for call in client.set_registered_model_alias.call_args_list] == ["1", "1", "1"]
    assert joblib.load(out)["versions"] == {key: 1 for key in promote.NAMES}


def test_rollback_checks_artifacts_before_moving_aliases(tmp_path, monkeypatch):
    client = Mock()
    client.get_model_version_by_alias.return_value = SimpleNamespace(version=3, tags={"previous_champion": "1"})
    monkeypatch.setattr(promote.mlflow.sklearn, "load_model", Mock(side_effect=RuntimeError("missing artifact")))

    with pytest.raises(RuntimeError, match="missing artifact"):
        promote.rollback(client, tmp_path / "bundle.joblib")

    client.set_registered_model_alias.assert_not_called()
