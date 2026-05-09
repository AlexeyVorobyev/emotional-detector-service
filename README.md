# TextMood Analytics

TextMood Analytics - MVP ML-сервиса для анализа клиентских сообщений. Пользователь
регистрируется, получает внутренние кредиты, отправляет текст на анализ, а сервис
асинхронно определяет настроение, срочность, токсичность, intent, риск и рекомендуемую
очередь обработки обращения.

Проект собран как backend-система:
FastAPI API, PostgreSQL, SQLAlchemy/Alembic, Redis, Celery worker, JWT-аутентификация,
транзакционный биллинг, model catalog, Streamlit dashboard, Prometheus/Grafana и тесты.

![Swagger API overview](images/01-swagger-api-overview.png)

## Что делает сервис

- Принимает клиентское сообщение и классифицирует его в один из маршрутов:
  `normal_queue`, `review`, `priority_support`, `moderation_required`.
- Возвращает не только label, но и продуктовые признаки: sentiment, emotion, urgency,
  toxicity, intent, priority score, SLA hint и объясняющие drivers.
- Запускает полноценный async inference: API создаёт заявку, Celery worker забирает задачу
  из Redis, выполняет классификацию и сохраняет результат.
- Списывает внутренние кредиты за успешный inference, поддерживает резервирование,
  фиксацию списания и возврат при ошибке.
- Даёт разные цены для режимов модели: `basic` стоит 2 кредита, `standard` - 5 кредитов.
- Поддерживает batch processing до 100 текстов за один запрос.
- Умеет кешировать результаты: повторный inference по тому же тексту и версии модели
  проходит дешевле.
- Ведёт историю запросов, транзакций, аудит действий, аналитику использования и расходов.
- Содержит пользовательский Streamlit dashboard и мониторинг через Prometheus/Grafana.

![Streamlit home and models](images/04-streamlit-home-service-models.png)

## Пользовательский сценарий

1. Пользователь регистрируется через API или Streamlit dashboard.
2. При регистрации создаётся кошелёк и начисляются стартовые кредиты.
3. Пользователь выбирает модель и режим обработки.
4. API проверяет JWT, модель, цену и баланс.
5. Стоимость inference резервируется на балансе.
6. FastAPI создаёт `mood_analysis_request` со статусом `pending` и отправляет задачу в Celery.
7. Worker выполняет классификацию, сохраняет результат и фиксирует списание.
8. Пользователь смотрит результат, историю, аналитику и транзакции.

![Streamlit login success](images/05-streamlit-auth-login-success.png)

![Streamlit classify preview](images/06-streamlit-classify-preview.png)

![Async request created](images/07-streamlit-async-request-created.png)

## Архитектура

Проект разделён на слои, чтобы бизнес-логика не смешивалась с HTTP, БД и инфраструктурой.

| Слой | Где находится | Зона ответственности |
| --- | --- | --- |
| API | `src/app/api` | FastAPI routers, dependencies, HTTP-коды, маршруты `/api/v1` |
| Presentation | `src/app/presentation/schemas` | Pydantic-схемы запросов и ответов |
| Application | `src/app/application` | Use cases: auth, billing, classifications, analytics, model catalog |
| Domain | `src/app/domain` | Доменные сущности, правила биллинга, контракты классификаторов |
| Infrastructure | `src/app/infrastructure` | SQLAlchemy repositories, Celery tasks, Redis cache, ML plugins, metrics |
| Infra | `infra` | Docker Compose, Alembic migrations, Prometheus, Grafana |
| Scripts | `scripts` | Streamlit dashboard, smoke/acceptance/load сценарии |
| Tests | `tests` | Unit и integration тесты |

```mermaid
flowchart TB
    Client["Client / Streamlit"] --> API["FastAPI API"]
    API --> Auth["Auth use cases"]
    API --> Billing["Billing use cases"]
    API --> Classify["Classification use cases"]
    Classify --> Registry["Model registry"]
    Classify --> DB[("PostgreSQL")]
    Classify --> Redis[("Redis broker/cache")]
    Redis --> Worker["Celery worker"]
    Worker --> Registry
    Worker --> DB
    API --> Metrics["/metrics"]
    Metrics --> Prometheus["Prometheus"]
    Prometheus --> Grafana["Grafana"]
```

Основной поток одного inference:

