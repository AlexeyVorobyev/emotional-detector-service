from app.api.v1.router import api_router


def test_api_router_includes_analytics_routes() -> None:
    route_paths = {route.path for route in api_router.routes}

    assert "/insights/overview" in route_paths
    assert "/insights/usage" in route_paths
    assert "/insights/costs" in route_paths
    assert "/insights/model-catalog" in route_paths
    assert "/insights/model-breakdown" in route_paths
    assert "/insights/label-breakdown" in route_paths
    assert "/insights/mood-trends" in route_paths
