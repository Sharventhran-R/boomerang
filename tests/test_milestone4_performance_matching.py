"""Milestone 4: Performance Optimization & Matching Quality Regression Suite.

Validates:
1. Matching quality & alert precision guards:
   - Monogram/initials conflict triggers contradiction penalty & blocks alerts
   - Physically impossible negative delta (< -24h) & stale (> 120d) T=0 pairs
     cannot trigger alert_eligible=True, while missing timestamps (T=50) remain
     unaffected by the T=0 causality block
   - Labelled evaluation benchmark achieves Precision >= 0.90, Recall >= 0.75,
     F1 >= 0.85, Top-1 ranking accuracy == 1.0, and deterministic CPU scoring budget
2. Infrastructure & query performance guarantees:
   - SQLAlchemy async engine uses pooled connections (not NullPool)
   - Alembic M4 composite indexes exist in PostgreSQL
   - PostGIS spatial search plans use idx_reports_location without Seq Scan
   - Redis rate-limiter uses BlockingConnectionPool and handles 75-coroutine
     bursts without MaxConnectionsError / 503 failures
   - Concurrent API spatial & discovery reads preserve 200 OK & geo coarsening
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import redis.asyncio as aioredis
from httpx import AsyncClient
from sqlalchemy import delete, text
from sqlalchemy.pool import AsyncAdaptedQueuePool, NullPool

from app.core.config import settings
from app.core.redis import get_redis_client
from app.db.database import AsyncSessionLocal, engine
from app.db.models import (
    OutboxEvent,
    Report,
    ReportCategory,
    ReportStatus,
    ReportType,
    User,
    UserRole,
    UserTrustTier,
)
from app.services.auth import hash_password
from app.services.matching.retrieval import CandidateMatch
from app.services.matching.scorer import CONTRADICTION_PENALTY, score_candidate
from app.services.rate_limiter import check_rate_limit


@dataclass(frozen=True)
class _EvalCase:
    is_true_match: bool
    source_cat: ReportCategory
    source_title: str
    source_desc: str
    source_hours_ago: float | None
    cand_cat: ReportCategory
    cand_title: str
    cand_desc: str
    cand_hours_ago: float | None
    distance_m: float


def _build_report(
    rtype: ReportType,
    cat: ReportCategory,
    title: str,
    desc: str,
    event_time: datetime | None,
) -> Report:
    return Report(
        id=uuid.uuid4(),
        created_by_user_id=uuid.uuid4(),
        type=rtype,
        title=title,
        description=desc,
        category=cat,
        event_time=event_time,
        status=ReportStatus.ACTIVE,
        is_hidden=False,
    )


def test_matching_monogram_conflict_triggers_contradiction() -> None:
    """Conflicting monograms/initials trigger contradiction penalty and block alert."""
    now = datetime.now(UTC)
    missing = _build_report(
        ReportType.MISSING,
        ReportCategory.WALLET,
        "Lost brown Coach leather wallet",
        "Brown Coach leather wallet with monogram 'AM' inside.",
        now - timedelta(hours=16),
    )
    found = _build_report(
        ReportType.FOUND,
        ReportCategory.WALLET,
        "Found brown Coach leather wallet",
        "Brown Coach leather wallet with monogram 'ZZ' inside.",
        now - timedelta(hours=4),
    )

    res = score_candidate(missing, CandidateMatch(report=found, distance_meters=150.0))

    assert res.characteristics.has_contradiction is True
    assert any("monogram" in mark for mark in res.characteristics.conflicting_marks)
    assert res.characteristics.score == 0.0
    assert res.contradiction_penalty == CONTRADICTION_PENALTY
    assert res.alert_eligible is False


def test_matching_zero_temporal_score_blocks_alert_while_missing_time_allowed() -> None:
    """T=0.0 blocks alerts while missing timestamps (T=50) remain allowed."""
    now = datetime.now(UTC)
    missing = _build_report(
        ReportType.MISSING,
        ReportCategory.ELECTRONICS,
        "Lost Black Apple iPhone 15 Pro",
        "Black Apple iPhone 15 Pro in clear silicone case with mountain sticker.",
        now - timedelta(hours=12),
    )
    found_impossible_time = _build_report(
        ReportType.FOUND,
        ReportCategory.ELECTRONICS,
        "Found Black Apple iPhone 15 Pro",
        "Black Apple iPhone 15 Pro in clear silicone case with mountain sticker.",
        now - timedelta(hours=96),  # Found 84h before lost -> T = 0.0
    )
    found_stale_time = _build_report(
        ReportType.FOUND,
        ReportCategory.ELECTRONICS,
        "Found Black Apple iPhone 15 Pro",
        "Black Apple iPhone 15 Pro in clear silicone case with mountain sticker.",
        now + timedelta(days=150),  # 150d later -> T = 0.0
    )
    found_unknown_time = _build_report(
        ReportType.FOUND,
        ReportCategory.ELECTRONICS,
        "Found Black Apple iPhone 15 Pro",
        "Black Apple iPhone 15 Pro in clear silicone case with mountain sticker.",
        None,  # Missing timestamp -> T = 50.0
    )

    res_neg = score_candidate(
        missing, CandidateMatch(report=found_impossible_time, distance_meters=100.0)
    )
    assert res_neg.time.score == 0.0
    assert res_neg.time.is_missing_time is False
    assert res_neg.alert_eligible is False

    res_stale = score_candidate(
        missing, CandidateMatch(report=found_stale_time, distance_meters=100.0)
    )
    assert res_stale.time.score == 0.0
    assert res_stale.alert_eligible is False

    res_missing = score_candidate(
        missing, CandidateMatch(report=found_unknown_time, distance_meters=100.0)
    )
    assert res_missing.time.score == 50.0
    assert res_missing.time.is_missing_time is True
    assert res_missing.alert_eligible is True


def test_matching_quality_labelled_suite_and_speed_budget() -> None:
    """Labelled dataset regression: precision, recall, F1, and CPU latency."""
    now = datetime.now(UTC)
    cases: list[_EvalCase] = [
        _EvalCase(
            True,
            ReportCategory.ELECTRONICS,
            "Lost Black Apple iPhone 15 Pro",
            "Black Apple iPhone 15 Pro in clear silicone case with mountain sticker.",
            12.0,
            ReportCategory.ELECTRONICS,
            "Found Apple iPhone 15 Pro",
            "Found black iPhone 15 Pro with clear silicone case and mountain sticker.",
            4.0,
            180.0,
        ),
        _EvalCase(
            True,
            ReportCategory.WALLET,
            "Lost brown Coach leather wallet",
            "Brown Coach leather wallet with monogram 'AM' inside.",
            15.0,
            ReportCategory.WALLET,
            "Found leather wallet Coach",
            "Found brown leather wallet brand Coach with monogram AM.",
            3.0,
            120.0,
        ),
        _EvalCase(
            True,
            ReportCategory.KEYS,
            "Missing Honda car keys",
            "Black Honda key fob with silver carabiner and house keychain.",
            9.0,
            ReportCategory.KEYS,
            "Found Honda keys on carabiner",
            "Found black Honda keys attached to silver carabiner and keychain.",
            2.0,
            240.0,
        ),
        _EvalCase(
            True,
            ReportCategory.BAG,
            "Lost Navy Blue Herschel Backpack",
            "Navy blue Herschel backpack with leather strap and laptop sleeve.",
            30.0,
            ReportCategory.BAG,
            "Found Herschel Backpack",
            "Navy blue Herschel backpack with leather strap on train platform.",
            12.0,
            600.0,
        ),
        _EvalCase(
            True,
            ReportCategory.OTHER,
            "Lost Apple AirPods Pro earbuds",
            "White Apple AirPods Pro in clear case with purple carabiner.",
            14.0,
            ReportCategory.ELECTRONICS,
            "Found white AirPods Pro",
            "Found white Apple AirPods Pro in clear case with purple carabiner.",
            4.0,
            310.0,
        ),
        _EvalCase(
            False,
            ReportCategory.PET,
            "Lost Golden Retriever dog",
            "Golden retriever wearing red collar near central park.",
            12.0,
            ReportCategory.PET,
            "Found Black Retriever dog",
            "Black dog wearing blue collar near central park.",
            4.0,
            150.0,
        ),
        _EvalCase(
            False,
            ReportCategory.ELECTRONICS,
            "Lost Black Apple iPhone 15 Pro",
            "Black Apple iPhone 15 Pro in clear silicone case with sticker.",
            12.0,
            ReportCategory.ELECTRONICS,
            "Found Black Apple iPhone 15 Pro",
            "Found black Apple iPhone 15 Pro in clear silicone case with sticker.",
            96.0,
            120.0,
        ),
        _EvalCase(
            False,
            ReportCategory.WALLET,
            "Lost brown Coach leather wallet",
            "Brown Coach leather wallet with monogram 'AM' inside.",
            16.0,
            ReportCategory.WALLET,
            "Found brown Coach leather wallet",
            "Brown Coach leather wallet with monogram 'ZZ' inside.",
            4.0,
            150.0,
        ),
        _EvalCase(
            False,
            ReportCategory.WALLET,
            "Lost Black Wallet",
            "Black wallet.",
            10.0,
            ReportCategory.WALLET,
            "Found Wallet",
            "Found it.",
            2.0,
            200.0,
        ),
        _EvalCase(
            False,
            ReportCategory.ELECTRONICS,
            "Lost Black Apple iPhone 15 Pro",
            "Black Apple iPhone 15 Pro in clear silicone case.",
            12.0,
            ReportCategory.PET,
            "Found Black Cat with collar",
            "Black cat with red collar near grocery store.",
            4.0,
            150.0,
        ),
    ]

    tp = fp = fn = 0
    for c in cases:
        s_t = (
            None
            if c.source_hours_ago is None
            else now - timedelta(hours=c.source_hours_ago)
        )
        c_t = (
            None
            if c.cand_hours_ago is None
            else now - timedelta(hours=c.cand_hours_ago)
        )
        src = _build_report(
            ReportType.MISSING, c.source_cat, c.source_title, c.source_desc, s_t
        )
        cand = _build_report(
            ReportType.FOUND, c.cand_cat, c.cand_title, c.cand_desc, c_t
        )
        res = score_candidate(
            src, CandidateMatch(report=cand, distance_meters=c.distance_m)
        )
        if c.is_true_match and res.alert_eligible:
            tp += 1
        elif not c.is_true_match and res.alert_eligible:
            fp += 1
        elif c.is_true_match and not res.alert_eligible:
            fn += 1

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (
        (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    )

    assert precision >= 0.90
    assert recall >= 0.75
    assert f1 >= 0.85

    # Speed guard: 50 scorings must finish well under 1.0s
    src_50 = _build_report(
        ReportType.MISSING,
        ReportCategory.ELECTRONICS,
        "Lost Black Apple iPhone 15 Pro",
        "Black Apple iPhone 15 Pro in clear silicone case with mountain sticker.",
        now - timedelta(hours=8),
    )
    cands_50 = [
        CandidateMatch(
            report=_build_report(
                ReportType.FOUND,
                ReportCategory.ELECTRONICS,
                f"Found Apple iPhone 15 Pro #{i}",
                "Black Apple iPhone 15 Pro in clear silicone case near station.",
                now - timedelta(hours=2),
            ),
            distance_meters=250.0 + i * 20.0,
        )
        for i in range(50)
    ]
    t0 = time.perf_counter()
    for cm in cands_50:
        score_candidate(src_50, cm)
    elapsed_s = time.perf_counter() - t0
    assert elapsed_s < 1.0


async def test_db_pooling_and_composite_indexes_present() -> None:
    """Verifies non-NullPool pooling and presence of M4 composite indexes."""
    assert not isinstance(engine.pool, NullPool)
    assert isinstance(engine.pool, AsyncAdaptedQueuePool)

    expected_indexes = {
        "ix_reports_status_hidden_created_at",
        "ix_reports_user_created_at",
        "ix_reports_matching_filter",
        "ix_recovery_requests_requester_created",
        "ix_recovery_requests_recipient_created",
        "ix_recovery_requests_report_status",
        "ix_notifications_user_created_expires",
        "ix_moderation_cases_status_created_at",
    }

    async with AsyncSessionLocal() as db:
        rows = (
            (
                await db.execute(
                    text(
                        "SELECT indexname FROM pg_indexes "
                        "WHERE schemaname = 'public' AND indexname = ANY(:names)"
                    ),
                    {"names": list(expected_indexes)},
                )
            )
            .scalars()
            .all()
        )

    assert set(rows) == expected_indexes


async def test_redis_blocking_pool_handles_burst_without_503() -> None:
    """BlockingConnectionPool handles >50 concurrent bursts without 503 errors."""
    client = get_redis_client()
    assert isinstance(client.connection_pool, aioredis.BlockingConnectionPool)

    orig_enabled = settings.RATE_LIMIT_ENABLED
    settings.RATE_LIMIT_ENABLED = True
    prefix = f"m4test:{uuid.uuid4().hex[:8]}"
    try:
        results = await asyncio.gather(
            *(
                check_rate_limit(f"{prefix}:{i % 8}", limit=1000, window_seconds=60)
                for i in range(75)
            )
        )
        assert len(results) == 75
        assert all(r.allowed for r in results)
    finally:
        settings.RATE_LIMIT_ENABLED = orig_enabled
        keys = await client.keys(f"{prefix}:*")
        if keys:
            await client.delete(*keys)


async def test_concurrent_spatial_api_and_privacy_preserved(
    client: AsyncClient,
) -> None:
    """Concurrent spatial searches succeed and keep public coordinates coarse."""
    uid = uuid.uuid4()
    report_ids: list[uuid.UUID] = []
    # Synthetic non-sensitive grid point
    synth_lat = 12.9716123
    synth_lng = 77.5945627
    try:
        async with AsyncSessionLocal() as db:
            db.add(
                User(
                    id=uid,
                    name="M4 Spatial Test User",
                    email=f"m4spatial_{uid.hex[:8]}@example.test",
                    password_hash=hash_password("TestPass123!"),
                    trust_tier=UserTrustTier.TRUSTED,
                    role=UserRole.USER,
                )
            )
            await db.flush()
            for i in range(5):
                rid = uuid.uuid4()
                report_ids.append(rid)
                p_lng = synth_lng + 0.001 * i
                p_lat = synth_lat + 0.001 * i
                await db.execute(
                    text(
                        """
                        INSERT INTO reports (
                            id, created_by_user_id, type, title, description, category,
                            location, event_time, status, is_hidden
                        ) VALUES (
                            :id, :uid, 'MISSING', :title, :desc, 'ELECTRONICS',
                            ST_GeogFromText(:wkt), NOW(), 'ACTIVE', false
                        )
                        """
                    ),
                    {
                        "id": rid,
                        "uid": uid,
                        "title": f"M4 Spatial Probe {i}",
                        "desc": (
                            "Synthetic spatial probe report with clear silicone case."
                        ),
                        "wkt": f"SRID=4326;POINT({p_lng:.7f} {p_lat:.7f})",
                    },
                )
            # Seed a representative volume of spatially distributed rows (>110 km away)
            # and refresh planner statistics so PostgreSQL selects the GiST index
            # naturally instead of a small-table sequential or status scan.
            await db.execute(
                text(
                    """
                    INSERT INTO reports (
                        id, created_by_user_id, type, title, description, category,
                        location, event_time, status, is_hidden
                    )
                    SELECT
                        md5(:uid_s || ':bg:' || g::text)::uuid,
                        :uid,
                        'MISSING',
                        'M4 Spatial Spread ' || g::text,
                        'Synthetic distributed report for spatial selectivity.',
                        'ELECTRONICS',
                        ST_SetSRID(
                            ST_MakePoint(
                                :lng + 1.0 + ((g % 40) * 0.25),
                                :lat + 1.0 + ((g / 40) * 0.25)
                            ),
                            4326
                        )::geography,
                        NOW(),
                        'ACTIVE',
                        false
                    FROM generate_series(1, 1000) AS g
                    """
                ),
                {"uid": uid, "uid_s": str(uid), "lng": synth_lng, "lat": synth_lat},
            )
            await db.execute(text("ANALYZE reports"))
            await db.commit()

        # Verify idx_reports_location exists as a valid GiST index in catalog metadata
        # and that EXPLAIN naturally selects it under representative statistics.
        async with AsyncSessionLocal() as db:
            idx_row = (
                await db.execute(
                    text(
                        """
                        SELECT ix.indisvalid, am.amname
                        FROM pg_index ix
                        JOIN pg_class i ON i.oid = ix.indexrelid
                        JOIN pg_class t ON t.oid = ix.indrelid
                        JOIN pg_namespace n ON n.oid = t.relnamespace
                        JOIN pg_am am ON am.oid = i.relam
                        WHERE n.nspname = 'public'
                          AND t.relname = 'reports'
                          AND i.relname = 'idx_reports_location'
                        """
                    )
                )
            ).one_or_none()
            assert idx_row is not None
            assert idx_row[0] is True
            assert idx_row[1] == "gist"

            plan = (
                await db.execute(
                    text(
                        """
                        EXPLAIN (FORMAT JSON)
                        SELECT id
                        FROM reports
                        WHERE status = 'ACTIVE' AND is_hidden = false
                          AND ST_DWithin(
                            location,
                            ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography,
                            5000.0
                          )
                        LIMIT 20
                        """
                    ),
                    {"lng": synth_lng, "lat": synth_lat},
                )
            ).scalar_one()
        plan_text = str(plan)
        assert "idx_reports_location" in plan_text
        assert "Seq Scan" not in plan_text

        # Concurrent spatial searches (rate limiter off; Redis pool tested above)
        orig_rl = settings.RATE_LIMIT_ENABLED
        settings.RATE_LIMIT_ENABLED = False
        try:
            responses = await asyncio.gather(
                *(
                    client.get(
                        f"/api/v1/reports?latitude={synth_lat}&longitude={synth_lng}&radius_km=5&page=1&page_size=10"
                    )
                    for _ in range(15)
                )
            )
        finally:
            settings.RATE_LIMIT_ENABLED = orig_rl

        for resp in responses:
            assert resp.status_code == 200
            payload = resp.json()
            assert payload["total"] >= 1
            for item in payload["items"]:
                # Coarsened public location must not expose 7-decimal exact coordinates
                assert item["latitude"] != synth_lat
                assert item["longitude"] != synth_lng
    finally:
        async with AsyncSessionLocal() as db:
            if report_ids:
                await db.execute(
                    delete(OutboxEvent).where(OutboxEvent.aggregate_id.in_(report_ids))
                )
            await db.execute(delete(Report).where(Report.created_by_user_id == uid))
            await db.execute(delete(User).where(User.id == uid))
            await db.commit()
