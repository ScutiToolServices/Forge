# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"
WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache --no-install-project --extra service
COPY src ./src
RUN uv sync --frozen --no-dev --no-cache --no-editable --extra service
COPY web ./web

# Runs as root only because it needs the Docker socket mounted from the host.
EXPOSE 29409 29410
CMD ["python", "-m", "scuti_forge.service.run"]
