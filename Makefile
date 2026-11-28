.PHONY: setup up down reset demo test lint api-dev eval openapi seed logs

setup:
	cd apps/api && uv sync --extra dev
	cd sdk/python && uv sync --extra dev
	cd apps/checkout-service/backend && uv sync --extra dev
	cd apps/annotator && uv sync --extra dev
	cd apps/bot && uv sync --extra dev
	cd apps/agent && uv sync --extra dev
	cd apps/scenarios/cli && uv sync --extra dev
	cd apps/ui && pnpm install
	cd apps/checkout-service/frontend && npm install --no-audit --no-fund

up:
	docker compose up -d --build

down:
	docker compose down

reset:
	docker compose down -v
	docker compose up -d --build

demo:
	cd apps/api && uv run python ../../scripts/bootstrap_flagsmith.py
	docker compose up -d --build checkout-backend checkout-frontend loadgen ui annotator bot agent flagtrace-api grafana

logs:
	docker compose logs -f

test:
	cd apps/api && uv run pytest -v
	cd sdk/python && uv run pytest -v
	cd apps/checkout-service/backend && uv run pytest -v
	cd apps/annotator && uv run pytest -v
	cd apps/bot && uv run pytest -v
	cd apps/agent && uv run pytest -v
	cd apps/scenarios/cli && uv run pytest -v
	cd apps/ui && pnpm test

lint:
	cd apps/api && uv run ruff check .
	cd sdk/python && uv run ruff check .
	cd apps/checkout-service/backend && uv run ruff check .
	cd apps/annotator && uv run ruff check .
	cd apps/bot && uv run ruff check .
	cd apps/agent && uv run ruff check .
	cd apps/scenarios/cli && uv run ruff check .
	cd apps/ui && pnpm typecheck

api-dev:
	cd apps/api && uv run uvicorn flagtrace_api.main:app --reload --port 8080

eval:
	cd apps/api && uv run python -m flagtrace_api.simulator.cli --aa 200 --fault 100

openapi:
	cd apps/api && uv run python -c "import json; from pathlib import Path; from flagtrace_api.main import create_app; spec = create_app(use_lifespan=False).openapi(); Path('../../docs/openapi.json').write_text(json.dumps(spec, indent=2) + '\n'); print('Wrote docs/openapi.json with', len(spec['paths']), 'paths')"

seed:
	cd apps/api && uv run python ../../scripts/seed_demo.py
