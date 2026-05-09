from uuid import uuid4

from app.application.classifications.use_cases import (
    ClassificationBatchSizeError,
    ClassificationService,
)
from app.domain.ml.classifier_contracts import ClassificationOutput
from app.infrastructure.cache.classification_cache import CachedClassificationResult


class FakeRegistry:
    def get(self, model_code: str):
        return type(
            "Classifier",
            (),
            {
                "model_code": "text_mood",
                "model_version": "1.0.0",
            },
        )()

    def get_cost(self, model_code: str, mode: str) -> int:
        return 7


class FakeCache:
    def __init__(self, hits_by_text: dict[str, CachedClassificationResult] | None = None) -> None:
        self.hits_by_text = hits_by_text or {}
        self.lookups = []

    def get(self, **kwargs):
        self.lookups.append(kwargs)
        return self.hits_by_text.get(kwargs["text"])


class FakeRepository:
    def __init__(self) -> None:
        self.batch_id = uuid4()
        self.requests = []
        self.batch_items = []
        self.saved = []
        self.completed_items = []
        self.progress_updates = []
        self.persisted_hits_by_text = {}

    async def create_batch(self, **kwargs):
        return type(
            "Batch",
            (),
            {
                "id": self.batch_id,
                "status": "pending",
                "total_requests": kwargs["total_requests"],
                "estimated_cost": kwargs["estimated_cost"],
            },
        )()

    async def create_request(self, **kwargs):
        request = type(
            "Request",
            (),
            {
                "id": uuid4(),
                "model_code": kwargs["model_code"],
                "mode": kwargs["mode"],
                "estimated_cost": kwargs["estimated_cost"],
                "status": "pending",
                "final_cost": None,
            },
        )()
        self.requests.append((request, kwargs))
        return request

    async def create_batch_item(self, **kwargs):
        self.batch_items.append(kwargs)
        return type("BatchItem", (), kwargs)()

    async def set_celery_task_id(self, *, request_id, celery_task_id: str) -> None:
        return None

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

    async def mark_batch_item_completed(self, request_id, final_cost: int | None = None) -> None:
        self.completed_items.append((request_id, final_cost))

    async def update_batch_progress(self, batch_id):
        self.progress_updates.append(batch_id)

    async def get_persisted_cached_result(self, **kwargs):
        return self.persisted_hits_by_text.get(kwargs["text"])


class FakeBillingRepository:
    def __init__(self) -> None:
        self.reservations = []
        self.cache_charges = []
        self.loyalty_tier = None

    async def get_loyalty_tier(self, user_id):
        return self.loyalty_tier

    async def reserve_credits(self, **kwargs):
        self.reservations.append(kwargs)

    async def charge_cache_hit(self, **kwargs):
        self.cache_charges.append(kwargs)


async def test_create_batch_creates_children_reserves_and_enqueues() -> None:
    repository = FakeRepository()
    billing_repository = FakeBillingRepository()
    sent = []
    service = ClassificationService(
        repository=repository,
        billing_repository=billing_repository,
        model_registry=FakeRegistry(),
        task_sender=lambda request_id: sent.append(request_id) or f"task-{len(sent)}",
    )

    result = await service.create_batch(
        user_id=uuid4(),
        model_code="text_mood",
        mode="standard",
        items=["one", "two"],
    )

    assert result["batch"].estimated_cost == 14
    assert len(result["requests"]) == 2
    assert len(billing_repository.reservations) == 2
    assert [request.id for request in result["requests"]] == sent


async def test_create_batch_rejects_empty_payload() -> None:
    service = ClassificationService(
        repository=FakeRepository(),
        billing_repository=FakeBillingRepository(),
        model_registry=FakeRegistry(),
    )

    try:
        await service.create_batch(
            user_id=uuid4(),
            model_code="text_mood",
            mode="standard",
            items=[],
        )
    except ClassificationBatchSizeError:
        return

    raise AssertionError("Expected ClassificationBatchSizeError")


async def test_create_batch_accepts_100_items() -> None:
    repository = FakeRepository()
    billing_repository = FakeBillingRepository()
    service = ClassificationService(
        repository=repository,
        billing_repository=billing_repository,
        model_registry=FakeRegistry(),
    )

    result = await service.create_batch(
        user_id=uuid4(),
        model_code="text_mood",
        mode="standard",
        items=[f"text {index}" for index in range(100)],
    )

    assert result["batch"].total_requests == 100
    assert len(result["requests"]) == 100
    assert len(billing_repository.reservations) == 100


async def test_create_batch_applies_loyalty_discount() -> None:
    repository = FakeRepository()
    billing_repository = FakeBillingRepository()
    billing_repository.loyalty_tier = type("Tier", (), {"discount_percent": 10})()
    service = ClassificationService(
        repository=repository,
        billing_repository=billing_repository,
        model_registry=FakeRegistry(),
    )

    result = await service.create_batch(
        user_id=uuid4(),
        model_code="text_mood",
        mode="standard",
        items=["one", "two"],
    )

    assert result["batch"].estimated_cost == 14
    assert [reservation["amount"] for reservation in billing_repository.reservations] == [7, 7]


async def test_create_batch_cache_hit_completes_item_and_only_enqueues_miss() -> None:
    repository = FakeRepository()
    billing_repository = FakeBillingRepository()
    sent = []
    cached_output = ClassificationOutput(
        label="review",
        confidence=0.82,
        risk_level="medium",
        recommended_action="review_message",
        explanation="Cached TextMood result",
        raw_scores={"priority_score": 0.82},
        metadata={"sentiment": "negative"},
    )
    cached_result = CachedClassificationResult.from_output(
        output=cached_output,
        model_code="text_mood",
        model_version="1.0.0",
    )
    service = ClassificationService(
        repository=repository,
        billing_repository=billing_repository,
        model_registry=FakeRegistry(),
        cache=FakeCache({"cached": cached_result}),
        task_sender=lambda request_id: sent.append(request_id) or f"task-{len(sent)}",
    )

    result = await service.create_batch(
        user_id=uuid4(),
        model_code="text_mood",
        mode="standard",
        items=["cached", "miss"],
    )

    cached_request, cached_kwargs = repository.requests[0]
    miss_request, miss_kwargs = repository.requests[1]
    assert result["batch"].estimated_cost == 8
    assert cached_kwargs["estimated_cost"] == 1
    assert miss_kwargs["estimated_cost"] == 7
    assert cached_request.status == "completed"
    assert cached_request.final_cost == 1
    assert miss_request.status == "pending"
    assert billing_repository.cache_charges[0]["amount"] == 1
    assert billing_repository.cache_charges[0]["classification_request_id"] == cached_request.id
    assert billing_repository.reservations[0]["amount"] == 7
    assert billing_repository.reservations[0]["classification_request_id"] == miss_request.id
    assert sent == [miss_request.id]
    assert repository.completed_items == [(cached_request.id, 1)]
    assert repository.progress_updates == [repository.batch_id]
