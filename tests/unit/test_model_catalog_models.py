from app.infrastructure.db.models import MLModelModel, ModelPricingModel


def test_ml_model_defaults() -> None:
    model = MLModelModel(
        model_code="text_mood",
        product_name="TextMood Analytics",
        model_name="TextMoodClassifier",
        model_version="0.1.0",
        task_type="customer_message_mood_routing",
        labels=["normal_queue", "priority_support"],
    )

    assert model.is_active is True
    assert model.created_at is not None


def test_model_pricing_defaults() -> None:
    pricing = ModelPricingModel(
        model_code="text_mood",
        mode="standard",
        cost=7,
    )

    assert pricing.is_active is True
    assert pricing.created_at is not None
