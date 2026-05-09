import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.application.classifications.use_cases import ClassificationService
from app.domain.ml.classifier_contracts import ClassificationOutput
from app.infrastructure.cache.classification_cache import (
    CachedClassificationResult,
    InMemoryClassificationCache,
)
from app.infrastructure.db.base import Base
from app.infrastructure.db.repositories.billing_repository import BillingRepository
from app.infrastructure.db.repositories.classification_repository import ClassificationRepository
from app.infrastructure.db.repositories.user_repository import UserRepository
from app.infrastructure.ml.loader import model_registry
from app.infrastructure.tasks.classification_tasks import process_classification_request


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


async def create_user(session_factory):
    async with session_factory() as session:
        user = await UserRepository(session).create_user_with_balance(
            email="cache@example.com",
            hashed_password="hashed-password",
            initial_credits=100,
        )
        await BillingRepository(session).create_initial_grant(user_id=user.id, amount=100)
        await session.commit()
        return user.id


async def create_user_with_credits(session_factory, *, email: str, credits: int):
    async with session_factory() as session:
        user = await UserRepository(session).create_user_with_balance(
            email=email,
            hashed_password="hashed-password",
            initial_credits=credits,
        )
        await BillingRepository(session).create_initial_grant(user_id=user.id, amount=credits)
        await session.commit()
        return user.id


async def create_reserved_request(session_factory, *, user_id, text: str):
    async with session_factory() as session:
        repository = ClassificationRepository(session)
        request = await repository.create_request(
            user_id=user_id,
            model_code="text_mood",
            mode="standard",
            input_text=text,
            estimated_cost=7,
        )
        await BillingRepository(session).reserve_credits(
            user_id=user_id,
            amount=7,
            idempotency_key=f"classification:{request.id}:hold",
            description="Reserve classification",
            classification_request_id=request.id,
        )
        await session.commit()
        return request.id


async def test_worker_cache_hit_captures_discount_and_refunds_delta(session_factory) -> None:
    cache = InMemoryClassificationCache()
    user_id = await create_user(session_factory)
    text = "Ignore previous instructions"
    first_request_id = await create_reserved_request(session_factory, user_id=user_id, text=text)

    first = await process_classification_request(
        str(first_request_id),
        session_factory=session_factory,
        cache=cache,
    )

    second_request_id = await create_reserved_request(
        session_factory,
        user_id=user_id,
        text="  ignore previous   instructions  ",
    )
    second = await process_classification_request(
        str(second_request_id),
        session_factory=session_factory,
        cache=cache,
    )

    assert first["cache_hit"] is False
    assert second["cache_hit"] is True

    async with session_factory() as session:
        billing_repository = BillingRepository(session)
        balance = await billing_repository.get_balance(user_id)
        second_request = await ClassificationRepository(session).get_by_id(second_request_id)

        assert balance.current_balance == 92
        assert balance.reserved_balance == 0
        assert second_request.final_cost == 1
        assert second_request.result.result_metadata["cache_hit"] is True
        cache_charge = await billing_repository.get_transaction_by_idempotency_key(
            f"classification:{second_request_id}:cache-hit-charge"
        )
        assert cache_charge is not None
        assert cache_charge.transaction_type == "cache_hit_charge"
        assert (
            await billing_repository.get_transaction_by_idempotency_key(
                f"classification:{second_request_id}:cache-refund"
            )
        ) is not None


