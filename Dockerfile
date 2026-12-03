FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Security: run as a non-root user
RUN groupadd -r appuser && useradd -r -g appuser appuser

WORKDIR /app

# Install dependencies first (layer-cached)
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Put the virtualenv on PATH
ENV PATH="/app/.venv/bin:$PATH"

# Copy application source and install the local package
COPY src/ ./src/
COPY alembic.ini ./
COPY alembic/ ./alembic/
RUN uv sync --frozen --no-dev

# Switch to non-root
USER appuser

EXPOSE 8487

# Run with uvicorn; host/port come from environment variables via Settings
CMD ["python", "-m", "uvicorn", "message487.main:app", "--host", "0.0.0.0", "--port", "8487"]
