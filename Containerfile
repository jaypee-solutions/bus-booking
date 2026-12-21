# syntax=docker/dockerfile:1
# check=error=true

####################################################################################################
#
# Multi-stage build for Python docker containers
#
# base
#   Python + uv pre-installed from official uv image
#
# build
#   Python-related artifacts are built (caches, venv)
#
# app-build
#   Final, uv tooling installed, current uv cache available. Used to _build_ Python projects and run
#   code checkers.
#
# app-run
#   Final, with venv where Python projects are installed and ready to run commands in CI.
####################################################################################################

# globally shared vars:
ARG VERSION=0.0.0
ARG HOME=/opt/python

# renovate: datasource=docker depName=ghcr.io/astral-sh/uv
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.14-python3.14-trixie-slim

FROM ${UV_IMAGE} AS base

# create non-root user:
RUN groupadd --gid 1000 appuser && \
    useradd --uid 1000 --gid appuser --create-home appuser

# configure Python:
ENV PYTHONFAULTHANDLER=1 \
    PYTHONHASHSEED=random

# configure uv and pyright:
ENV UV_CACHE_DIR=/var/cache/pyuv \
    PYRIGHT_PYTHON_IGNORE_WARNINGS=1

FROM base AS build

ARG VERSION
ARG HOME

WORKDIR /home/appuser/app
COPY backend/ .
RUN sed -i "s/^version = \"0.0.0\"/version = \"$VERSION\"/" pyproject.toml && \
    UV_PROJECT_ENVIRONMENT=$HOME uv sync --frozen --no-dev --no-editable

FROM build AS dev-cache

RUN uv sync --frozen

FROM base AS app-build

# Node used by Pyright requires libatomic on arm64.
# hadolint ignore=DL3008
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && \
    rm -rf /var/lib/apt/lists/*

COPY --from=dev-cache $UV_CACHE_DIR $UV_CACHE_DIR

# let appuser read/write the caches:
RUN chown -R appuser:appuser "$UV_CACHE_DIR"

# Use LTS instead of nodeenv's latest release, which can be a prerelease.
USER appuser
ENV PATH="/home/appuser/node/bin:$PATH"
RUN --mount=from=dev-cache,source=/home/appuser/app/.venv,target=/home/appuser/app/.venv \
    /home/appuser/app/.venv/bin/nodeenv --node=lts /home/appuser/node && \
    /home/appuser/app/.venv/bin/pyright --version

FROM docker.io/library/node:24-bookworm-slim AS frontend

WORKDIR /app
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN npm install --global "$(node -p 'require("./package.json").packageManager')" && \
    pnpm install --frozen-lockfile
COPY frontend/ .
RUN pnpm build

FROM base AS app-run

ARG HOME

COPY --from=build $HOME $HOME
COPY --from=frontend /app/dist /opt/frontend

# Let the non-root runtime use the installed environment and persistent volume.
RUN chmod -R a+rX $HOME && install -d -o appuser -g appuser /data

ENV RESOURCE_BOOKING_DATA_DIR=/data \
    RESOURCE_BOOKING_FRONTEND_DIR=/opt/frontend \
    RESOURCE_BOOKING_HOST=0.0.0.0
VOLUME ["/data"]
EXPOSE 8000
CMD ["/opt/python/bin/resource_booking"]

# Provide the installed command and environment to scripts.
ENV PATH="$HOME/bin:$PATH" \
    APP_VENV=$HOME

# switch to appuser for use by CI:
USER appuser

# point UV cache to the home directory of the appuser user to avoid permission issues for ops repo
# creation. The cache dir set during build stage is not allowed to be written by default.
ENV UV_CACHE_DIR=/home/appuser/.cache/uv
