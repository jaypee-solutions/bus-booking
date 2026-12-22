# Use the version in frontend/package.json without requiring a global pnpm install.
pnpm := "npx --yes \"$(node -p \"require('./package.json').packageManager\")\""

# List available commands.
default:
    @just --list

[private]
_install:
    cd frontend && {{pnpm}} install --frozen-lockfile

[private]
_chromium: _install
    cd frontend && {{pnpm}} exec playwright install chromium --only-shell

# Build the React client.
build: _install
    cd frontend && {{pnpm}} build

# Start a disposable installation with simulated Pocket ID.
dev: build
    @echo 'Open https://127.0.0.1:8412 and sign in as operators. Ctrl-C discards the database.'
    uv run --locked --directory backend python -m scripts.identity_server

# Run backend, component and browser tests without a container.
test: test-backend test-frontend test-browser

# Include the packaged application smoke test.
test-all: test smoke

# Run pytest with branch coverage.
test-backend:
    uv run --locked --directory backend pytest --cov

# Run Vitest with coverage.
test-frontend: _install
    cd frontend && {{pnpm}} test

# Run Playwright with its own simulator. Stop just dev first.
test-browser: build _chromium
    cd frontend && {{pnpm}} test:identity

# Build and smoke-test the runtime image. Use `just smoke docker` for Docker.
smoke $engine='podman': _chromium
    #!/usr/bin/env bash
    set -euo pipefail
    image=resource-booking:smoke
    "$engine" build -f Containerfile --target app-run -t "$image" .
    container=$("$engine" run -d -p 127.0.0.1::8000 "$image")
    trap '"$engine" rm -fv "$container" >/dev/null' EXIT
    "$engine" exec "$container" sh -c 'test "$(id -u)" != 0 && ! command -v node'
    export BASE_URL="http://$("$engine" port "$container" 8000/tcp)"
    curl --retry 6 --retry-all-errors --fail "$BASE_URL/healthz"
    cd frontend
    {{pnpm}} smoke
