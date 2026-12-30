PYTHON ?= python
NPM ?= npm

.PHONY: api-install api-test api-lint api-format api-typecheck api-check \
	client-install client-lint client-typecheck client-build client-e2e \
	client-e2e-install compose-config docker-up demo live-e2e

api-install:
	cd apps/api && $(PYTHON) -m pip install -e .[dev]

api-test:
	cd apps/api && $(PYTHON) -m pytest -q

api-lint:
	cd apps/api && $(PYTHON) -m ruff check app tests && $(PYTHON) -m ruff format --check app tests

api-format:
	cd apps/api && $(PYTHON) -m ruff format app tests

api-typecheck:
	cd apps/api && $(PYTHON) -m mypy app

api-check: api-lint api-typecheck api-test

client-install:
	cd apps/client && $(NPM) ci

client-lint:
	cd apps/client && $(NPM) run lint

client-typecheck:
	cd apps/client && $(NPM) run typecheck

client-build:
	cd apps/client && $(NPM) run build

client-e2e-install:
	cd apps/client && $(NPM) run test:e2e:install

client-e2e:
	cd apps/client && $(NPM) run test:e2e

compose-config:
	docker compose config -q

docker-up:
	docker compose up --build

demo:
	$(PYTHON) infra/scripts/demo.py

live-e2e:
	$(PYTHON) infra/scripts/run_live_e2e.py
