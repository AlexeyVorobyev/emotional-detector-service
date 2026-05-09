from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_endpoint() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "TextMood Analytics"}


def test_readiness_route_registered() -> None:
    route_paths = {route.path for route in app.routes}

    assert "/ready" in route_paths


def test_models_endpoint_lists_plugins() -> None:
    response = client.get("/api/v1/model-catalog")

    assert response.status_code == 200
    payload = response.json()
    assert {item["model_code"] for item in payload["items"]} == {"text_mood"}


def test_sync_preview_runs_text_mood() -> None:
    response = client.post(
        "/api/v1/mood-analyses/preview",
        json={
            "model_code": "text_mood",
            "mode": "standard",
            "text": "Срочно верните деньги, поддержка не отвечает",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "completed"
    assert payload["label"] == "priority_support"
    assert payload["recommended_action"] == "priority_support"
    assert payload["cost"] == 5
    assert payload["raw_scores"]["priority_score"] == 85.0
    assert payload["metadata"]["sentiment"] == "negative"
    assert payload["metadata"]["urgency"] == "high"
    assert payload["metadata"]["drivers"] == [
        "negative_tone",
        "high_urgency",
        "refund_intent",
    ]


def test_create_classification_requires_authentication() -> None:
    response = client.post(
        "/api/v1/mood-analyses",
        json={"model_code": "text_mood", "mode": "basic", "text": "Спасибо, отлично"},
    )

    assert response.status_code == 401
