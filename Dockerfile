# The dashboard is built here; none of the Node tools end up in the final image.
FROM node:24-slim AS dashboard
WORKDIR /srv/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
RUN npm run build

FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.13.4 /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PATH="/srv/.venv/bin:$PATH"
WORKDIR /srv

# Dependencies and the browser come first so code edits do not re-download them.
COPY pyproject.toml uv.lock ./
# libatomic1: needed by the Node runtime inside Playwright, missing from the slim image.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
 && uv sync --frozen --no-dev --no-cache \
 && playwright install --with-deps --only-shell chromium \
 && rm -rf /var/lib/apt/lists/*

COPY app ./app
COPY --from=dashboard /srv/app/web ./app/web
RUN useradd --create-home --uid 10001 runner
USER runner
ENTRYPOINT ["python", "-m", "app.cli"]
