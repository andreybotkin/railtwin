# Developer entry points. Every target mirrors a CI step, so `make check`
# passing locally means the CI quality gate will pass too.

PYTHON_PACKAGES := packages/railtwin-core simulation gateway raildbsetup raildatacollector
UV := UV_FROZEN=1 uv

.DEFAULT_GOAL := help
.PHONY: help install lint format typecheck architecture test test-integration \
        openapi frontend-check check up down logs seed clean

help: ## List the targets
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

install: ## Create .venv with every workspace package, install frontend deps and git hooks
	$(UV) sync --all-packages
	cd frontend && npm ci
	$(UV) run pre-commit install

lint: ## Ruff lint and format check (whole repository), OpenAPI drift check
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run python scripts/export_openapi.py --check

format: ## Apply ruff fixes and formatting, prettier for the frontend
	$(UV) run ruff check --fix .
	$(UV) run ruff format .
	cd frontend && npm run format

typecheck: ## mypy --strict for every Python package
	cd packages/railtwin-core && $(UV) run mypy src
	@for pkg in simulation gateway raildbsetup raildatacollector; do \
		echo "mypy $$pkg"; (cd $$pkg && $(UV) run mypy app) || exit 1; done

architecture: ## import-linter layer contracts
	cd simulation && $(UV) run lint-imports
	cd raildbsetup && $(UV) run lint-imports

test: ## Unit tests with coverage gates for every Python package
	@for pkg in $(PYTHON_PACKAGES); do \
		echo "pytest $$pkg"; (cd $$pkg && $(UV) run pytest -q --cov) || exit 1; done

test-integration: ## Migrate, seed and query a real PostGIS (needs DATABASE_URL, REDIS_URL)
	cd raildbsetup && $(UV) run python -m app migrate && $(UV) run python -m app check
	cd raildbsetup && $(UV) run python -m app all
	cd simulation && $(UV) run pytest -m integration

openapi: ## Regenerate docs/api/*.openapi.json and the frontend's generated types
	$(UV) run python scripts/export_openapi.py
	cd frontend && npm run generate:types

frontend-check: ## Frontend lint, format, types, tests and production build
	cd frontend && npm run lint && npm run format:check && npm run type-check && npm test && npm run build

check: lint typecheck architecture test frontend-check ## Everything CI runs except integration

up: ## Build and start the whole stack (http://localhost:3000)
	docker compose up --build --detach

down: ## Stop the stack (keeps the database volume)
	docker compose down

logs: ## Follow the logs of every service
	docker compose logs --follow --tail=100

seed: ## Re-run the reference-data job against the compose database
	docker compose run --rm raildbsetup python -m app all --force

clean: ## Remove caches and build output
	find . -type d \( -name __pycache__ -o -name .pytest_cache -o -name .mypy_cache -o -name .ruff_cache \) \
		-not -path './frontend/node_modules/*' -prune -exec rm -rf {} +
	rm -rf .coverage .coverage.* coverage.xml htmlcov frontend/.next frontend/coverage
