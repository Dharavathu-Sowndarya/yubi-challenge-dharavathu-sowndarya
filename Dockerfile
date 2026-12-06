# Reproducible container: pinned base image tag + exactly pinned dependencies.
FROM python:3.12.7-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=0 \
    PYTHONPATH=/app/src \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-deps -r requirements.txt

COPY pyproject.toml ./
COPY src ./src
COPY tests ./tests
COPY data ./data
COPY scripts ./scripts

RUN useradd --create-home auditor && chown -R auditor /app
USER auditor

# Default: run the test suite (invariants included), then the full end-to-end pipeline.
CMD ["sh", "scripts/entrypoint.sh"]
