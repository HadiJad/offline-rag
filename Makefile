# Local life cycle targets.  Run `make` (or `make help`) for the summary.
SHELL := /bin/bash
PY := .venv/bin/python
MANAGE := $(PY) manage.py
.DEFAULT_GOAL := help
.PHONY: help install setup start stop restart update uninstall models run test lint check eval migrate bundle clean

help: ## Show available targets
	@printf 'Offline RAG — available targets:\n\n'
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z_-]+:.*## / {printf "  %-10s %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@printf '\nFirst run: make install (or sudo make install-lan) && make start\n'

install: ## Install/reinstall: fresh .venv, deps, .env, migrate, admin, service
	./scripts/install.sh

install-lan: ## Install bound to 0.0.0.0 for LAN/VPS access
	./scripts/install.sh --lan

setup: ## Create .venv, install dev dependencies, write .env, migrate
	./scripts/setup.sh --dev

start: ## Start the systemd service or a background supervisor
	./scripts/start.sh --background

restart: ## Restart the service or local supervisor
	./scripts/restart.sh

update: ## Pull, reinstall dependencies and restart
	./scripts/update.sh

uninstall: ## Stop and delete the project, data and systemd service
	./scripts/uninstall.sh

models: ## Download and checksum-verify the configured models (needs network)
	./scripts/download_models.sh

run: ## Start gunicorn + ingestion worker in the foreground
	./scripts/run.sh

stop: ## Stop the supervisor, web server and worker
	./scripts/stop.sh

test: ## Run the full pytest suite
	$(PY) -m pytest -q

lint: ## Run ruff over the repository
	$(PY) -m ruff check .

check: ## Run Django system checks and verify migrations are complete
	$(MANAGE) check
	$(MANAGE) makemigrations --check --dry-run

eval: ## Run the offline evaluation baseline gate (model-free)
	$(PY) scripts/eval.py --check

migrate: ## Apply database migrations
	$(MANAGE) migrate

bundle: ## Build the air-gapped bundle under dist/
	./scripts/build_offline_bundle.sh

clean: ## Remove caches, collected static files and the bundle (keeps data/models)
	rm -rf .pytest_cache .ruff_cache staticfiles dist
	find . -path ./.venv -prune -o -name '__pycache__' -type d -print0 | xargs -0 rm -rf
