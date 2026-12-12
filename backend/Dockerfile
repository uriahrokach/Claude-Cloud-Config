FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS build
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
COPY backend/pyproject.toml backend/pyproject.toml
COPY ccfg/pyproject.toml ccfg/pyproject.toml
RUN uv sync --frozen --no-dev --package config-api --no-install-workspace
COPY backend backend
RUN uv sync --frozen --no-dev --package config-api --no-editable

FROM python:3.12-slim-bookworm
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY schemas /app/schemas
COPY deploy/org-policy.seed.json /app/deploy/org-policy.seed.json
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER nobody
EXPOSE 8000
CMD ["uvicorn", "config_api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
