from app.domain.ml.classifier_contracts import ClassificationOutput
from app.infrastructure.cache.classification_cache import (
    CachedClassificationResult,
    InMemoryClassificationCache,
)


def test_cache_key_normalizes_whitespace_and_case() -> None:
    cache = InMemoryClassificationCache()

    first = cache.build_key(
        model_code="text_mood",
        mode="standard",
        model_version="v1",
        text=" Hello   WORLD ",
    )
    second = cache.build_key(
        model_code="text_mood",
        mode="standard",
        model_version="v1",
        text="hello world",
    )

    assert first == second


def test_cache_key_includes_model_version() -> None:
    cache = InMemoryClassificationCache()
    result_v1 = CachedClassificationResult(
        label="normal_queue",
        confidence=0.9,
        risk_level="low",
        recommended_action="allow",
        explanation="v1",
        raw_scores={},
        metadata={},
        model_code="text_mood",
        model_version="1.0.0",
    )
    result_v2 = CachedClassificationResult(
        label="unnormal_queue",
        confidence=0.9,
        risk_level="high",
        recommended_action="block",
        explanation="v2",
        raw_scores={},
        metadata={},
        model_code="text_mood",
        model_version="2.0.0",
    )

    cache.set(
        model_code="text_mood",
        mode="standard",
        model_version="1.0.0",
        text="hello",
        result=result_v1,
    )
    cache.set(
        model_code="text_mood",
        mode="standard",
        model_version="2.0.0",
        text="hello",
        result=result_v2,
    )

    assert (
        cache.get(
            model_code="text_mood",
            mode="standard",
            model_version="1.0.0",
            text="hello",
        ).label
        == "normal_queue"
    )
    assert (
        cache.get(
            model_code="text_mood",
            mode="standard",
            model_version="2.0.0",
            text="hello",
        ).label
        == "unnormal_queue"
    )


def test_cached_result_round_trips_to_classification_output() -> None:
    cached = CachedClassificationResult.from_output(
        output=ClassificationOutput(
            label="normal_queue",
            confidence=0.8,
            risk_level="low",
            recommended_action="allow",
            metadata={"source": "test"},
        ),
        model_code="text_mood",
        model_version="baseline-rules-v1",
    )

    output = cached.to_output()

    assert output.label == "normal_queue"
    assert output.metadata == {"source": "test", "cache_hit": True}
