import json

import pytest

from scripts.ml.evaluate_classifier import evaluate_jsonl
from scripts.ml.export_onnx import export_onnx


def test_evaluate_jsonl_reports_accuracy_and_invalid_rows(tmp_path) -> None:
    dataset = tmp_path / "eval.jsonl"
    dataset.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "text": "Срочно верните деньги, поддержка не отвечает",
                        "label": "priority_support",
                    }
                ),
                json.dumps({"text": "Hello", "label": "normal_queue"}),
                json.dumps({"broken": True}),
            ]
        )
    )

    report = evaluate_jsonl(dataset, model_code="text_mood", mode="standard")

    assert report["total"] == 2
    assert report["correct"] == 2
    assert report["accuracy"] == 1.0
    assert report["invalid_rows"] == 1


def test_export_onnx_reports_missing_optional_dependency(tmp_path) -> None:
    with pytest.raises(RuntimeError, match="optimum"):
        export_onnx("local-model", tmp_path / "onnx")
