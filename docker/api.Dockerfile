# API and worker. Not built yet on the development computer, see ATLAS_KNOWN_LIMITATIONS.md.
FROM python:3.13-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv
# pg_dump and pg_restore for archives must not be older than the server (17), Debian 12 itself has 15.
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-common ca-certificates \
 && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
 && apt-get install -y --no-install-recommends postgresql-client-17 && rm -rf /var/lib/apt/lists/*
WORKDIR /app/backend
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH=/app/backend/.venv/bin:$PATH
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
COPY backend/ ./
RUN useradd --system --uid 10001 atlas && mkdir -p /app/storage /app/backups /app/backup-copy && chown atlas /app/storage /app/backups /app/backup-copy
USER atlas
EXPOSE 8010
CMD ["uvicorn", "atlas.main:app", "--host", "0.0.0.0", "--port", "8010", "--no-server-header", "--timeout-keep-alive", "75"]
