.PHONY: setup up down reset test lint api-dev eval openapi seed logs

setup:
	cd apps/api && uv sync --extra dev

up:
	docker compose up -d --build

down:
	docker compose down

reset:
	docker compose down -v
	docker compose up -d --build

logs:
	docker compose logs -f

test:
	cd apps/api && uv run pytest -v

lint:
	cd apps/api && uv run ruff check .

api-dev:
	cd apps/api && uv run uvicorn flagtrace_api.main:app --reload --port 8080

eval:
	cd apps/api && uv run python -m flagtrace_api.simulator.cli --aa 200 --fault 100

openapi:
	cd apps/api && uv run python -c "import json; from pathlib import Path; from flagtrace_api.main import create_app; spec = create_app(use_lifespan=False).openapi(); Path('../../docs/openapi.json').write_text(json.dumps(spec, indent=2) + '\n'); print('Wrote docs/openapi.json with', len(spec['paths']), 'paths')"

seed:
	cd apps/api && uv run python ../../scripts/seed_demo.py
