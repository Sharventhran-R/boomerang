"""CLI runner for Boomerang Notification Engine Kafka Worker."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.core.config import settings  # noqa: E402
from app.core.worker_runtime import (  # noqa: E402
    init_worker_runtime,
    shutdown_worker_resources,
)
from app.services.notification_consumer import (  # noqa: E402
    NOTIFICATION_CONSUMER_GROUP,
    run_notification_consumer,
)

logger = logging.getLogger("notification-worker-runner")


async def async_main(args: argparse.Namespace) -> None:
    stop_event = init_worker_runtime(args.consumer_name)
    logger.info(
        "Starting notification worker (group=%s, bootstrap=%s)",
        args.group_id,
        args.bootstrap_servers,
    )
    try:
        processed = await run_notification_consumer(
            stop_event=stop_event,
            max_messages=args.max_messages if args.once else None,
            poll_timeout_ms=args.poll_timeout_ms,
            consumer_name=args.consumer_name,
            group_id=args.group_id,
            topics=[args.topic],
            bootstrap_servers=args.bootstrap_servers,
        )
        logger.info("Notification worker stopped cleanly (processed=%d).", processed)
    finally:
        await shutdown_worker_resources()


def main() -> None:
    parser = argparse.ArgumentParser(description="Boomerang Notification Engine Worker")
    parser.add_argument("--consumer-name", default="notification_engine")
    parser.add_argument("--group-id", default=NOTIFICATION_CONSUMER_GROUP)
    parser.add_argument("--topic", default=settings.KAFKA_DOMAIN_EVENTS_TOPIC)
    parser.add_argument("--bootstrap-servers", default=settings.KAFKA_BOOTSTRAP_SERVERS)
    parser.add_argument("--poll-timeout-ms", type=int, default=1000)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--max-messages", type=int, default=50)
    args = parser.parse_args()
    asyncio.run(async_main(args))


if __name__ == "__main__":
    main()
