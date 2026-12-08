import time

from src.domain import readback


def test_percentile_nearest_rank():
    assert readback.percentile_nearest_rank(list(range(1, 33)), 95) == 31
    assert readback.percentile_nearest_rank([], 95) is None


def test_32_way_concurrent_readback_p95_within_budget():
    store = readback.InMemoryReadbackStore(
        {f"ORIG-{i:03d}": {"original_id": f"ORIG-{i:03d}", "conclusion": {"ok": True}}
         for i in range(200)}
    )
    keys = [f"ORIG-{i:03d}" for i in range(32)]
    report = readback.concurrent_readback(keys, store, workers=32)
    assert report["workers"] == 32
    assert report["requested"] == 32
    assert report["found"] == 32
    assert report["missing"] == []
    assert report["latency"]["p95_ms"] <= readback.P95_BUDGET_MS
    assert report["latency"]["p95_within_budget"] is True


def test_32_way_readback_with_simulated_storage_latency():
    keys = [f"K-{i}" for i in range(32)]
    store = readback.InMemoryReadbackStore({k: {"v": i} for i, k in enumerate(keys)},
                                           delay_seconds=0.004)
    p95s = []
    for _ in range(5):
        report = readback.concurrent_readback(keys, store, workers=32)
        assert report["found"] == 32
        p95s.append(report["latency"]["p95_ms"])
    assert max(p95s) <= 2000.0
    # Parallel fan-out keeps wall time far below serial 32 * 4ms.
    assert report["latency"]["wall_ms"] < 1000.0


def test_missing_keys_are_reported_not_raised():
    store = readback.InMemoryReadbackStore({"A": {"x": 1}})
    report = readback.concurrent_readback(["A", "B", "C"], store, workers=32)
    assert report["found"] == 1
    assert sorted(report["missing"]) == ["B", "C"]
