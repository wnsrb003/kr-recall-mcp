.PHONY: help dev install test lint format run local smoke docker clean

help:
	@echo "make dev      create .venv and install all dependencies"
	@echo "make install  production dependencies only"
	@echo "make test     run the test suite (offline fixtures)"
	@echo "make lint     ruff check"
	@echo "make format   ruff format + fix"
	@echo "make run      start the MCP server on \$${PORT:-8080}"
	@echo "make local    run over stdio for a local MCP client"
	@echo "make smoke    live smoke test (demo mode without keys)"
	@echo "make clean    remove build artifacts"

dev:
	uv venv --python 3.12
	uv sync

install:
	uv sync --frozen --no-dev

test:
	uv run pytest -q

lint:
	uv run ruff check src tests

format:
	uv run ruff format src tests
	uv run ruff check --fix src tests

run:
	uv run python -m kr_recall_mcp.server

local:
	KRMCP_TRANSPORT=stdio uv run python -m kr_recall_mcp.server

smoke:
	uv run python scripts/smoke_live.py

docker:
	docker build -t kr-recall-mcp:0.1.0 .

clean:
	rm -rf .venv .ruff_cache .pytest_cache __pycache__ src/**/__pycache__ tests/__pycache__
