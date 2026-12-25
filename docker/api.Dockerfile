# API and worker. Not built yet on the development computer, see ATLAS_KNOWN_LIMITATIONS.md.
FROM python:3.13-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv
WORKDIR /app/backend
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH=/app/backend/.venv/bin:$PATH
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
COPY backend/ ./
RUN useradd --system --uid 10001 atlas && mkdir -p /app/storage && chown atlas /app/storage
USER atlas
EXPOSE 8010
CMD ["uvicorn", "atlas.main:app", "--host", "0.0.0.0", "--port", "8010", "--no-server-header"]