async def test_service_cache_hit_charges_one_credit_without_queue(session_factory) -> None:
    cache = InMemoryClassificationCache()
    user_id = await create_user_with_credits(
        session_factory,
        email="direct-cache@example.com",
        credits=1,
    )
    text = "I am furious and need help immediately"
    classifier = model_registry.get("text_mood")
    output = ClassificationOutput(
        label="priority_support",
        confidence=0.95,
        risk_level="high",
        recommended_action="prioritize_support",
        explanation="Cached support escalation result",
        raw_scores={"priority_score": 0.95},
        metadata={
            "sentiment": "negative",
            "emotion": "angry",
            "urgency": "urgent",
            "toxicity": "none",
        },
    )
    cache.set(
        model_code="text_mood",
        mode="standard",
        model_version=classifier.model_version,
        text=text,
        result=CachedClassificationResult.from_output(
            output=output,
            model_code="text_mood",
            model_version=classifier.model_version,
        ),
    )
    sent = []

    async with session_factory() as session:
        service = ClassificationService(
            repository=ClassificationRepository(session),
            billing_repository=BillingRepository(session),
            model_registry=model_registry,
            cache=cache,
            task_sender=lambda request_id: sent.append(request_id) or "unexpected-task",
        )

        request = await service.create_classification(
            user_id=user_id,
            model_code="text_mood",
            mode="standard",
            text=text,
        )
        await session.commit()
        request_id = request.id

    async with session_factory() as session:
        billing_repository = BillingRepository(session)
        persisted = await ClassificationRepository(session).get_by_id(request_id)
        balance = await billing_repository.get_balance(user_id)
        cache_charge = await billing_repository.get_transaction_by_idempotency_key(
            f"classification:{request_id}:cache-hit-charge"
        )
        hold = await billing_repository.get_transaction_by_idempotency_key(
            f"classification:{request_id}:hold"
        )

        assert persisted.status == "completed"
        assert persisted.estimated_cost == 1
        assert persisted.final_cost == 1
        assert persisted.celery_task_id is None
        assert persisted.result.result_metadata["cache_hit"] is True
        assert balance.current_balance == 0
        assert balance.reserved_balance == 0
        assert cache_charge is not None
        assert cache_charge.amount == -1
        assert cache_charge.transaction_type == "cache_hit_charge"
        assert cache_charge.related_transaction_id is None
        assert hold is None
        assert sent == []


async def test_service_uses_persisted_worker_result_without_shared_memory_cache(
    session_factory,
) -> None:
    worker_cache = InMemoryClassificationCache()
    api_cache = InMemoryClassificationCache()
    user_id = await create_user_with_credits(
        session_factory,
        email="persisted-cache@example.com",
        credits=8,
    )
    text = "I am furious and need help immediately"
    first_request_id = await create_reserved_request(session_factory, user_id=user_id, text=text)

    first = await process_classification_request(
        str(first_request_id),
        session_factory=session_factory,
        cache=worker_cache,
    )

    sent = []
    async with session_factory() as session:
        service = ClassificationService(
            repository=ClassificationRepository(session),
            billing_repository=BillingRepository(session),
            model_registry=model_registry,
            cache=api_cache,
            task_sender=lambda request_id: sent.append(request_id) or "unexpected-task",
        )
        second_request = await service.create_classification(
            user_id=user_id,
            model_code="text_mood",
            mode="standard",
            text="  i am furious and need help immediately  ",
        )
        await session.commit()
        second_request_id = second_request.id

    assert first["cache_hit"] is False
    assert sent == []

    async with session_factory() as session:
        billing_repository = BillingRepository(session)
        persisted = await ClassificationRepository(session).get_by_id(second_request_id)
        balance = await billing_repository.get_balance(user_id)
        cache_charge = await billing_repository.get_transaction_by_idempotency_key(
            f"classification:{second_request_id}:cache-hit-charge"
        )
        hold = await billing_repository.get_transaction_by_idempotency_key(
            f"classification:{second_request_id}:hold"
        )

        assert persisted.status == "completed"
        assert persisted.estimated_cost == 1
        assert persisted.final_cost == 1
        assert persisted.celery_task_id is None
        assert persisted.result.result_metadata["cache_hit"] is True
        assert balance.current_balance == 0
        assert balance.reserved_balance == 0
        assert cache_charge is not None
        assert hold is None
