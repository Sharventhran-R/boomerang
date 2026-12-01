# Boomerang Deployment Readiness & Operations Guide (Milestone 5)

This document captures verified infrastructure compatibility, shared VM capacity budgeting, monitoring/alert separation, secrets management, and backup/disaster-recovery procedures prior to first production deployment.

---

## 1. Managed Service & Host Compatibility Matrix

Verified against Boomerang's concrete runtime dependencies (`PostgreSQL 16 / PostGIS 3.4`, `SQLAlchemy 2 + asyncpg`, `aioredis`, `aioboto3`, `apache/kafka:3.8.0`, `firebase-admin`, `Flutter Web`):

| Component | Candidate Provider | Free-Tier Quotas & Hard Constraints (2026 Verified) | Codebase Compatibility & Required Config | Caveats / Risks |
| :--- | :--- | :--- | :--- | :--- |
| **Shared Compute + Kafka** | **Oracle Cloud Always Free Ampere A1** | **2 OCPUs, 12 GB RAM** (`arm64` / `aarch64`), 200 GB block storage pool, 10 TB egress/mo. | `Dockerfile` uses multi-stage `python:3.12-slim` (ARM64 compatible); `apache/kafka:3.8.0` runs multi-arch ARM64 KRaft with internal listener `kafka:29092`. | Regional Always Free A1 capacity shortages can delay provisioning; Kafka heap & disk retention MUST stay bounded (`mem_limit`, `KAFKA_LOG_RETENTION_BYTES`). |
| **PostgreSQL + PostGIS** | **Supabase Free Tier** | **500 MB DB**, 5 GB egress/mo, **pauses after 7 days complete inactivity**, max 2 active free projects. Nano limits: `max_connections=60` (direct/Session), Supavisor `max_clients=200`. | PostGIS extension supported (`CREATE EXTENSION postgis;`). **Direct port 5432 is IPv6-only**; use **Supavisor Pooler** (`*.pooler.supabase.com`) for free IPv4 access. Requires `DB_SSL_MODE=require`. If using Supavisor Transaction Mode (`port 6543`), MUST set `DB_STATEMENT_CACHE_SIZE=0` for `asyncpg`. | Across 6 Python processes (2 Uvicorn API workers @ `5+5` each + `outbox 1+2` + `matching 2+2` + `notification 2+2` + `push 1+2`), steady-state is **16 connections** and hard maximum is **34 connections**, leaving headroom inside Supabase's 60 `max_connections` ceiling in Session Mode. |
| **Redis** | **Upstash Free Tier** | **250 MB storage**, **500,000 commands/month**, 10 GB bandwidth/mo, 10,000 ops/s max. | Supports TLS (`REDIS_SSL=true` -> `rediss://`) and atomic Lua scripts (`EVAL` / `EVALSHA`). | **Billing caveat**: `rate_limiter.py` Lua script executes 1 `EVALSHA` + up to 4 internal Redis calls = **~5 counted commands per API rate-limit check** (~100k rate-limited checks/month on free tier). Exceeding 500k commands causes fail-closed `503` on auth/write paths unless Redis quota resets or plan upgrades. |
| **Object Storage** | **Cloudflare R2** | **10 GB-month**, **1M Class A ops** (writes/lists), **10M Class B ops** (reads), **$0 egress**. | Uses S3v4 API via `aioboto3` (`app/services/storage.py`); set `S3_REGION_NAME=auto` and endpoint `https://<account_id>.r2.cloudflarestorage.com`. | Least-privilege API token scoped strictly to single production bucket; requires credit card on file for account verification even at $0 free usage. |
| **Web Hosting** | **Cloudflare Pages** | **Unlimited static bandwidth/requests**, 500 builds/mo, 20k files/deploy, **25 MiB max single asset**. | Hosts `flutter build web --release` static artifacts cleanly. | Keep total single WASM/JS bundle under 25 MiB. Dynamic API stays on Oracle VM + Caddy HTTPS (`--dart-define=API_BASE_URL`). |
| **Push Notifications** | **Firebase Cloud Messaging (Spark)** | **Free unlimited messaging** via FCM HTTP v1 (`firebase-admin>=6.2.0`). | Uses read-only mounted service account JSON (`FIREBASE_CREDENTIALS_PATH=/run/secrets/firebase-adminsdk.json`) and optional `FIREBASE_VAPID_PUBLIC_KEY`. | Service-account JSON must never be baked into Docker images or committed to Git. |

---

## 2. Shared VM Resource & Disk Capacity Budget (2 OCPUs / 12 GB RAM)

All core runtime containers are defined in `deploy/docker-compose.prod.yml` with explicit limits and restart policies:

