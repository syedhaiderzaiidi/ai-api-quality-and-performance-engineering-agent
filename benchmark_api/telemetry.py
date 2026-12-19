"""OpenTelemetry tracing instrumentation and local span store for the benchmark API."""

from __future__ import annotations

from collections import deque
from threading import Lock
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult, SimpleSpanProcessor


class InMemoryTraceStore(SpanExporter):
    """Stores exported OTel spans indexed by 32-hex trace_id for trace correlation."""

    def __init__(self, max_traces: int = 1000) -> None:
        self._lock = Lock()
        self._max_traces = max_traces
        self._trace_order: deque[str] = deque()
        self._traces: dict[str, list[dict[str, Any]]] = {}

    def export(self, spans: tuple[ReadableSpan, ...]) -> SpanExportResult:
        with self._lock:
            for span in spans:
                ctx = span.get_span_context()
                trace_id = f"{ctx.trace_id:032x}"
                span_id = f"{ctx.span_id:016x}"
                parent_id = f"{span.parent.span_id:016x}" if span.parent else None
                duration_ms = 0.0
                if span.start_time and span.end_time:
                    duration_ms = round((span.end_time - span.start_time) / 1_000_000.0, 3)

                record = {
                    "trace_id": trace_id,
                    "span_id": span_id,
                    "parent_span_id": parent_id,
                    "name": span.name,
                    "status": span.status.status_code.name,
                    "status_description": span.status.description or "",
                    "duration_ms": duration_ms,
                    "attributes": dict(span.attributes or {}),
                    "events": [
                        {"name": ev.name, "attributes": dict(ev.attributes or {})}
                        for ev in span.events
                    ],
                }
                if trace_id not in self._traces:
                    self._traces[trace_id] = []
                    self._trace_order.append(trace_id)
                    if len(self._trace_order) > self._max_traces:
                        oldest = self._trace_order.popleft()
                        self._traces.pop(oldest, None)
                self._traces[trace_id].append(record)
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        return None

    def get_trace(self, trace_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._traces.get(trace_id.lower(), []))

    def clear(self) -> None:
        with self._lock:
            self._traces.clear()
            self._trace_order.clear()


_STORE = InMemoryTraceStore()
_PROVIDER: TracerProvider | None = None


def get_tracer_and_store() -> tuple[trace.Tracer, InMemoryTraceStore]:
    global _PROVIDER
    if _PROVIDER is None:
        resource = Resource.create({"service.name": "swiftroute-logistics-api"})
        _PROVIDER = TracerProvider(resource=resource)
        _PROVIDER.add_span_processor(SimpleSpanProcessor(_STORE))
        trace.set_tracer_provider(_PROVIDER)
    return _PROVIDER.get_tracer("swiftroute.logistics"), _STORE
