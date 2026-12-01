"""Worker process supervision utilities for Boomerang background workers.

Provides unified logging setup, signal handling, heartbeat verification CLI for
container healthchecks, and clean database engine disposal on shutdown.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import sys
import time
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.core.logging import configure_logging, worker_name_var
from app.db.database import engine

logger = logging.getLogger(__name__)


def init_worker_runtime(worker_name: str) -> asyncio.Event:
    """Initializes logging, worker context, and graceful termination event."""
    worker_name_var.set(worker_name)
    configure_logging(
        level=settings.LOG_LEVEL,
        log_format=settings.LOG_FORMAT,
        service_name=worker_name,
    )
    stop_event = asyncio.Event()

    def _handle_signal(*_args: Any) -> None:
        logger.info("Termination signal received; draining worker '%s'.", worker_name)
        stop_event.set()

    if sys.platform != "win32":
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, _handle_signal)
    else:
        signal.signal(signal.SIGINT, _handle_signal)
        signal.signal(signal.SIGTERM, _handle_signal)

    return stop_event


def touch_heartbeat_file(heartbeat_path: str | None = None) -> None:
    """Writes current epoch timestamp to heartbeat file when configured."""
    target = heartbeat_path or os.getenv("WORKER_HEARTBEAT_FILE")
    if not target:
        return
    try:
        path = Path(target)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{time.time():.3f}\n", encoding="utf-8")
    except OSError as exc:
        logger.warning("Failed writing worker heartbeat file %s: %s", target, exc)


def is_heartbeat_fresh(heartbeat_path: str, max_age_seconds: float = 60.0) -> bool:
    """Returns True if heartbeat file exists and was updated within max_age_seconds."""
    path = Path(heartbeat_path)
    if not path.is_file():
        return False
    try:
        raw = path.read_text(encoding="utf-8").strip()
        ts = float(raw)
    except (OSError, ValueError):
        return False
    return (time.time() - ts) <= max_age_seconds


async def shutdown_worker_resources() -> None:
    """Disposes async database connections cleanly at worker exit."""
    await engine.dispose()


def _cli() -> int:
    parser = argparse.ArgumentParser(description="Boomerang Worker Healthcheck Probe")
    parser.add_argument(
        "--check-heartbeat",
        required=True,
        help="Path to worker heartbeat file",
    )
    parser.add_argument(
        "--max-age",
        type=float,
        default=60.0,
        help="Maximum allowed heartbeat age in seconds",
    )
    args = parser.parse_args()
    return 0 if is_heartbeat_fresh(args.check_heartbeat, args.max_age) else 1


if __name__ == "__main__":
    raise SystemExit(_cli())
