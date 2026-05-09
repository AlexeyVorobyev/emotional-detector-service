from app.domain.ml.classifier_contracts import ClassificationInput
from app.infrastructure.ml.text_mood.classifier import TextMoodClassifier


def test_text_mood_routes_urgent_refund_to_priority_support() -> None:
    classifier = TextMoodClassifier()

    result = classifier.predict(
        ClassificationInput(
            text="Срочно верните деньги, поддержка не отвечает",
            model_code="text_mood",
            mode="standard",
        )
    )

    assert result.label == "priority_support"
    assert result.recommended_action == "priority_support"
    assert result.risk_level == "high"
    assert result.metadata == {
        "baseline": "rules",
        "mode": "standard",
        "sentiment": "negative",
        "emotion": "frustrated",
        "urgency": "high",
        "toxicity": "none",
        "intent": "refund",
        "priority_score": 85,
        "queue": "priority_support",
        "sla_hint": "urgent",
        "drivers": ["negative_tone", "high_urgency", "refund_intent"],
    }


def test_text_mood_routes_toxic_message_to_moderation() -> None:
    classifier = TextMoodClassifier()

    result = classifier.predict(
        ClassificationInput(
            text="Вы идиоты, ненавижу ваш сервис",
            model_code="text_mood",
            mode="standard",
        )
    )

    assert result.label == "moderation_required"
    assert result.recommended_action == "moderation_required"
    assert result.metadata["toxicity"] == "severe"
    assert result.metadata["queue"] == "moderation"
