# SP-29 GitHub Analyzer
#
# Every target loads .env if it exists, so there is one place a developer sets
# DATABASE_URL and everything -- API, migrations, tests -- agrees on it.
#
# There is no Docker here on purpose. The application depends on a DATABASE_URL
# and nothing else; how Postgres gets there is documented per platform in the
# README. CI supplies its own via a service container.

SHELL := /bin/bash
.DEFAULT_GOAL := help

# Every recipe that needs configuration sources .env itself. Recipes cd into
# api/ or web/ explicitly rather than through a variable: a `cd` hidden behind a
# macro is a `cd` someone will accidentally write twice in one chain.
ENV := set -a; if [ -f .env ]; then . ./.env; fi; set +a;

.PHONY: help setup env db-create migrate migrate-down revision dev dev-api dev-web \
        test test-api test-web lint lint-api lint-web fmt check clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

env: ## Create .env from .env.example if it does not exist
	@if [ ! -f .env ]; then cp .env.example .env; echo "created .env — edit DATABASE_URL to match your Postgres"; \
	else echo ".env already exists — leaving it alone"; fi

setup: env ## Install API and web dependencies
	cd api && uv sync --all-groups
	cd web && pnpm install
	@echo
	@echo "Next: make db-create && make migrate && make dev"

db-create: ## Create the dev and test databases if they are missing
	@$(ENV) for db in sp29_dev sp29_test; do \
		if psql -d postgres -tAc "select 1 from pg_database where datname='$$db'" | grep -q 1; then \
			echo "$$db exists"; \
		else \
			createdb "$$db" && echo "$$db created"; \
		fi; \
	done

migrate: ## Apply migrations up to head
	@$(ENV) cd api && uv run alembic upgrade head

migrate-down: ## Roll back one migration
	@$(ENV) cd api && uv run alembic downgrade -1

revision: ## Autogenerate a migration: make revision m="add pull requests"
	@if [ -z "$(m)" ]; then echo 'usage: make revision m="what it does"'; exit 1; fi
	@$(ENV) cd api && uv run alembic revision --autogenerate -m "$(m)"

dev: ## Run the API and the web dev server together
	@$(ENV) trap 'kill 0' EXIT INT TERM; \
		( cd api && uv run uvicorn app.main:create_app --factory --reload --port 8000 ) & \
		( cd web && pnpm dev ) & \
		wait

dev-api: ## Run only the API
	@$(ENV) cd api && uv run uvicorn app.main:create_app --factory --reload --port 8000

dev-web: ## Run only the web dev server
	@cd web && pnpm dev

test: test-api test-web ## Run every test

test-api: ## Run API tests (requires Postgres)
	# PYTHONDONTWRITEBYTECODE, because the sabotage checks in docs/test-plan.md
	# restore a file by copying it back. If the sabotaged and restored versions
	# happen to be the same size and land in the same filesystem second, Python
	# considers the cached .pyc still valid and keeps running the sabotaged code
	# -- which silently turns a verification step into a lie.
	@$(ENV) cd api && PYTHONDONTWRITEBYTECODE=1 uv run pytest -q

test-web: ## Run web tests
	@cd web && pnpm test

lint: lint-api lint-web ## Lint and typecheck everything

lint-api:
	@cd api && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests

lint-web:
	@cd web && pnpm lint && pnpm typecheck && pnpm format:check

fmt: ## Autoformat everything
	@cd api && uv run ruff format . && uv run ruff check --fix .
	@cd web && pnpm exec prettier --write .

check: lint test ## What CI runs

clean: ## Remove build artefacts and caches
	rm -rf api/.venv api/.pytest_cache api/.mypy_cache api/.ruff_cache
	rm -rf web/node_modules web/dist web/coverage
	find . -name '__pycache__' -type d -prune -exec rm -rf {} +
