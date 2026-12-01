"""In-process Prometheus metrics registry and optional OpenTelemetry setup.

Collects low-overhead operational metrics without requiring external sidecars in
development, while exposing Prometheus text exposition (/metrics) for scraping
in staging/production.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Final

logger = logging.getLogger(__name__)

HTTP_LATENCY_BUCKETS: Final[tuple[float, ...]] = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
)


def _format_labels(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    parts = [f'{k}="{_escape_label(v)}"' for k, v in labels]
    return "{" + ",".join(parts) + "}"


def _escape_label(val: str) -> str:
    return val.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class MetricsRegistry:
    """Thread-safe in-memory Prometheus metrics collector."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._gauges: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._hist_buckets: dict[
            tuple[str, tuple[tuple[str, str], ...]], dict[float, int]
        ] = {}
        self._hist_sum: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._hist_count: dict[tuple[str, tuple[tuple[str, str], ...]], int] = {}
        self._help: dict[str, tuple[str, str]] = {}

    def _register_meta(self, name: str, mtype: str, help_text: str) -> None:
        if name not in self._help:
            self._help[name] = (mtype, help_text)

    def inc_counter(
        self,
        name: str,
        value: float = 1.0,
        *,
        labels: dict[str, str] | None = None,
        help_text: str = "",
    ) -> None:
        label_tuple = tuple(sorted((labels or {}).items()))
        key = (name, label_tuple)
        with self._lock:
            self._register_meta(name, "counter", help_text or name)
            self._counters[key] = self._counters.get(key, 0.0) + value

    def set_gauge(
        self,
        name: str,
        value: float,
        *,
        labels: dict[str, str] | None = None,
        help_text: str = "",
    ) -> None:
        label_tuple = tuple(sorted((labels or {}).items()))
        key = (name, label_tuple)
        with self._lock:
            self._register_meta(name, "gauge", help_text or name)
            self._gauges[key] = value

    def observe_histogram(
        self,
        name: str,
        value: float,
        *,
        labels: dict[str, str] | None = None,
        buckets: tuple[float, ...] = HTTP_LATENCY_BUCKETS,
        help_text: str = "",
    ) -> None:
        label_tuple = tuple(sorted((labels or {}).items()))
        key = (name, label_tuple)
        with self._lock:
            self._register_meta(name, "histogram", help_text or name)
            if key not in self._hist_buckets:
                self._hist_buckets[key] = {b: 0 for b in buckets}
                self._hist_sum[key] = 0.0
                self._hist_count[key] = 0
            b_map = self._hist_buckets[key]
            for bound in buckets:
                if value <= bound:
                    b_map[bound] = b_map.get(bound, 0) + 1
            self._hist_sum[key] += value
            self._hist_count[key] += 1

    def get_counter(self, name: str, labels: dict[str, str] | None = None) -> float:
        label_tuple = tuple(sorted((labels or {}).items()))
        with self._lock:
            return self._counters.get((name, label_tuple), 0.0)

    def render_prometheus(self) -> str:
        """Serializes registered metrics into Prometheus text exposition format."""
        with self._lock:
            counters = dict(self._counters)
            gauges = dict(self._gauges)
            hist_buckets = {k: dict(v) for k, v in self._hist_buckets.items()}
            hist_sum = dict(self._hist_sum)
            hist_count = dict(self._hist_count)
            meta = dict(self._help)

        lines: list[str] = []
        emitted_headers: set[str] = set()

        def emit_header(metric_name: str) -> None:
            if metric_name in emitted_headers:
                return
            mtype, mhelp = meta.get(metric_name, ("untyped", metric_name))
            lines.append(f"# HELP {metric_name} {mhelp}")
            lines.append(f"# TYPE {metric_name} {mtype}")
            emitted_headers.add(metric_name)

        for (name, lbls), val in sorted(counters.items()):
            emit_header(name)
            lines.append(f"{name}{_format_labels(lbls)} {val}")

        for (name, lbls), val in sorted(gauges.items()):
            emit_header(name)
            lines.append(f"{name}{_format_labels(lbls)} {val}")

        for (name, lbls), b_map in sorted(hist_buckets.items()):
            emit_header(name)
            for bound in sorted(b_map):
                bucket_lbls = tuple(sorted((*lbls, ("le", str(bound)))))
                lines.append(
                    f"{name}_bucket{_format_labels(bucket_lbls)} {b_map[bound]}"
                )
            inf_lbls = tuple(sorted((*lbls, ("le", "+Inf"))))
            total_count = hist_count[(name, lbls)]
            lines.append(f"{name}_bucket{_format_labels(inf_lbls)} {total_count}")
            lines.append(
                f"{name}_sum{_format_labels(lbls)} {hist_sum[(name, lbls)]:.6f}"
            )
            lines.append(f"{name}_count{_format_labels(lbls)} {total_count}")

        return "\n".join(lines) + ("\n" if lines else "")


metrics = MetricsRegistry()


def record_worker_heartbeat(worker_name: str) -> None:
    """Updates in-memory worker heartbeat gauge timestamp and optional file."""
    metrics.set_gauge(
        "boomerang_worker_last_heartbeat_timestamp",
        time.time(),
        labels={"worker": worker_name},
        help_text="Unix timestamp of last worker poll/heartbeat tick",
    )
    from app.core.worker_runtime import touch_heartbeat_file

    touch_heartbeat_file()


def setup_opentelemetry(app: Any, service_name: str, otlp_endpoint: str | None) -> bool:
    """Configures optional OpenTelemetry tracing when OTel SDK packages are installed.

    Returns True if OpenTelemetry was initialized cleanly, False otherwise.
    """
    try:
        from opentelemetry import trace
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        resource = Resource.create({"service.name": service_name})
        provider = TracerProvider(resource=resource)
        if otlp_endpoint:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter,
            )

            provider.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_endpoint))
            )
        trace.set_tracer_provider(provider)
        FastAPIInstrumentor.instrument_app(app, tracer_provider=provider)
        logger.info("OpenTelemetry instrumentation enabled for %s", service_name)
        return True
    except ImportError:
        logger.info(
            "OTEL_ENABLED=true set, but optional opentelemetry packages are absent; "
            "using built-in correlation IDs and Prometheus metrics."
        )
        return False
