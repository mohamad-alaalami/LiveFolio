PYTHON ?= python3.12
API_PYTHON := .venv/bin/python

.PHONY: setup dev-web dev-api dev-preview test build docker-build docker-run docker-build-preview docker-run-preview db-migrate test-db

setup:
	npm ci
	$(PYTHON) -m venv .venv
	$(API_PYTHON) -m pip install -r apps/api/requirements-dev.txt
	$(API_PYTHON) -m pip install -r apps/preview/requirements-dev.txt

dev-web:
	npm run dev:web

dev-api:
	$(API_PYTHON) -m uvicorn --app-dir apps/api main:app --reload --reload-dir apps/api --port 8000

dev-preview:
	PYTHONPATH=apps/preview $(API_PYTHON) -m uvicorn livefolio_preview.api:app --reload --reload-dir apps/preview --port 8080

test:
	npm test
	node --test apps/demo-video/*.test.mjs
	cd apps/api && ../../$(API_PYTHON) -m pytest
	PYTHONPATH=apps/preview $(API_PYTHON) -m pytest apps/preview/tests
	$(API_PYTHON) -m unittest discover -s infrastructure/platform/tests -q
	$(API_PYTHON) infrastructure/platform/tests/check_env_manifest.py

build:
	npm run build

docker-build:
	docker build -t livefolio-api:local apps/api

docker-run:
	docker run --rm -p 127.0.0.1:8000:8000 livefolio-api:local

docker-build-preview:
	docker build -t livefolio-preview:local apps/preview

docker-run-preview:
	docker run --rm -p 127.0.0.1:8080:8080 livefolio-preview:local

db-migrate:
	cd apps/api && ../../$(API_PYTHON) -m alembic upgrade head

test-db:
	test -n "$$TEST_DATABASE_URL" || { echo "Set TEST_DATABASE_URL to a test PostgreSQL database."; exit 1; }
	cd apps/api && ../../$(API_PYTHON) -m pytest tests/test_database.py
