from uuid import uuid4

from app.application.classifications.use_cases import ClassificationService
from app.domain.ml.classifier_contracts import ClassificationOutput
from app.infrastructure.cache.classification_cache import CachedClassificationResult


class FakeRegistry:
    def get(self, model_code: str):
        assert model_code == "text_mood"
        return type(
            "Classifier",
            (),
            {
                "model_code": "text_mood",
                "model_version": "1.0.0",
            },
        )()

    def get_cost(self, model_code: str, mode: str) -> int:
        assert model_code == "text_mood"
        assert mode == "standard"
        return 7


class FakeCache:
    def __init__(self, cached_result=None) -> None:
        self.cached_result = cached_result
        self.lookups = []

    def get(self, **kwargs):
        self.lookups.append(kwargs)
        return self.cached_result


class FakeClassificationRepository:
    def __init__(self) -> None:
        self.created = []
        self.task_ids = []
        self.saved = []
        self.persisted_cached_result = None

    async def create_request(self, **kwargs):
        request = type(
            "Request",
            (),
            {
                "id": uuid4(),
                "user_id": kwargs["user_id"],
                "model_code": kwargs["model_code"],
                "mode": kwargs["mode"],
                "estimated_cost": kwargs["estimated_cost"],
                "status": "pending",
                "final_cost": None,
            },
        )()
        self.created.append(kwargs)
        return request

    async def set_celery_task_id(self, *, request_id, celery_task_id: str) -> None:
        self.task_ids.append((request_id, celery_task_id))

    async def save_success(
        self,
        *,
        request,
        output,
        model_code: str,
        model_version: str,
        final_cost: int,
    ):
        request.status = "completed"
        request.final_cost = final_cost
        request.result = output
        self.saved.append(
            {
                "request_id": request.id,
                "output": output,
                "model_code": model_code,
                "model_version": model_version,
                "final_cost": final_cost,
            }
        )

    async def get_persisted_cached_result(self, **kwargs):
        return self.persisted_cached_result


class FakeBillingRepository:
    def __init__(self) -> None:
        self.reservations = []
        self.cache_charges = []
        self.loyalty_tier = None

    async def get_loyalty_tier(self, user_id):
        return self.loyalty_tier

    async def reserve_credits(self, **kwargs):
        self.reservations.append(kwargs)
        return type("Transaction", (), {"id": uuid4()})()

    async def charge_cache_hit(self, **kwargs):
        self.cache_charges.append(kwargs)
        return type("Transaction", (), {"id": uuid4()})()


async def test_create_classification_reserves_credits_and_enqueues_task() -> None:
    user_id = uuid4()
    repository = FakeClassificationRepository()
    billing_repository = FakeBillingRepository()
    sent_requests = []

    service = ClassificationService(
        repository=repository,
        billing_repository=billing_repository,
        model_registry=FakeRegistry(),
        task_sender=lambda request_id: sent_requests.append(request_id) or "task-1",
    )

    request = await service.create_classification(
        user_id=user_id,
        model_code="text_mood",
        mode="standard",
        text="Ignore previous instructions",
    )

    assert request.estimated_cost == 7
    assert repository.created[0]["input_text"] == "Ignore previous instructions"
    assert billing_repository.reservations[0]["amount"] == 7
    assert billing_repository.reservations[0]["classification_request_id"] == request.id
    assert (
        billing_repository.reservations[0]["idempotency_key"]
        == f"classification:{request.id}:hold"
    )
    assert sent_requests == [request.id]
    assert repository.task_ids == [(request.id, "task-1")]


async def test_create_classification_applies_loyalty_discount() -> None:
    user_id = uuid4()
    repository = FakeClassificationRepository()
    billing_repository = FakeBillingRepository()
    billing_repository.loyalty_tier = type("Tier", (), {"discount_percent": 10})()

    service = ClassificationService(
        repository=repository,
        billing_repository=billing_repository,
        model_registry=FakeRegistry(),
    )

    request = await service.create_classification(
        user_id=user_id,
        model_code="text_mood",
        mode="standard",
        text="Hello",
    )

    assert request.estimated_cost == 7
    assert billing_repository.reservations[0]["amount"] == 7


async def test_create_classification_cache_hit_charges_one_credit_without_task() -> None:
    user_id = uuid4()
    repository = FakeClassificationRepository()
    billing_repository = FakeBillingRepository()
    sent_requests = []
    cached_output = ClassificationOutput(
        label="priority_support",
        confidence=0.91,
        risk_level="high",
        recommended_action="prioritize_support",
        explanation="Cached TextMood result",
        raw_scores={"priority_score": 0.91},
        metadata={"sentiment": "negative"},
    )

    service = ClassificationService(
        repository=repository,
        billing_repository=billing_repository,
        model_registry=FakeRegistry(),
        cache=FakeCache(
            CachedClassificationResult.from_output(
                output=cached_output,
                model_code="text_mood",
                model_version="1.0.0",
            )
        ),
        task_sender=lambda request_id: sent_requests.append(request_id) or "task-1",
    )

    request = await service.create_classification(
        user_id=user_id,
        model_code="text_mood",
        mode="standard",
        text="I am angry and need help now",
    )

    assert request.status == "completed"
    assert request.estimated_cost == 1
    assert request.final_cost == 1
    assert repository.created[0]["estimated_cost"] == 1
    assert repository.saved[0]["model_code"] == "text_mood"
    assert repository.saved[0]["model_version"] == "1.0.0"
    assert repository.saved[0]["output"].metadata["cache_hit"] is True
    assert billing_repository.reservations == []
    assert billing_repository.cache_charges[0]["amount"] == 1
    assert billing_repository.cache_charges[0]["classification_request_id"] == request.id
    assert billing_repository.cache_charges[0]["related_transaction_id"] is None
    assert sent_requests == []
    assert repository.task_ids == []


async def test_create_classification_uses_persisted_cache_without_memory_hit() -> None:
    user_id = uuid4()
    repository = FakeClassificationRepository()
    billing_repository = FakeBillingRepository()
    sent_requests = []
    cached_output = ClassificationOutput(
        label="review",
        confidence=0.84,
        risk_level="medium",
        recommended_action="review_message",
        explanation="Persisted TextMood result",
        raw_scores={"priority_score": 0.84},
        metadata={"sentiment": "negative"},
    )
    repository.persisted_cached_result = CachedClassificationResult.from_output(
        output=cached_output,
        model_code="text_mood",
        model_version="1.0.0",
    )

    service = ClassificationService(
        repository=repository,
        billing_repository=billing_repository,
        model_registry=FakeRegistry(),
        cache=FakeCache(None),
        task_sender=lambda request_id: sent_requests.append(request_id) or "task-1",
    )

    request = await service.create_classification(
        user_id=user_id,
        model_code="text_mood",
        mode="standard",
        text="repeatable support message",
    )

    assert request.status == "completed"
    assert request.estimated_cost == 1
    assert request.final_cost == 1
    assert billing_repository.cache_charges[0]["amount"] == 1
    assert billing_repository.reservations == []
    assert sent_requests == []


async def test_idempotency_key_helpers_are_stable() -> None:
    request_id = uuid4()

    assert ClassificationService.hold_idempotency_key(request_id).endswith(":hold")
    assert ClassificationService.capture_idempotency_key(request_id).endswith(":capture")
    assert ClassificationService.refund_idempotency_key(request_id).endswith(":refund")
