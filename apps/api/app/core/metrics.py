from __future__ import annotations

import math
import re
from collections import defaultdict
from threading import Lock
from typing import Final

_NAME = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]*$")
_LABEL = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
HISTOGRAM_BUCKETS: Final[tuple[float, ...]] = (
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
    30.0,
)
_MAX_LABEL_VALUE = 96


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _labels(values: dict[str, str] | None) -> tuple[tuple[str, str], ...]:
    if not values:
        return ()
    normalized: list[tuple[str, str]] = []
    for name in sorted(values):
        if not _LABEL.match(name):
            raise ValueError(f"invalid metric label name: {name}")
        value = str(values[name])
        if len(value) > _MAX_LABEL_VALUE:
            value = value[:_MAX_LABEL_VALUE]
        normalized.append((name, value))
    return tuple(normalized)


class MetricsRegistry:
    def __init__(self) -> None:
        self._lock = Lock()
        self._counters: dict[str, dict[tuple[tuple[str, str], ...], float]] = defaultdict(dict)
        self._histograms: dict[str, dict[tuple[tuple[str, str], ...], list[float]]] = defaultdict(
            dict
        )
        self._help: dict[str, str] = {}
        self._types: dict[str, str] = {}

    def describe(self, name: str, *, help_text: str, metric_type: str) -> None:
        if not _NAME.match(name):
            raise ValueError(f"invalid metric name: {name}")
        if metric_type not in {"counter", "histogram"}:
            raise ValueError("metric_type must be counter or histogram")
        self._help[name] = help_text
        self._types[name] = metric_type

    def increment(
        self,
        name: str,
        *,
        labels: dict[str, str] | None = None,
        value: float = 1.0,
    ) -> None:
        if value < 0:
            raise ValueError("counter increments must be non-negative")
        if not math.isfinite(value):
            raise ValueError("counter increments must be finite")
        key = _labels(labels)
        with self._lock:
            buckets = self._counters[name]
            buckets[key] = buckets.get(key, 0.0) + value

    def observe(
        self,
        name: str,
        value: float,
        *,
        labels: dict[str, str] | None = None,
    ) -> None:
        if not math.isfinite(value):
            return
        key = _labels(labels)
        with self._lock:
            buckets = self._histograms[name]
            buckets.setdefault(key, []).append(max(0.0, value))

    def render(self) -> str:
        with self._lock:
            counters = {
                name: {key: value for key, value in values.items()}
                for name, values in self._counters.items()
            }
            histograms = {
                name: {key: list(values) for key, values in values.items()}
                for name, values in self._histograms.items()
            }
        lines: list[str] = []
        for name in sorted(set(counters) | set(histograms) | set(self._help)):
            description = self._help.get(name)
            if description:
                lines.append(f"# HELP {name} {description}")
            metric_type = self._types.get(name, "counter" if name in counters else "histogram")
            lines.append(f"# TYPE {name} {metric_type}")
            if metric_type == "counter":
                for labels, value in sorted(counters.get(name, {}).items()):
                    lines.append(f"{name}{_render_labels(labels)} {_format(value)}")
            else:
                for labels, observations in sorted(histograms.get(name, {}).items()):
                    lines.extend(_render_histogram(name, labels, observations))
        return "\n".join(lines) + ("\n" if lines else "")

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._histograms.clear()


def _render_labels(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    rendered = ",".join(f'{name}="{_escape(value)}"' for name, value in labels)
    return "{" + rendered + "}"


def _format(value: float) -> str:
    if value.is_integer():
        return str(int(value))
    return repr(value)


def _render_histogram(
    name: str,
    labels: tuple[tuple[str, str], ...],
    observations: list[float],
) -> list[str]:
    total = len(observations)
    output: list[str] = []
    for bucket in HISTOGRAM_BUCKETS:
        count = sum(1 for value in observations if value <= bucket)
        output.append(f"{name}_bucket{_render_labels((*labels, ('le', _format(bucket))))} {count}")
    output.append(f"{name}_bucket{_render_labels((*labels, ('le', '+Inf')))} {total}")
    output.append(f"{name}_count{_render_labels(labels)} {total}")
    output.append(f"{name}_sum{_render_labels(labels)} {_format(sum(observations))}")
    return output


metrics = MetricsRegistry()

metrics.describe(
    "http_requests_total",
    help_text="HTTP requests by method, route template, and status code.",
    metric_type="counter",
)
metrics.describe(
    "http_request_duration_seconds",
    help_text="HTTP request latency by method and route template.",
    metric_type="histogram",
)
metrics.describe(
    "retrieval_requests_total",
    help_text="Retrieval requests by mode and outcome.",
    metric_type="counter",
)
metrics.describe(
    "retrieval_cache_events_total",
    help_text="Retrieval result-cache lookups by result.",
    metric_type="counter",
)
metrics.describe(
    "agent_chat_turns_total",
    help_text="Chat turns by terminal status.",
    metric_type="counter",
)
metrics.describe(
    "agent_chat_turn_duration_seconds",
    help_text="End-to-end chat turn duration in seconds.",
    metric_type="histogram",
)
metrics.describe(
    "agent_tool_calls_total",
    help_text="Agent tool executions by tool name and outcome.",
    metric_type="counter",
)
metrics.describe(
    "provider_errors_total",
    help_text="Sanitized provider failures by provider.",
    metric_type="counter",
)
metrics.describe(
    "ingestion_jobs_total",
    help_text="Ingestion jobs by terminal status or retry outcome.",
    metric_type="counter",
)
metrics.describe(
    "ingestion_queue_messages_total",
    help_text="Queue actions by result.",
    metric_type="counter",
)
metrics.describe(
    "ingestion_job_duration_seconds",
    help_text="Worker ingestion attempt duration by outcome.",
    metric_type="histogram",
)
