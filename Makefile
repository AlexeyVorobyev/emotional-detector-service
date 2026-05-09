COMPOSE=docker compose -f infra/compose/docker-compose.yml
COMPOSE_DEV=docker compose -f infra/compose/docker-compose.yml -f infra/compose/docker-compose.dev.yml

.PHONY: install test lint format ci dev smoke load-test acceptance migrate docker-up docker-down docker-logs coverage

install:
	uv sync

test:
	uv run pytest

coverage:
	uv run pytest --cov=app --cov-fail-under=70

lint:
	uv run ruff check .

ci: lint
	uv run pytest -q
	uv run python -m compileall src/app tests infra/db/alembic scripts

format:
	uv run ruff format .

dev:
	uv run fastapi dev src/app/main.py

migrate:
	uv run alembic upgrade head

smoke:
	PYTHONPATH=src uv run python scripts/dev/smoke_test.py

load-test:
	PYTHONPATH=src uv run python scripts/dev/load_test.py

acceptance:
	PYTHONPATH=src uv run python scripts/dev/acceptance_scenario.py

docker-up:
	$(COMPOSE) up -d --build

docker-down:
	$(COMPOSE) down

docker-logs:
	$(COMPOSE) logs -f api worker beat
