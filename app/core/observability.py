"""Operational telemetry and readiness collectors for Boomerang.

Aggregates safe, redacted infrastructure health and backlog metrics for
/health/ready, /health/details, and /metrics endpoints.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.metrics import metrics
from app.core.redis import check_redis_health_with_latency
from app.db.database import get_db_pool_metrics
from app.db.models import (
    ConsumerEvent,
    ConsumerEventStatus,
    DeliveryStatus,
    NotificationDelivery,
    OutboxEvent,
    OutboxStatus,
)

logger = logging.getLogger(__name__)


async def check_database_health(db: AsyncSession) -> tuple[bool, float]:
    """Executes SELECT 1 against PostgreSQL and returns (healthy, latency_ms)."""
    started = time.perf_counter()
    try:
        await db.execute(text("SELECT 1"))
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        return True, round(elapsed_ms, 3)
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        logger.warning("Database health check failed: %s", exc)
        return False, round(elapsed_ms, 3)


async def collect_outbox_telemetry(db: AsyncSession) -> dict[str, Any]:
    """Collects outbox row counts by status and oldest PENDING event age."""
    counts: dict[str, int] = {status.value: 0 for status in OutboxStatus}
    rows = (
        await db.execute(
            select(OutboxEvent.status, func.count(OutboxEvent.id)).group_by(
                OutboxEvent.status
            )
        )
    ).all()
    for status_val, cnt in rows:
        key = status_val.value if hasattr(status_val, "value") else str(status_val)
        counts[key] = int(cnt)

    oldest_pending_at = (
        await db.execute(
            select(func.min(OutboxEvent.created_at)).where(
                OutboxEvent.status == OutboxStatus.PENDING
            )
        )
    ).scalar_one_or_none()

    oldest_pending_age_seconds = 0.0
    if oldest_pending_at is not None:
        ref = (
            oldest_pending_at.replace(tzinfo=UTC)
            if oldest_pending_at.tzinfo is None
            else oldest_pending_at
        )
        oldest_pending_age_seconds = max(
            0.0, round((datetime.now(UTC) - ref).total_seconds(), 2)
        )

    for status_name, count in counts.items():
        metrics.set_gauge(
            "boomerang_outbox_backlog",
            float(count),
            labels={"status": status_name},
            help_text="Outbox event row count grouped by status",
        )
    metrics.set_gauge(
        "boomerang_outbox_oldest_pending_age_seconds",
        oldest_pending_age_seconds,
        help_text="Age in seconds of oldest PENDING outbox event",
    )

    return {
        "counts": counts,
        "oldest_pending_age_seconds": oldest_pending_age_seconds,
    }


async def collect_push_delivery_telemetry(db: AsyncSession) -> dict[str, int]:
    """Collects notification push delivery queue counts by status."""
    counts: dict[str, int] = {status.value: 0 for status in DeliveryStatus}
    rows = (
        await db.execute(
            select(
                NotificationDelivery.status, func.count(NotificationDelivery.id)
            ).group_by(NotificationDelivery.status)
        )
    ).all()
    for status_val, cnt in rows:
        key = status_val.value if hasattr(status_val, "value") else str(status_val)
        counts[key] = int(cnt)

    for status_name, count in counts.items():
        metrics.set_gauge(
            "boomerang_push_queue_backlog",
            float(count),
            labels={"status": status_name},
            help_text="Push delivery queue row count grouped by status",
        )
    return counts


async def collect_consumer_telemetry(db: AsyncSession) -> dict[str, dict[str, int]]:
    """Collects durable consumer event status counts per logical consumer."""
    rows = (
        await db.execute(
            select(
                ConsumerEvent.consumer_name,
                ConsumerEvent.status,
                func.count(ConsumerEvent.id),
            ).group_by(ConsumerEvent.consumer_name, ConsumerEvent.status)
        )
    ).all()

    summary: dict[str, dict[str, int]] = {}
    for consumer_name, status_val, cnt in rows:
        bucket = summary.setdefault(
            str(consumer_name), {st.value: 0 for st in ConsumerEventStatus}
        )
        key = status_val.value if hasattr(status_val, "value") else str(status_val)
        bucket[key] = int(cnt)
        metrics.set_gauge(
            "boomerang_consumer_events",
            float(cnt),
            labels={"consumer": str(consumer_name), "status": key},
            help_text="Durable ConsumerEvent count grouped by consumer and status",
        )
    return summary


async def collect_kafka_lag(
    group_ids: tuple[str, ...] = (
        "matching_engine",
        "boomerang.notification_engine.group",
    ),
) -> dict[str, Any]:
    """Inspects Kafka topic end offsets and group lag with bounded timeout."""
    from aiokafka import AIOKafkaConsumer, TopicPartition

    async def _probe(group_id: str) -> dict[str, Any]:
        consumer = AIOKafkaConsumer(
            bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
            group_id=group_id,
            enable_auto_commit=False,
            request_timeout_ms=2000,
        )
        try:
            await consumer.start()
            parts = consumer.partitions_for_topic(settings.KAFKA_DOMAIN_EVENTS_TOPIC)
            if not parts:
                return {"status": "topic_missing", "total_lag": 0}
            tps = [
                TopicPartition(settings.KAFKA_DOMAIN_EVENTS_TOPIC, p)
                for p in sorted(parts)
            ]
            end_offsets = await consumer.end_offsets(tps)
            total_lag = 0
            for tp in tps:
                committed = await consumer.committed(tp)
                end_off = int(end_offsets.get(tp, 0))
                if committed is not None:
                    total_lag += max(0, end_off - int(committed))
            metrics.set_gauge(
                "boomerang_kafka_consumer_lag_total",
                float(total_lag),
                labels={"group_id": group_id},
                help_text="Total Kafka consumer lag across partitions",
            )
            return {"status": "ok", "partitions": len(tps), "total_lag": total_lag}
        finally:
            try:
                await asyncio.wait_for(consumer.stop(), timeout=2.0)
            except Exception:
                pass

    results: dict[str, Any] = {}
    for gid in group_ids:
        try:
            results[gid] = await asyncio.wait_for(_probe(gid), timeout=3.0)
        except Exception as exc:
            results[gid] = {"status": "unavailable", "error": type(exc).__name__}
    return results


async def collect_full_operational_snapshot(
    db: AsyncSession,
    *,
    include_kafka: bool = False,
) -> dict[str, Any]:
    """Builds complete health, pool, queue, and backlog snapshot."""
    db_ok, db_ms = await check_database_health(db)
    pool_metrics = get_db_pool_metrics()
    for k, v in pool_metrics.items():
        metrics.set_gauge(
            f"boomerang_db_{k}",
            float(v),
            help_text=f"SQLAlchemy asyncpg {k}",
        )

    redis_status = "disabled"
    redis_ms = 0.0
    if settings.RATE_LIMIT_ENABLED:
        redis_ok, redis_ms = await check_redis_health_with_latency()
        redis_status = "ok" if redis_ok else "error"
        metrics.set_gauge(
            "boomerang_redis_up",
            1.0 if redis_ok else 0.0,
            help_text="Redis readiness status (1=up, 0=down)",
        )
        metrics.set_gauge(
            "boomerang_redis_latency_seconds",
            redis_ms / 1000.0,
            help_text="Redis PING latency in seconds",
        )

    outbox_info: dict[str, Any] = {"counts": {}, "oldest_pending_age_seconds": 0.0}
    push_info: dict[str, int] = {}
    consumer_info: dict[str, dict[str, int]] = {}
    if db_ok:
        outbox_info = await collect_outbox_telemetry(db)
        push_info = await collect_push_delivery_telemetry(db)
        consumer_info = await collect_consumer_telemetry(db)

    payload: dict[str, Any] = {
        "environment": settings.ENVIRONMENT,
        "database": {
            "status": "ok" if db_ok else "error",
            "latency_ms": db_ms,
            "pool": pool_metrics,
        },
        "redis": {
            "status": redis_status,
            "latency_ms": redis_ms,
        },
        "outbox": outbox_info,
        "push_deliveries": push_info,
        "consumers": consumer_info,
    }

    if include_kafka:
        payload["kafka"] = await collect_kafka_lag()

    return payload