| Service / Overhead | Steady-State RAM (Est.) | Container `mem_limit` | CPU Limit | Disk Growth Control |
| :--- | :---: | :---: | :---: | :--- |
| Linux OS + Docker + SSH | ~700 MiB | — | ~0.15 OCPU | Logrotate on `/var/log` + Docker `json-file` driver caps |
| `kafka` (3.8.0 KRaft, 3 partitions) | ~750 MiB | `1280 MiB` | `0.75` | `KAFKA_HEAP_OPTS=-Xms384m -Xmx512m`; `KAFKA_LOG_RETENTION_HOURS=72`, `KAFKA_LOG_RETENTION_BYTES=1073741824` (~3.2 GiB max) |
| `api` (`uvicorn --workers 2`, no reload) | ~350 MiB | `1024 MiB` | `0.75` | Stateless container |
| `outbox-dispatcher` | ~140 MiB | `384 MiB` | `0.25` | Stateless container; DB-backed queue |
| `matching-worker` | ~180 MiB | `512 MiB` | `0.40` | Stateless container |
| `notification-worker` | ~160 MiB | `512 MiB` | `0.35` | Stateless container |
| `push-dispatcher` | ~140 MiB | `384 MiB` | `0.25` | Stateless container |
| `caddy` (Auto-TLS Reverse Proxy) | ~60 MiB | `128 MiB` | `0.20` | TLS certs in `caddy_data` (< 10 MiB) |
| **Core Stack Subtotal** | **~2.48 GiB** | **~4.9 GiB** | Overcommit OK (bursts) | **< 10 GiB** total including images & Kafka logs |
| Optional `prometheus` (`--profile observability`) | ~250 MiB | `384 MiB` | `0.25` | `--storage.tsdb.retention.size=1GB`, `15d` |

**Conclusion**: **2 OCPUs and 12 GB RAM** comfortably accommodates the API, Kafka KRaft, Caddy TLS, all 4 independently supervised workers, and optional Prometheus within ~30% typical RAM utilization, leaving ~8+ GB headroom for Linux page cache and load bursts.

---

## 3. Observability: Local vs. External Monitoring

- **Collected & Exposed Locally by Application (`app/core/logging.py`, `app/core/metrics.py`, `app/core/observability.py`)**:
  - Structured single-line redacted JSON logs (`LOG_FORMAT=json`) with `request_id` and `correlation_id`.
  - Prometheus metrics at `GET /metrics` and diagnostic JSON at `GET /health/details` (Caddy blocks public access; internal Docker Prometheus or authorized operator Bearer `METRICS_TOKEN` scrapes `api:8000`).
  - Covers HTTP request rates/latencies, SQLAlchemy DB pool exhaustion gauges, Redis health/PING latency, outbox backlog + oldest pending age, push queue counts, consumer quarantine counts, storage S3 errors, and optional Kafka lag.
  - Worker process loop health verified via `app.core.worker_runtime --check-heartbeat` Docker healthchecks.
- **Requires External Infrastructure**:
  - Host CPU, RAM, and root disk pressure (`node_exporter` + Prometheus rules in `deploy/monitoring/alerts.yml`).
  - Alert routing / paging (Prometheus Alertmanager -> Slack/Email/Discord webhook) and dashboard visualization (Grafana importing `deploy/monitoring/grafana-dashboard.json` or Grafana Cloud Free).
  - External synthetic uptime monitoring (e.g. UptimeRobot / Cloudflare Health Checks polling `https://<API_DOMAIN>/health/ready` every 5 min, which also prevents Supabase 7-day inactivity pause).

---

## 4. Secrets Management & Rotation

- Template: `deploy/env.production.example` (copy to `deploy/.env.production`, `chmod 600`, never commit).
- Secret generation:
  - `SECRET_KEY`: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`
  - `METRICS_TOKEN`: `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`
  - `KAFKA_CLUSTER_ID`: `docker run --rm apache/kafka:3.8.0 /opt/kafka/bin/kafka-storage.sh random-uuid`
- Least-privilege accounts: Dedicated Cloudflare R2 bucket-scoped key pair, Upstash per-database credentials, Supabase pooler credentials, read-only bind-mounted `firebase-adminsdk.json` (`:ro`).
- Rotation checklist:
  - `SECRET_KEY`: Rotate during planned window (invalidates active JWT access tokens; refresh tokens re-authenticate cleanly).
  - `METRICS_TOKEN`: Update `deploy/.env.production` + Prometheus secret mount and restart `api`.
  - DB / Redis / R2 / Firebase keys: Create new credential, update `.env.production` or `/run/secrets/firebase-adminsdk.json`, run `docker compose up -d --no-deps --force-recreate api ...`, revoke old credential.

---

## 5. Backup & Disaster Recovery Plan

- **PostgreSQL + PostGIS**:
  - Logical backups via `deploy/scripts/backup_postgres.sh` (`pg_dump --format=custom` + SHA-256).
  - Restore validation via `deploy/scripts/verify_restore.sh` into an isolated temporary DB (`DROP`/`CREATE DATABASE`), verifying `PostGIS_Version()` and row counts cleanly.
  - **Pending Human Policy**: `BACKUP_RETENTION_DAYS` is intentionally unset until the operator approves retention duration and storage target (e.g. encrypted private R2 backup bucket vs VM block storage). Backups MUST NOT be declared operational until `verify_restore.sh` succeeds against an actual production-like dump.
- **Apache Kafka (`kafka_data`)**:
  - Persisted on Docker named volume `kafka_data`. Note that PostgreSQL `outbox_events` and `consumer_events` remain authoritative sources of truth; if `kafka_data` is lost and recreated, pending outbox events replay from PostgreSQL cleanly (`DEAD_LETTER`/`PUBLISHED` replay scripts exist in `scripts/run_outbox_dispatcher.py`).
- **Cloudflare R2 Images**:
  - Object keys are stored in `report_images`. Enable Cloudflare R2 bucket versioning/lifecycle policies only after operator approval of storage retention/cost terms.
- **Upstash Redis**:
  - Strictly ephemeral rate-limiting state (`rl:*` sliding windows). Redis loss/reset degrades cleanly (fail-closed `503` on auth/write until Redis connectivity restores; no durable domain data lost).
