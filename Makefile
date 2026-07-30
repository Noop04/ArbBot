.DEFAULT_GOAL := help
SHELL := /bin/bash
export PATH := $(HOME)/.local/bin:$(PATH)

.PHONY: help setup venv build-rust test lint up down logs migrate seed run-ingest run-embed run-match run-detect backtest fmt clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

setup: venv build-rust ## Create venv, install deps, build the Rust extension

venv: ## Create the uv-managed virtualenv and install Python deps
	uv venv --python 3.12
	uv pip install -e ".[dev]"

build-rust: ## Build the Rust arb_core PyO3 extension into the venv
	cd rust/arb-core && uv run maturin develop --release

build-exec: ## Build the Rust execution-engine binary
	cd rust && cargo build --release -p execution-engine

test: ## Run Python + Rust tests
	uv run pytest -q
	cd rust && cargo test

lint: ## Lint Python
	uv run ruff check python

fmt: ## Format Python + Rust
	uv run ruff format python
	cd rust && cargo fmt

up: ## Start the full stack via docker-compose
	docker compose up -d --build

down: ## Stop the stack
	docker compose down

logs: ## Tail stack logs
	docker compose logs -f --tail=100

migrate: ## Apply DB migrations (idempotent)
	docker compose exec -T postgres psql -U arbbot -d arbbot -f /migrations/0001_init.sql || true

backtest: ## Run the backtest replay engine
	uv run python -m arbbot.backtest.replay

clean: ## Remove build artifacts
	rm -rf .venv rust/target python/**/__pycache__
