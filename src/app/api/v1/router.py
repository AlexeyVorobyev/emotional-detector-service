from fastapi import APIRouter

from app.api.v1 import admin, analytics, auth, billing, classifications, models

api_router = APIRouter()
api_router.include_router(auth.router, prefix="/identity", tags=["identity"])
api_router.include_router(billing.router, prefix="/wallet", tags=["wallet"])
api_router.include_router(analytics.router, prefix="/insights", tags=["insights"])
api_router.include_router(models.router, prefix="/model-catalog", tags=["model-catalog"])
api_router.include_router(admin.router, prefix="/admin", tags=["admin"])
api_router.include_router(
    classifications.analysis_router,
    prefix="/mood-analyses",
    tags=["mood-analyses"],
)
api_router.include_router(
    classifications.batch_router,
    prefix="/mood-analysis-batches",
    tags=["mood-analysis-batches"],
)
