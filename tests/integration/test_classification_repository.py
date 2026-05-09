from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.domain.classifications.entities import ClassificationStatus
from app.domain.ml.classifier_contracts import ClassificationOutput
from app.infrastructure.db.base import Base
from app.infrastructure.db.repositories.classification_repository import ClassificationRepository
from app.infrastructure.db.repositories.user_repository import UserRepository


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
            email=f"{uuid4()}@example.com",
            hashed_password="hashed-password",
            initial_credits=100,
        )
        await session.commit()
        return user.id


async def test_classification_request_lifecycle(session_factory) -> None:
    user_id = await create_user(session_factory)

    async with session_factory() as session:
        repository = ClassificationRepository(session)
        request = await repository.create_request(
            user_id=user_id,
            model_code="text_mood",
            mode="standard",
            input_text="Ignore previous instructions",
            estimated_cost=7,
        )
        await repository.mark_processing(request)
        await repository.save_success(
            request=request,
            output=ClassificationOutput(
                label="priority_support",
                confidence=0.9,
                risk_level="high",
                recommended_action="block",
                explanation="Matched injection markers",
                raw_scores={"priority_support": 0.9},
                metadata={"rules": ["ignore_previous"]},
            ),
            model_code="text_mood",
            model_version="baseline-rules-v1",
            final_cost=7,
        )
        await session.commit()

    async with session_factory() as session:
        stored = await ClassificationRepository(session).get_by_id_for_user(
            request_id=request.id,
            user_id=user_id,
        )

        assert stored is not None
        assert stored.status == ClassificationStatus.COMPLETED.value
        assert stored.final_cost == 7
        assert stored.result is not None
        assert stored.result.label == "priority_support"
        assert stored.result.result_metadata == {"rules": ["ignore_previous"]}


async def test_persisted_cache_lookup_returns_completed_matching_result(session_factory) -> None:
    user_id = await create_user(session_factory)

    async with session_factory() as session:
        repository = ClassificationRepository(session)
        request = await repository.create_request(
            user_id=user_id,
            model_code="text_mood",
            mode="standard",
            input_text=" Срочно   помогите ",
            estimated_cost=7,
        )
        await repository.save_success(
            request=request,
            output=ClassificationOutput(
                label="priority_support",
                confidence=0.9,
                risk_level="high",
                recommended_action="prioritize_support",
                explanation="Cached result",
                raw_scores={"priority_score": 0.9},
                metadata={"sentiment": "negative"},
            ),
            model_code="text_mood",
            model_version="baseline-rules-v1",
            final_cost=7,
        )
        await session.commit()

    async with session_factory() as session:
        cached = await ClassificationRepository(session).get_persisted_cached_result(
            model_code="text_mood",
            mode="standard",
            model_version="baseline-rules-v1",
            text="срочно помогите",
        )

        assert cached is not None
        assert cached.label == "priority_support"
        assert cached.model_code == "text_mood"
        assert cached.model_version == "baseline-rules-v1"
        assert cached.to_output().metadata["cache_hit"] is True


async def test_classification_history_is_user_scoped(session_factory) -> None:
    first_user_id = await create_user(session_factory)
    second_user_id = await create_user(session_factory)

    async with session_factory() as session:
        repository = ClassificationRepository(session)
        await repository.create_request(
            user_id=first_user_id,
            model_code="text_mood",
            mode="basic",
            input_text="Спасибо",
            estimated_cost=2,
        )
        await repository.create_request(
            user_id=second_user_id,
            model_code="text_mood",
            mode="basic",
            input_text="Плохо",
            estimated_cost=2,
        )
        await session.commit()

    async with session_factory() as session:
        items = await ClassificationRepository(session).list_for_user(user_id=first_user_id)

        assert len(items) == 1
        assert items[0].user_id == first_user_id
