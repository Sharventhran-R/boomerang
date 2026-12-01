"""Milestone 5: Observability, Telemetry & Deployment Readiness Tests."""

from __future__ import annotations

import json
import logging
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from botocore.exceptions import EndpointConnectionError
from fastapi import UploadFile
from httpx import AsyncClient
from sqlalchemy.exc import OperationalError

from app.core.config import Settings, settings
from app.core.logging import (
    RedactingJsonFormatter,
    correlation_id_var,
    redact_string,
    redact_value,
    request_id_var,
    worker_name_var,
)
from app.core.metrics import metrics
from app.core.worker_runtime import is_heartbeat_fresh, touch_heartbeat_file
from app.db.database import _build_connect_args, get_db
from app.main import app
from app.services.storage import upload_image_to_s3


def test_structured_json_logging_and_redaction() -> None:
    """Verifies JSON log structure and scrubbing of secrets/coordinates."""
    formatter = RedactingJsonFormatter(service_name="boomerang-test")
    req_tok = request_id_var.set("req-abc-123")
    corr_tok = correlation_id_var.set("corr-xyz-999")
    wrk_tok = worker_name_var.set("matching_engine")
    try:
        record = logging.LogRecord(
            name="app.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=42,
            msg="Connecting with Bearer supersecrettoken12345 and rediss://default:mypass@host:6379/0",
            args=(),
            exc_info=None,
        )
        record.password = "PlainSecretPass!"
        record.exact_latitude = 12.9716123
        record.longitude = 77.5945627
        record.safe_count = 7

        rendered = formatter.format(record)
        parsed = json.loads(rendered)

        assert parsed["level"] == "INFO"
        assert parsed["service"] == "boomerang-test"
        assert parsed["request_id"] == "req-abc-123"
        assert parsed["correlation_id"] == "corr-xyz-999"
        assert parsed["worker"] == "matching_engine"
        assert "supersecrettoken12345" not in parsed["message"]
        assert "mypass" not in parsed["message"]
        assert "Bearer [REDACTED]" in parsed["message"]
        assert parsed["context"]["password"] == "[REDACTED]"
        assert parsed["context"]["exact_latitude"] == "[REDACTED]"
        assert parsed["context"]["longitude"] == "[REDACTED]"
        assert parsed["context"]["safe_count"] == 7

        jwt_scrubbed = redact_string(
            "header eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSJ9.signature_val_abc"
        )
        assert "eyJhbGci" not in jwt_scrubbed
        assert "[REDACTED_JWT]" in jwt_scrubbed

        nested = redact_value({"verification_response": "secret pin 42", "ok": "yes"})
        assert nested["verification_response"] == "[REDACTED]"
        assert nested["ok"] == "yes"
    finally:
        request_id_var.reset(req_tok)
        correlation_id_var.reset(corr_tok)
        worker_name_var.reset(wrk_tok)


def test_provider_config_contracts_supabase_and_upstash() -> None:
    """Verifies Supavisor asyncpg flags and Upstash TLS URL construction."""
    s = Settings(
        REDIS_SSL=True,
        REDIS_HOST="sample.upstash.io",
        REDIS_PORT=6379,
        REDIS_PASSWORD="upstash_test_secret_value",
        DB_SSL_MODE="require",
        DB_STATEMENT_CACHE_SIZE=0,
    )
    assert s.redis_url.startswith(
        "rediss://:upstash_test_secret_value@sample.upstash.io:6379/0"
    )

    with (
        patch.object(settings, "DB_STATEMENT_CACHE_SIZE", 0),
        patch.object(settings, "DB_SSL_MODE", "require"),
    ):
        cargs = _build_connect_args()
        assert cargs == {"statement_cache_size": 0, "ssl": "require"}


def test_worker_heartbeat_probe_fresh_stale_and_missing(tmp_path: Path) -> None:
    """Verifies worker heartbeat file tracking used by Docker container healthchecks."""
    hb_file = tmp_path / "worker.heartbeat"
    assert is_heartbeat_fresh(str(hb_file), max_age_seconds=30.0) is False

    touch_heartbeat_file(str(hb_file))
    assert is_heartbeat_fresh(str(hb_file), max_age_seconds=30.0) is True

    hb_file.write_text(f"{time.time() - 120.0:.3f}\n", encoding="utf-8")
    assert is_heartbeat_fresh(str(hb_file), max_age_seconds=30.0) is False

    hb_file.write_text("not-a-timestamp", encoding="utf-8")
    assert is_heartbeat_fresh(str(hb_file), max_age_seconds=30.0) is False


