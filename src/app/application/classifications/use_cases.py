from collections.abc import Callable
from typing import Any
from uuid import UUID

from app.core.config import settings
from app.domain.billing.services import calculate_discounted_cost
from app.infrastructure.cache.classification_cache import classification_cache
from app.infrastructure.db.repositories.billing_repository import BillingRepository
from app.infrastructure.db.repositories.classification_repository import ClassificationRepository

MAX_BATCH_ITEMS = 100


class ClassificationNotFoundError(Exception):
    pass


class ClassificationBatchNotFoundError(Exception):
    pass


class ClassificationBatchSizeError(Exception):
    pass


class ClassificationService:
    def __init__(
        self,
        *,
        repository: ClassificationRepository,
        billing_repository: BillingRepository,
        model_registry,
        cache=classification_cache,
        task_sender: Callable[[UUID], Any] | None = None,
    ) -> None:
        self.repository = repository
        self.billing_repository = billing_repository
        self.model_registry = model_registry
        self.cache = cache
        self.task_sender = task_sender

    async def create_classification(
        self,
        *,
        user_id: UUID,
        model_code: str,
        mode: str,
        text: str,
    ):
        estimated_cost = await self._estimate_cost(
            user_id=user_id,
            model_code=model_code,
            mode=mode,
        )
        classifier = self.model_registry.get(model_code)
        cached_result = await self._get_cached_result(
            model_code=model_code,
            mode=mode,
            model_version=classifier.model_version,
            text=text,
        )
        if cached_result is not None:
            final_cost = self._cache_hit_cost(estimated_cost)
            request = await self.repository.create_request(
                user_id=user_id,
                model_code=model_code,
                mode=mode,
                input_text=text,
                estimated_cost=final_cost,
            )
            await self.billing_repository.charge_cache_hit(
                user_id=user_id,
                amount=final_cost,
                idempotency_key=self.cache_hit_charge_idempotency_key(request.id),
                related_transaction_id=None,
                description=f"Charge cache hit for classification {request.id}",
                classification_request_id=request.id,
            )
            await self.repository.save_success(
                request=request,
                output=cached_result.to_output(),
                model_code=cached_result.model_code,
                model_version=cached_result.model_version,
                final_cost=final_cost,
            )
            return request

        request = await self.repository.create_request(
            user_id=user_id,
            model_code=model_code,
            mode=mode,
            input_text=text,
            estimated_cost=estimated_cost,
        )
        await self.billing_repository.reserve_credits(
            user_id=user_id,
            amount=estimated_cost,
            idempotency_key=self.hold_idempotency_key(request.id),
            description=f"Reserve classification {request.id}",
            classification_request_id=request.id,
        )

        if self.task_sender is not None:
            task = self.task_sender(request.id)
            task_id = getattr(task, "id", None) or (task if isinstance(task, str) else None)
            if task_id is not None:
                await self.repository.set_celery_task_id(
                    request_id=request.id,
                    celery_task_id=str(task_id),
                )
        return request

    async def create_batch(
        self,
        *,
        user_id: UUID,
        model_code: str,
        mode: str,
        items: list[str],
    ) -> dict:
        if not items or len(items) > MAX_BATCH_ITEMS:
            raise ClassificationBatchSizeError("Batch size must be between 1 and 100")

        estimated_cost_per_item = await self._estimate_cost(
            user_id=user_id,
            model_code=model_code,
            mode=mode,
        )
        classifier = self.model_registry.get(model_code)
        item_plans = []
        for text in items:
            cached_result = await self._get_cached_result(
                model_code=model_code,
                mode=mode,
                model_version=classifier.model_version,
                text=text,
            )
            item_plans.append(
                {
                    "text": text,
                    "cached_result": cached_result,
                    "estimated_cost": (
                        self._cache_hit_cost(estimated_cost_per_item)
                        if cached_result is not None
                        else estimated_cost_per_item
                    ),
                }
            )

        batch = await self.repository.create_batch(
            user_id=user_id,
            total_requests=len(items),
            estimated_cost=sum(plan["estimated_cost"] for plan in item_plans),
        )
        requests = []
        requests_to_enqueue = []
        has_cached_item = False
        for item_index, plan in enumerate(item_plans):
            request = await self.repository.create_request(
                user_id=user_id,
                batch_id=batch.id,
                model_code=model_code,
                mode=mode,
                input_text=plan["text"],
                estimated_cost=plan["estimated_cost"],
            )
            await self.repository.create_batch_item(
                batch_id=batch.id,
                classification_request_id=request.id,
                item_index=item_index,
                estimated_cost=plan["estimated_cost"],
            )
            cached_result = plan["cached_result"]
            if cached_result is not None:
                final_cost = plan["estimated_cost"]
                await self.billing_repository.charge_cache_hit(
                    user_id=user_id,
                    amount=final_cost,
                    idempotency_key=self.cache_hit_charge_idempotency_key(request.id),
                    related_transaction_id=None,
                    description=f"Charge cache hit for classification {request.id}",
                    classification_request_id=request.id,
                )
                await self.repository.save_success(
                    request=request,
                    output=cached_result.to_output(),
                    model_code=cached_result.model_code,
                    model_version=cached_result.model_version,
                    final_cost=final_cost,
                )
                await self.repository.mark_batch_item_completed(
                    request.id,
                    final_cost=final_cost,
                )
                has_cached_item = True
            else:
                await self.billing_repository.reserve_credits(
                    user_id=user_id,
                    amount=plan["estimated_cost"],
                    idempotency_key=self.hold_idempotency_key(request.id),
                    description=f"Reserve classification {request.id}",
                    classification_request_id=request.id,
                )
                requests_to_enqueue.append(request)
            requests.append(request)

        if has_cached_item:
            await self.repository.update_batch_progress(batch.id)

        for request in requests_to_enqueue:
            if self.task_sender is not None:
                task = self.task_sender(request.id)
                task_id = getattr(task, "id", None) or (task if isinstance(task, str) else None)
                if task_id is not None:
                    await self.repository.set_celery_task_id(
                        request_id=request.id,
                        celery_task_id=str(task_id),
                    )

        return {"batch": batch, "requests": requests}

    async def get_classification(self, *, user_id: UUID, request_id: UUID):
        request = await self.repository.get_by_id_for_user(request_id=request_id, user_id=user_id)
        if request is None:
            raise ClassificationNotFoundError("Classification request was not found")
        return request

    async def list_classifications(self, *, user_id: UUID, limit: int = 50):
        return await self.repository.list_for_user(user_id=user_id, limit=limit)

    async def get_batch(self, *, user_id: UUID, batch_id: UUID):
        batch = await self.repository.get_batch_for_user(batch_id=batch_id, user_id=user_id)
        if batch is None:
            raise ClassificationBatchNotFoundError("Classification batch was not found")
        return batch

    @staticmethod
    def hold_idempotency_key(request_id: UUID) -> str:
        return f"classification:{request_id}:hold"

    @staticmethod
    def capture_idempotency_key(request_id: UUID) -> str:
        return f"classification:{request_id}:capture"

    @staticmethod
    def refund_idempotency_key(request_id: UUID) -> str:
        return f"classification:{request_id}:refund"

    @staticmethod
    def cache_hit_charge_idempotency_key(request_id: UUID) -> str:
        return f"classification:{request_id}:cache-hit-charge"

    @staticmethod
    def _cache_hit_cost(estimated_cost: int) -> int:
        return min(settings.cache_hit_cost, estimated_cost)

    async def _get_cached_result(
        self,
        *,
        model_code: str,
        mode: str,
        model_version: str,
        text: str,
    ):
        cached_result = self.cache.get(
            model_code=model_code,
            mode=mode,
            model_version=model_version,
            text=text,
        )
        if cached_result is not None:
            return cached_result
        return await self.repository.get_persisted_cached_result(
            model_code=model_code,
            mode=mode,
            model_version=model_version,
            text=text,
        )

    async def _estimate_cost(self, *, user_id: UUID, model_code: str, mode: str) -> int:
        base_cost = self.model_registry.get_cost(model_code, mode)
        tier = await self.billing_repository.get_loyalty_tier(user_id)
        discount_percent = tier.discount_percent if tier is not None else 0
        return calculate_discounted_cost(
            base_cost=base_cost,
            discount_percent=discount_percent,
        )
