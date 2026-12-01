# Multi-stage production Dockerfile for Boomerang FastAPI & Background Workers
# Works on both linux/arm64 (Oracle Cloud Ampere A1) and linux/amd64.

FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install -r requirements.txt


FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    curl \
    tini \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 boomerang \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin boomerang

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY --chown=boomerang:boomerang app/ ./app/
COPY --chown=boomerang:boomerang alembic/ ./alembic/
COPY --chown=boomerang:boomerang alembic.ini ./alembic.ini
COPY --chown=boomerang:boomerang scripts/ ./scripts/

USER boomerang

EXPOSE 8000

STOPSIGNAL SIGTERM

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--proxy-headers"]
