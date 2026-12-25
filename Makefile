# Twiggy Genie — common tasks
PY ?= python3
VENV ?= .venv
BIN = $(VENV)/bin

.PHONY: help install install-frontend seed api mcp web test eval mcp-test migrate docker clean

help:
	@echo "make install          create venv + install backend deps"
	@echo "make install-frontend install frontend deps"
	@echo "make seed             import the official dataset (idempotent)"
	@echo "make api              run the FastAPI backend on :8000"
	@echo "make mcp              run the MCP server on :8001/mcp"
	@echo "make web              run the Next.js frontend on :3000"
	@echo "make test             run the pytest suite"
	@echo "make eval             run the 40-intent + adversarial evaluation"
	@echo "make mcp-test         drive all 8 MCP tools with a real MCP client"
	@echo "make migrate          apply Alembic migrations"
	@echo "make docker           docker compose up --build"

install:
	$(PY) -m venv $(VENV)
	PIP_USER=0 $(BIN)/pip install -q --upgrade pip
	PIP_USER=0 $(BIN)/pip install -q -r backend/requirements-dev.txt

install-frontend:
	cd frontend && npm install

seed:
	cd backend && ../$(BIN)/python -m app.seed.importer --dataset-dir ../dataset

api:
	cd backend && ../$(BIN)/uvicorn app.main:app --reload --port 8000

mcp:
	cd backend && ../$(BIN)/python -m app.mcp_server.server

web:
	cd frontend && npm run dev

test:
	cd backend && ../$(BIN)/python -m pytest tests -q

eval:
	cd backend && ../$(BIN)/python ../eval/run_eval.py --intents 40

mcp-test:
	$(BIN)/python scripts/mcp_smoke_test.py

migrate:
	cd backend && ../$(BIN)/alembic upgrade head

docker:
	docker compose up --build

clean:
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
	rm -rf .pytest_cache backend/.pytest_cache frontend/.next
