"""Concurrent original-number readback core.

Already-issued manifests are frozen per original piece number.  The HTTP layer
serves one indexed lookup per request; this module provides the storage-neutral
fan-out used by the batch endpoint, the load benchmark and the P95 regression
test.  The acceptance contract is 32 concurrent read paths with P95 <= 2000 ms.
"""
from __future__ import annotations

import math
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Protocol, Sequence

CONCURRENCY = 32
P95_BUDGET_MS = 2000.0


class ReadbackStore(Protocol):
    def get_frozen(self, original_id: str) -> dict[str, Any] | None:
        """Return the frozen conclusion for one original piece number."""


class InMemoryReadbackStore:
    """Deterministic in-process store for tests and the standalone bench."""

    def __init__(self, records: dict[str, dict[str, Any]] | None = None, delay_seconds: float = 0.0):
        self._records: dict[str, dict[str, Any]] = dict(records or {})
        self.delay_seconds = delay_seconds

    def put(self, original_id: str, conclusion: dict[str, Any]) -> None:
        self._records[original_id] = conclusion

    def get_frozen(self, original_id: str) -> dict[str, Any] | None:
        if self.delay_seconds:
            time.sleep(self.delay_seconds)
        return self._records.get(original_id)


def percentile_nearest_rank(values: Sequence[float], percent: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(percent / 100.0 * len(ordered)))
    return ordered[rank - 1]


def summarize_latencies(latencies_ms: Sequence[float]) -> dict[str, float]:
    if not latencies_ms:
        return {"count": 0, "p50_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0, "mean_ms": 0.0}
    return {
        "count": len(latencies_ms),
        "p50_ms": round(percentile_nearest_rank(latencies_ms, 50), 4),
        "p95_ms": round(percentile_nearest_rank(latencies_ms, 95), 4),
        "max_ms": round(max(latencies_ms), 4),
        "mean_ms": round(sum(latencies_ms) / len(latencies_ms), 4),
    }


def concurrent_readback(
    keys: Sequence[str],
    store: ReadbackStore | Callable[[str], dict[str, Any] | None],
    *,
    workers: int = CONCURRENCY,
) -> dict[str, Any]:
    """Read every ``key`` through ``workers`` threads and measure latency.

    ``store`` may be a :class:`ReadbackStore` or a plain callable.  Each call's
    latency is measured around the individual lookup; the returned P95 is the
    per-read latency percentile used by the SLA check.
    """
    lookup = store.get_frozen if hasattr(store, "get_frozen") else store
    latencies: list[float] = []
    results: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    errors: dict[str, str] = {}
    wall_start = time.perf_counter()

    def one(key: str) -> tuple[str, dict[str, Any] | None, float]:
        started = time.perf_counter()
        try:
            payload = lookup(key)
        except Exception as error:  # surface per-key without cancelling the fan-out
            elapsed = (time.perf_counter() - started) * 1000.0
            errors[key] = f"{type(error).__name__}: {error}"
            return key, None, elapsed
        elapsed = (time.perf_counter() - started) * 1000.0
        return key, payload, elapsed

    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="readback") as pool:
        for key, payload, elapsed in pool.map(one, list(keys)):
            latencies.append(elapsed)
            if payload is None:
                missing.append(key)
            else:
                results[key] = payload

    wall_ms = (time.perf_counter() - wall_start) * 1000.0
    stats = summarize_latencies(latencies)
    stats["wall_ms"] = round(wall_ms, 4)
    stats["workers"] = workers
    stats["budget_ms"] = P95_BUDGET_MS
    stats["p95_within_budget"] = bool(stats["p95_ms"] <= P95_BUDGET_MS)
    return {
        "workers": workers,
        "requested": len(keys),
        "found": len(results),
        "missing": sorted(missing),
        "errors": errors,
        "latency": stats,
        "results": results,
    }
