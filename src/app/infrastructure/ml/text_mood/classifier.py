from app.domain.ml.classifier_contracts import (
    BaseClassifier,
    ClassificationInput,
    ClassificationOutput,
)
from app.infrastructure.ml.common.preprocessing import normalize_text

ACTION_BY_LABEL = {
    "normal_queue": "normal_queue",
    "review": "review",
    "priority_support": "priority_support",
    "moderation_required": "moderation_required",
}

RISK_BY_LABEL = {
    "normal_queue": "low",
    "review": "medium",
    "priority_support": "high",
    "moderation_required": "high",
}

URGENT_MARKERS = ("срочно", "urgent", "asap", "немедленно")
REFUND_MARKERS = ("верните деньги", "refund", "возврат")
CANCELLATION_MARKERS = ("отмена", "cancel", "расторг")
TOXIC_MARKERS = ("идиот", "stupid", "hate", "тупой", "ненавижу")
ANGRY_MARKERS = ("ужас", "angry", "злюсь")
NEGATIVE_MARKERS = ("плохо", "bad", "terrible", "не доволен", "не отвечает")
POSITIVE_MARKERS = ("спасибо", "great", "excellent", "отлично")


class TextMoodClassifier(BaseClassifier):
    model_code = "text_mood"
    product_name = "TextMood Analytics"
    model_name = "Rule-Based Text Mood Router"
    model_version = "0.2.0"
    task_type = "customer_message_mood_routing"
    supported_modes = ["basic", "standard"]
    labels = ["normal_queue", "review", "priority_support", "moderation_required"]

    def predict(self, input_data: ClassificationInput) -> ClassificationOutput:
        normalized = normalize_text(input_data.text)
        drivers: list[str] = []
        priority_score = 30

        has_urgency = self._contains_any(normalized, URGENT_MARKERS)
        has_refund = self._contains_any(normalized, REFUND_MARKERS)
        has_cancellation = self._contains_any(normalized, CANCELLATION_MARKERS)
        has_toxicity = self._contains_any(normalized, TOXIC_MARKERS)
        has_anger = self._contains_any(normalized, ANGRY_MARKERS) or (
            "ненавижу" in normalized and not has_toxicity
        )
        has_negative = self._contains_any(normalized, NEGATIVE_MARKERS) or has_refund
        has_positive = self._contains_any(normalized, POSITIVE_MARKERS)

        sentiment = "neutral"
        emotion = "calm"
        urgency = "low"
        toxicity = "none"
        intent = "other"

        if has_negative and has_positive:
            sentiment = "mixed"
            drivers.append("mixed_sentiment")
            priority_score += 10
        elif has_negative:
            sentiment = "negative"
            drivers.append("negative_tone")
            priority_score += 15
        elif has_positive:
            sentiment = "positive"
            drivers.append("positive_tone")

        if has_urgency:
            urgency = "high"
            drivers.append("high_urgency")
            priority_score += 25

        if has_refund:
            intent = "refund"
            drivers.append("refund_intent")
            priority_score += 15
        elif has_cancellation:
            intent = "cancellation"
            drivers.append("cancellation_intent")
            priority_score += 15
        elif "?" in input_data.text:
            intent = "question"

        if has_toxicity:
            toxicity = "severe"
            emotion = "angry"
            drivers.append("toxicity_detected")
            priority_score += 40
        elif has_anger:
            emotion = "angry"
            drivers.append("angry_tone")
            priority_score += 20
        elif has_negative:
            emotion = "frustrated"

        priority_score = min(priority_score, 100)
        label, queue, sla_hint = self._route(
            toxicity=toxicity,
            urgency=urgency,
            emotion=emotion,
            sentiment=sentiment,
        )
        confidence = round(max(0.62, min(0.95, priority_score / 100)), 2)
        explanation = self._explain(label=label, drivers=drivers)

        return ClassificationOutput(
            label=label,
            confidence=confidence,
            risk_level=RISK_BY_LABEL[label],
            recommended_action=ACTION_BY_LABEL[label],
            explanation=explanation,
            raw_scores={
                "priority_score": float(priority_score),
                "confidence": confidence,
            },
            metadata={
                "baseline": "rules",
                "mode": input_data.mode,
                "sentiment": sentiment,
                "emotion": emotion,
                "urgency": urgency,
                "toxicity": toxicity,
                "intent": intent,
                "priority_score": priority_score,
                "queue": queue,
                "sla_hint": sla_hint,
                "drivers": drivers,
            },
        )

    @staticmethod
    def _contains_any(text: str, markers: tuple[str, ...]) -> bool:
        return any(marker in text for marker in markers)

    @staticmethod
    def _route(
        *,
        toxicity: str,
        urgency: str,
        emotion: str,
        sentiment: str,
    ) -> tuple[str, str, str]:
        if toxicity == "severe":
            return "moderation_required", "moderation", "urgent"
        if urgency == "high" or emotion == "angry":
            return "priority_support", "priority_support", "urgent"
        if sentiment in {"negative", "mixed"} or emotion in {"frustrated", "disappointed"}:
            return "review", "review", "same_day"
        return "normal_queue", "normal", "standard"

    @staticmethod
    def _explain(*, label: str, drivers: list[str]) -> str:
        if not drivers:
            return "No escalation markers were matched; route to the normal support queue."
        return f"Route to {label} because of: {', '.join(drivers)}."