```mermaid
sequenceDiagram
    participant U as User
    participant API as FastAPI
    participant DB as PostgreSQL
    participant R as Redis
    participant W as Celery Worker
    participant M as TextMoodClassifier

    U->>API: POST /api/v1/mood-analyses
    API->>DB: reserve credits + create pending request
    API->>R: enqueue classification.run
    API-->>U: request_id, status=pending
    W->>R: consume task
    W->>DB: mark processing
    W->>M: predict(text, model_code, mode)
    M-->>W: label, confidence, metadata
    W->>DB: save result + capture/refund credits
    U->>API: GET /api/v1/mood-analyses/{request_id}
    API-->>U: completed result
```

## ML-инференс

Модель подключается через `ModelRegistry` и контракт классификатора. Конфигурация лежит в
`infra/config/models.yml`: там задаются код модели, версия, task type, labels и цены режимов.
Сейчас подключён локальный `TextMoodClassifier` (`text_mood`, версия `0.2.0`) для устойчивой
демонстрации и тестов. Он выполняется внутри worker-процесса, а не проксирует запрос во внешний
LLM-сервис.

Выход модели сохраняет общий ML-контракт:

- `label` и `recommended_action` - маршрут обработки обращения;
- `confidence` и `risk_level` - уверенность и уровень риска;
- `raw_scores` - численные оценки;
- `metadata` - sentiment, emotion, urgency, toxicity, intent, queue, SLA hint и drivers.

Model catalog доступен через API и в Swagger.

![Model catalog JSON](images/03-api-model-catalog-json.png)

## API и Swagger

FastAPI публикует OpenAPI-документацию на `/docs`. Основные группы эндпоинтов:

- `identity` - регистрация, логин, профиль, refresh JWT;
- `model-catalog` - список доступных моделей и режимов;
- `mood-analyses` - preview, создание async-заявки, получение результата, история;
- `mood-analysis-batches` - batch-заявки до 100 текстов;
- `wallet` - баланс, транзакции, mock top-up, активация промокода, loyalty tier;
- `insights` - summary, usage, costs, model breakdown, label breakdown, mood trends;
- `admin` - пользователи, заявки, корректировка баланса, промокоды, пересчёт уровней.

![Mood analyses endpoints](images/02-swagger-mood-analyses-endpoints.png)

## Авторизация

Аутентификация реализована через JWT. Пароли хешируются, пользовательские операции защищены
`Authorization: Bearer <token>`, а административные маршруты дополнительно проверяют роль
пользователя. При регистрации создаются пользователь, баланс и стартовое начисление кредитов.

## Биллинг и внутренняя валюта

Биллинг - одна из центральных частей проекта. Баланс хранится в PostgreSQL в таблице
`wallet_balances`, а история операций - в `wallet_transactions`.

Реализованы:

- стартовые кредиты при регистрации;
- mock top-up для локальной демки без реального платёжного шлюза;
- атомарное резервирование кредитов перед постановкой задачи в очередь;
- capture после успешного inference;
- refund при ошибке worker-а или снижении стоимости;
- idempotency keys для защиты от повторного списания;
- проверка недостаточного баланса с HTTP `402`;
- промокоды с лимитом активаций и защитой от повторной активации одним пользователем;
- уровни лояльности `Bronze`, `Silver`, `Gold` со скидкой на inference;
- Celery Beat задача для периодического пересчёта loyalty tier по активности пользователя.

Кеширование тоже связано с биллингом: cache hit создаёт историю заявки и транзакцию, но списывает
уменьшенную стоимость (`CACHE_HIT_COST`, по умолчанию 1 кредит).

![Billing transactions](images/16-streamlit-billing-transactions.png)

## Streamlit dashboard

В проекте есть базовый пользовательский dashboard на Streamlit. Он работает поверх того же REST API,
поэтому демонстрирует реальный пользовательский путь: health/model catalog, регистрация и логин,
preview классификации, создание async-заявки, просмотр баланса, аналитики, истории запросов и
транзакций.

![Analytics summary](images/08-streamlit-analytics-summary.png)

![History and transactions](images/09-streamlit-history-transactions.png)

## Мониторинг

API отдаёт Prometheus-метрики на `/metrics`. В Docker Compose поднимаются Prometheus и Grafana,
а dashboard provisioning лежит в `infra/monitoring/grafana`.

Наблюдаются HTTP-запросы, статусы, latency, worker-задачи, cache hit/miss и persisted business
metrics. Это помогает показать не только функциональность API, но и эксплуатационную часть сервиса.

![Prometheus targets](images/10-prometheus-targets-up.png)

![Worker metrics](images/11-prometheus-worker-metrics.png)

![API metrics endpoint](images/12-api-prometheus-metrics-endpoint.png)

![Grafana login](images/13-grafana-login.png)

![Grafana dashboard](images/14-grafana-textmood-dashboard.png)

