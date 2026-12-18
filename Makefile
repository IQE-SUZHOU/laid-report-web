.PHONY: install dev css css-watch vendor migrate revision seed-mock test

install:
	uv sync
	npm ci
	$(MAKE) vendor
	$(MAKE) css

dev:
	uv run uvicorn app.main:app --reload --port 8000

css:
	npm run css

css-watch:
	npm run css:watch

vendor:
	npm run vendor

migrate:
	uv run alembic upgrade head

revision:
	uv run alembic revision --autogenerate -m "$(m)"

seed-mock:
	uv run alembic upgrade head
	uv run python -m scripts.seed_mock

test:
	uv run pytest -q
