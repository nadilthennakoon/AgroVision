FROM ghcr.io/astral-sh/uv:0.13.1 AS uv
FROM python:3.11-slim

WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --extra cpu --no-install-project
COPY backend/app ./backend/app
COPY backend/migrations ./backend/migrations
COPY alembic.ini ./
RUN uv sync --locked --no-dev --extra cpu --no-editable
RUN mkdir /attachments && chown 10001:10001 /attachments
ENV PATH="/app/.venv/bin:$PATH" AGROVISION_RELEASE=/release
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