![Grafana panels](images/15-grafana-dashboard-panels.png)

## Инфраструктура

Полный локальный стек запускается через Docker Compose:

- `api` - FastAPI backend;
- `worker` - Celery worker для inference;
- `beat` - периодические maintenance-задачи;
- `postgres` - основная БД;
- `redis` - broker и cache;
- `streamlit` - пользовательский dashboard;
- `prometheus` - сбор метрик;
- `grafana` - визуализация метрик.

Контейнер API перед стартом применяет Alembic-миграции. Readiness endpoint `/ready` проверяет, что
схема БД уже мигрирована.

## Быстрый запуск

Локально без Docker:

```bash
uv sync
uv run alembic upgrade head
uv run fastapi dev src/app/main.py
```

Полный стек:

```bash
docker compose -f infra/compose/docker-compose.yml up --build
```

После запуска:

- API docs: <http://localhost:8000/docs>
- Health: <http://localhost:8000/health>
- Metrics: <http://localhost:8000/metrics>
- Streamlit: <http://localhost:8501>
- Prometheus: <http://localhost:9090>
- Grafana: <http://localhost:3000>

Для dev-режима с bind mounts:

```bash
docker compose \
  -f infra/compose/docker-compose.yml \
  -f infra/compose/docker-compose.dev.yml \
  up --build
```

## Мини-демо через curl

Регистрация:

```bash
curl -X POST http://localhost:8000/api/v1/identity/users \
  -H "Content-Type: application/json" \
  -d '{"email":"demo@example.com","password":"StrongPass123!"}'
```

Список моделей:

```bash
curl http://localhost:8000/api/v1/model-catalog
```

Синхронный preview без списания кредитов:

```bash
curl -X POST http://localhost:8000/api/v1/mood-analyses/preview \
  -H "Content-Type: application/json" \
  -d '{"model_code":"text_mood","mode":"standard","text":"Срочно верните деньги, поддержка не отвечает"}'
```

Async inference с JWT и биллингом:

```bash
export TOKEN="<access_token>"

curl -X POST http://localhost:8000/api/v1/mood-analyses \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model_code":"text_mood","mode":"standard","text":"Вы идиоты, ненавижу ваш сервис"}'
```

Acceptance scenario:

```bash
PYTHONPATH=src uv run python scripts/dev/acceptance_scenario.py
```

## Тесты и качество

В репозитории есть unit и integration тесты для API, auth, billing domain, repositories,
Celery-задач, model registry, cache, analytics, dashboard artifacts и Docker Compose artifacts.
Порог покрытия закреплён отдельной командой:

```bash
uv run pytest
uv run pytest --cov=app --cov-fail-under=70
uv run ruff check .
```

## Где смотреть код на защите

- Списание и возвраты кредитов:
  `src/app/infrastructure/db/repositories/billing_repository.py`
- Оркестрация создания inference-заявки:
  `src/app/application/classifications/use_cases.py`
- Celery worker:
  `src/app/infrastructure/tasks/classification_tasks.py`
- Периодические задачи промокодов, stale requests и loyalty tiers:
  `src/app/infrastructure/tasks/maintenance_tasks.py`
- Конфигурация Celery и расписания:
  `src/app/infrastructure/tasks/celery_app.py`
- FastAPI routers:
  `src/app/api/v1`
- SQLAlchemy модели:
  `src/app/infrastructure/db/models.py`
- Model registry и ML plugin:
  `src/app/infrastructure/ml`
- Streamlit dashboard:
  `scripts/dashboards/streamlit_dashboard.py`
- Docker Compose:
  `infra/compose/docker-compose.yml`
- Prometheus/Grafana:
  `infra/monitoring`

## Инженерные решения

Баланс хранится в БД, а не считается только по истории транзакций, потому что сервису нужно быстро
проверять возможность inference и атомарно резервировать кредиты. История транзакций при этом
сохраняется как audit trail.

Redis используется как broker/cache, но не как source of truth: заявки, результаты, балансы,
промокоды и уровни лояльности живут в PostgreSQL.

JWT выбран для stateless API-доступа: Streamlit, curl и любые внешние клиенты могут работать с
одинаковыми REST endpoints без серверных HTTP-сессий.

Очередь нужна даже для небольшой baseline-модели, потому что архитектура уже готова к более тяжёлому
classifier plugin: API не блокируется на inference, worker можно масштабировать отдельно, а ошибки
обрабатываются через статусы заявок и refund-логику.

Кеш включает версию модели в ключ, поэтому обновление модели автоматически отделяет старые результаты
от новых.
