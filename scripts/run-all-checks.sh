#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../backend"
uv sync --locked
uv run ruff format
uv run ruff check --fix
uv run pytest --cov --cov-report=term-missing --cov-report=xml:coverage.xml
uv run pyright --warnings
