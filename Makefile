.PHONY: setup ingest refresh export serve migrate api backfill test lint up down

setup:
	uv sync

ingest:
	uv run python -m ingest.run

refresh:
	uv run python -m refresh.expiry

export:
	uv run python -m ingest.export --out public

serve: export
	uv run python -m http.server 8787 --bind 127.0.0.1 --directory public

migrate:
	uv run python -m db.migrate

api:
	uv run python -m api.server --port 8000

backfill:
	uv run python -m ingest.backfill

test:
	uv run pytest

lint:
	uv run ruff check .

up:
	docker compose up -d --build

down:
	docker compose down
