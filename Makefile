# Developer entry points. CI calls these same targets, so `make check`
# passing locally means the CI quality gate will pass too. `make integration`
# and `make frontend-build` run locally only, to save GitHub Actions minutes.

PYTHON_PACKAGES := packages/railtwin-core simulation gateway raildbsetup raildatacollector
UV := UV_FROZEN=1 uv
# Tools for `make manifests`, run as pinned containers so no local install is needed.
KUSTOMIZE := registry.k8s.io/kustomize/kustomize:v5.8.3
KUBECONFORM := ghcr.io/yannh/kubeconform:v0.8.0
SHELLCHECK := koalaman/shellcheck:v0.12.0
ACTIONLINT := rhysd/actionlint:1.7.12

.DEFAULT_GOAL := help
.PHONY: help install sync lint format typecheck architecture test integration \
        manifests openapi frontend-types-check frontend-check frontend-build \
        check check-all up down logs seed clean

help: ## List the targets
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

install: sync ## Create .venv with every workspace package, install frontend deps and git hooks
	cd frontend && npm ci
	$(UV) run pre-commit install

sync: ## Install every workspace package into .venv from uv.lock
	$(UV) sync --all-packages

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

integration: ## Full load into a throwaway PostGIS, then the suites with integration coverage gates
	./scripts/integration.sh

manifests: ## Validate k8s/ (kustomize + kubeconform), shell scripts and workflows (Docker)
	docker run --rm -v "$(CURDIR)/k8s:/k8s:ro" $(KUSTOMIZE) build /k8s \
		| docker run --rm -i $(KUBECONFORM) -strict -summary -ignore-missing-schemas \
			-kubernetes-version 1.37.0 -
	@# The timetable updater is applied on its own (k8s/timetable-updater/apply.sh).
	docker run --rm -v "$(CURDIR)/k8s/timetable-updater:/m:ro" $(KUBECONFORM) -strict -summary \
		-ignore-missing-schemas -kubernetes-version 1.37.0 /m/cronjob.yaml /m/rbac.yaml /m/networkpolicy.yaml
	@# So is the release workflow's deploy identity (k8s/ci).
	docker run --rm -v "$(CURDIR)/k8s/ci:/m:ro" $(KUBECONFORM) -strict -summary \
		-ignore-missing-schemas -kubernetes-version 1.37.0 /m/github-deployer.yaml
	docker run --rm -v "$(CURDIR):/mnt:ro" -w /mnt $(SHELLCHECK) deploy.sh scripts/*.sh k8s/*/*.sh
	docker run --rm -v "$(CURDIR):/repo:ro" -w /repo $(ACTIONLINT)

openapi: ## Regenerate docs/api/*.openapi.json and the frontend's generated types
	$(UV) run python scripts/export_openapi.py
	cd frontend && npm run generate:types

frontend-types-check: ## Generated API types match docs/api (new files count as drift too)
	cd frontend && npm run generate:types
	@drift="$$(git status --porcelain -- frontend/src/types/generated)"; \
	if [ -n "$$drift" ]; then \
		echo "Generated types are stale; run 'make openapi' and commit:"; echo "$$drift"; \
		git diff -- frontend/src/types/generated; exit 1; fi

frontend-check: ## Frontend lint, format, types, and tests with coverage gates
	cd frontend && npm run lint && npm run format:check && npm run type-check && npm run test:coverage

frontend-build: ## Production build of the frontend (release.yml builds it inside the image)
	cd frontend && NEXT_TELEMETRY_DISABLED=1 npm run build

check: lint typecheck architecture test manifests frontend-types-check frontend-check ## The CI gate

check-all: check integration frontend-build ## Everything, before a pull request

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
