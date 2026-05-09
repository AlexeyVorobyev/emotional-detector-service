import re
from pathlib import Path


def test_baseline_migration_contains_renamed_schema() -> None:
    content = Path("infra/db/alembic/versions/20260509_0001_baseline_schema.py").read_text()

    new_table_names = [
        "identity_users",
        "wallet_balances",
        "wallet_loyalty_tiers",
        "wallet_loyalty_tier_changes",
        "wallet_transactions",
        "wallet_promo_codes",
        "wallet_promo_code_redemptions",
        "mood_analysis_requests",
        "mood_analysis_results",
        "mood_analysis_batches",
        "mood_analysis_batch_items",
        "model_catalog_entries",
        "model_catalog_prices",
        "audit_events",
    ]
    for table_name in new_table_names:
        assert re.search(rf"['\"]{table_name}['\"]", content)

    old_table_names = [
        "users",
        "user_balances",
        "loyalty_tiers",
        "loyalty_tier_history",
        "billing_transactions",
        "promo_codes",
        "promo_code_activations",
        "classification_requests",
        "classification_results",
        "classification_batches",
        "classification_batch_items",
        "ml_models",
        "model_pricing",
        "audit_logs",
    ]
    for table_name in old_table_names:
        assert re.search(rf"['\"]{table_name}['\"]", content) is None

    constraint_names = [
        "uq_wallet_balances_user_id",
        "uq_mood_analysis_batch_items_index",
        "uq_mood_analysis_batch_items_request",
        "uq_model_catalog_prices_model_mode",
        "uq_wallet_promo_code_redemptions_code_user",
    ]
    for constraint_name in constraint_names:
        assert constraint_name in content
