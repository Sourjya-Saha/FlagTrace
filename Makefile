.PHONY: setup up down reset test lint api-dev eval

setup:
	cd apps/api && uv sync --extra dev

up:
	docker compose up -d --build

down:
	docker compose down

reset:
	docker compose down -v
	docker compose up -d --build

test:
	cd apps/api && uv run pytest -v

lint:
	cd apps/api && uv run ruff check .

api-dev:
	cd apps/api && uv run uvicorn flagtrace_api.main:app --reload --port 8080

eval:
	cd apps/api && uv run python -m flagtrace_api.simulator.cli --aa 200 --fault 100
