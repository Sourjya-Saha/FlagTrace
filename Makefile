.PHONY: setup up down reset demo test lint api-dev eval openapi seed logs

setup:
	cd apps/api && uv sync --extra dev
	cd sdk/python && uv sync --extra dev
	cd apps/shopkart && uv sync --extra dev
	cd apps/annotator && uv sync --extra dev
	cd apps/bot && uv sync --extra dev
	cd apps/scenarios/cli && uv sync --extra dev
	cd apps/ui && pnpm install

up:
	docker compose up -d --build

down:
	docker compose down

reset:
	docker compose down -v
	docker compose up -d --build

demo:
	python scripts/bootstrap_flagsmith.py
	docker compose up -d --build shopkart loadgen ui annotator bot grafana
	cd apps/api && uv run python ../../scripts/seed_demo.py

logs:
	docker compose logs -f

test:
	cd apps/api && uv run pytest -v
	cd sdk/python && uv run pytest -v
	cd apps/shopkart && uv run pytest -v
	cd apps/annotator && uv run pytest -v
	cd apps/bot && uv run pytest -v
	cd apps/scenarios/cli && uv run pytest -v
	cd apps/ui && pnpm test

lint:
	cd apps/api && uv run ruff check .
	cd sdk/python && uv run ruff check .
	cd apps/shopkart && uv run ruff check .
	cd apps/annotator && uv run ruff check .
	cd apps/bot && uv run ruff check .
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