async def test_health_endpoints_metrics_and_correlation_headers(
    client: AsyncClient,
) -> None:
    """Verifies /health/live, /health/ready, /health/details, /metrics & auth guard."""
    live_res = await client.get("/health/live")
    assert live_res.status_code == 200
    assert live_res.json() == {"status": "alive"}

    custom_req = f"req-{uuid.uuid4().hex[:8]}"
    ready_res = await client.get(
        "/health/ready",
        headers={"X-Request-ID": custom_req},
    )
    assert ready_res.status_code == 200
    assert ready_res.headers["X-Request-ID"] == custom_req
    assert ready_res.headers["X-Correlation-ID"] == custom_req
    assert ready_res.json()["status"] == "ok"

    # Simulate DB outage -> /health/ready returns 503
    async def _broken_db() -> object:
        mock_sess = MagicMock()

        async def _fail_exec(*_a: object, **_k: object) -> None:
            raise OperationalError("SELECT 1", {}, Exception("down"))

        mock_sess.execute = _fail_exec
        yield mock_sess

    app.dependency_overrides[get_db] = _broken_db
    try:
        down_res = await client.get("/health/ready")
        assert down_res.status_code == 503
        assert down_res.json()["status"] == "degraded"
    finally:
        app.dependency_overrides.clear()

    # /metrics & /health/details protected when METRICS_TOKEN is configured
    with patch.object(settings, "METRICS_TOKEN", "ops-metrics-guard-token"):
        unauth_metrics = await client.get("/metrics")
        assert unauth_metrics.status_code == 401

        wrong_details = await client.get(
            "/health/details",
            headers={"Authorization": "Bearer wrong-token"},
        )
        assert wrong_details.status_code == 403

        ok_details = await client.get(
            "/health/details",
            headers={"Authorization": "Bearer ops-metrics-guard-token"},
        )
        assert ok_details.status_code == 200
        body = ok_details.json()
        assert body["database"]["status"] == "ok"
        assert "pool" in body["database"]
        assert "outbox" in body
        assert "push_deliveries" in body

        ok_metrics = await client.get(
            "/metrics",
            headers={"Authorization": "Bearer ops-metrics-guard-token"},
        )
        assert ok_metrics.status_code == 200
        prom_text = ok_metrics.text
        assert "boomerang_http_requests_total" in prom_text
        assert "boomerang_http_request_duration_seconds_bucket" in prom_text
        assert "boomerang_db_pool_size" in prom_text
        assert "boomerang_outbox_backlog" in prom_text


async def test_storage_error_increments_metric_counter() -> None:
    """Verifies S3/R2 storage failures increment boomerang_storage_errors_total."""
    before = metrics.get_counter(
        "boomerang_storage_errors_total", labels={"operation": "upload"}
    )

    broken_s3_ctx = MagicMock()
    broken_s3_client = MagicMock()

    async def _fail_put(*_a: object, **_k: object) -> None:
        raise EndpointConnectionError(endpoint_url="https://r2.invalid")

    broken_s3_client.put_object = _fail_put

    async def _aenter(*_a: object) -> object:
        return broken_s3_client

    async def _aexit(*_a: object) -> None:
        return None

    broken_s3_ctx.__aenter__ = _aenter
    broken_s3_ctx.__aexit__ = _aexit

    mock_upload = MagicMock(spec=UploadFile)
    # 1x1 valid PNG bytes
    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00"
        b"\x00\x04\x00\x01\xf6\x178U\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    chunks = [png_bytes, b""]

    async def _read(_size: int = -1) -> bytes:
        return chunks.pop(0) if chunks else b""

    mock_upload.read = _read

    with (
        patch("app.services.storage.get_s3_client", return_value=broken_s3_ctx),
        patch(
            "app.services.storage.validate_and_sanitize_image",
            return_value=(png_bytes, "image/png", "png", len(png_bytes)),
        ),
    ):
        try:
            await upload_image_to_s3(uuid.uuid4(), mock_upload)
            assert False, "Expected HTTPException 502"
        except Exception as exc:
            assert (
                isinstance(exc, SimpleNamespace)
                or getattr(exc, "status_code", None) == 502
            )

    after = metrics.get_counter(
        "boomerang_storage_errors_total", labels={"operation": "upload"}
    )
    assert after == before + 1.0


def test_production_deployment_artifacts_present_and_safe() -> None:
    """Checks presence and non-secret safety of M5 Docker, CI/CD, and DR artifacts."""
    root = Path(__file__).resolve().parent.parent
    required = [
        root / "Dockerfile",
        root / ".dockerignore",
        root / "deploy" / "docker-compose.prod.yml",
        root / "deploy" / "Caddyfile",
        root / "deploy" / "env.production.example",
        root / "deploy" / "monitoring" / "prometheus.yml",
        root / "deploy" / "monitoring" / "alerts.yml",
        root / "deploy" / "monitoring" / "grafana-dashboard.json",
        root / "deploy" / "scripts" / "backup_postgres.sh",
        root / "deploy" / "scripts" / "verify_restore.sh",
        root / ".github" / "workflows" / "ci.yml",
        root / ".github" / "workflows" / "deploy.yml",
        root / "docs" / "deployment_readiness.md",
    ]
    for path in required:
        assert path.is_file(), f"Missing deployment artifact: {path}"

    dockerfile_text = (root / "Dockerfile").read_text(encoding="utf-8")
    assert "USER boomerang" in dockerfile_text
    assert "--reload" not in dockerfile_text

    env_template = (root / "deploy" / "env.production.example").read_text(
        encoding="utf-8"
    )
    assert "__REPLACE_WITH_" in env_template
    assert "minioadmin" not in env_template
    assert "DB_STATEMENT_CACHE_SIZE=0" in env_template
    assert "REDIS_SSL=true" in env_template
