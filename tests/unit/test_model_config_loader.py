from pathlib import Path

import pytest

from app.infrastructure.ml.config_loader import ModelConfigError, load_model_definitions


def test_load_model_definitions_from_yaml(tmp_path: Path) -> None:
    config = tmp_path / "models.yml"
    config.write_text(
        """
models:
  text_mood:
    product_name: TextMood Analytics
    model_class: app.infrastructure.ml.text_mood.classifier.TextMoodClassifier
    version: 0.2.0
    task_type: customer_message_mood_routing
    modes:
      standard:
        cost: 5
    labels: [normal_queue, review, priority_support, moderation_required]
"""
    )

    definitions = load_model_definitions(config)

    assert definitions[0].model_code == "text_mood"
    assert definitions[0].pricing == {"standard": 5}


def test_load_model_definitions_rejects_non_positive_cost(tmp_path: Path) -> None:
    config = tmp_path / "models.yml"
    config.write_text(
        """
models:
  broken:
    product_name: Broken
    model_class: app.infrastructure.ml.text_mood.classifier.TextMoodClassifier
    version: 0.1.0
    task_type: customer_message_mood_routing
    modes:
      standard:
        cost: 0
    labels: [normal_queue]
"""
    )

    with pytest.raises(ModelConfigError, match="positive cost"):
        load_model_definitions(config)
