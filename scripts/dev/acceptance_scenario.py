from __future__ import annotations

import json
import os
import time
from urllib.request import Request, urlopen


def request_json(
    method: str,
    url: str,
    *,
    token: str | None = None,
    payload: dict | None = None,
) -> dict:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, data=data, headers=headers, method=method)
    with urlopen(request, timeout=10) as response:
        if response.status >= 400:
            raise RuntimeError(f"{method} {url} failed with HTTP {response.status}")
        return json.loads(response.read().decode("utf-8"))


def request_text(url: str) -> str:
    with urlopen(url, timeout=10) as response:
        if response.status >= 400:
            raise RuntimeError(f"GET {url} failed with HTTP {response.status}")
        return response.read().decode("utf-8")


def reconcile_balance(transactions: list[dict], *, reserved_balance: int) -> int:
    current = 0
    for transaction in transactions:
        transaction_type = transaction["transaction_type"]
        amount = transaction["amount"]
        if transaction_type in {"initial_grant", "top_up", "promo_grant", "inference_refund"}:
            current += amount
        elif transaction_type == "inference_hold":
            current += amount
        elif transaction_type == "inference_capture":
            continue
    return current


def wait_for_classification(
    base_url: str,
    *,
    token: str,
    request_id: str,
    timeout_seconds: int = 60,
) -> dict:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        result = request_json(
            "GET",
            f"{base_url}/api/v1/mood-analyses/{request_id}",
            token=token,
        )
        if result["status"] in {"completed", "failed", "partial_success"}:
            return result
        time.sleep(1)
    raise TimeoutError(f"Classification {request_id} did not complete in time")


def main() -> int:
    base_url = os.getenv("TEXTMOOD_BASE_URL", "http://127.0.0.1:8000")
    email = f"acceptance-{int(time.time())}@example.com"
    password = "password123"

    request_json("GET", f"{base_url}/health")
    request_json("GET", f"{base_url}/openapi.json")
    request_json("GET", f"{base_url}/api/v1/model-catalog")

    auth = request_json(
        "POST",
        f"{base_url}/api/v1/identity/users",
        payload={"email": email, "password": password},
    )
    token = auth["access_token"]

    me = request_json("GET", f"{base_url}/api/v1/identity/profile", token=token)
    assert me["email"] == email

    balance = request_json("GET", f"{base_url}/api/v1/wallet/balance", token=token)
    expected_initial = int(os.getenv("INITIAL_CREDITS", "100"))
    assert balance["current_balance"] == expected_initial
    assert balance["reserved_balance"] == 0

    preview = request_json(
        "POST",
        f"{base_url}/api/v1/mood-analyses/preview",
        payload={
            "model_code": "text_mood",
            "mode": "standard",
            "text": "Срочно верните деньги, поддержка не отвечает",
        },
    )
    assert preview["label"] == "priority_support"

    created = request_json(
        "POST",
        f"{base_url}/api/v1/mood-analyses",
        token=token,
        payload={
            "model_code": "text_mood",
            "mode": "standard",
            "text": "Срочно верните деньги, поддержка не отвечает",
        },
    )
    result = wait_for_classification(base_url, token=token, request_id=created["request_id"])
    assert result["status"] == "completed"

    batch = request_json(
        "POST",
        f"{base_url}/api/v1/mood-analysis-batches",
        token=token,
        payload={
            "model_code": "text_mood",
            "mode": "standard",
            "items": ["Спасибо, все отлично", "Плохо, оператор не отвечает", "Срочно помогите"],
        },
    )
    assert batch["total_requests"] == 3

    for request_id in batch["request_ids"]:
        batch_result = wait_for_classification(base_url, token=token, request_id=request_id)
        assert batch_result["status"] == "completed"

    transactions = request_json("GET", f"{base_url}/api/v1/wallet/transactions", token=token)
    final_balance = request_json("GET", f"{base_url}/api/v1/wallet/balance", token=token)
    expected_current = reconcile_balance(
        transactions["items"],
        reserved_balance=final_balance["reserved_balance"],
    )
    assert final_balance["current_balance"] == expected_current

    metrics = request_text(f"{base_url}/metrics")
    assert "textmood_http_requests_total" in metrics

    print(json.dumps({"status": "ok", "email": email, "balance": final_balance}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
