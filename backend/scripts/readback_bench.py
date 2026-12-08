"""32-way concurrent original-number readback benchmark.

Two modes:

* in-process (default): exercises :func:`src.domain.readback.concurrent_readback`
  against an in-memory frozen store; no database or server required.
* HTTP: fires 32 concurrent ``GET /api/manifests/readback/{original_id}``
  requests at a running deployment (API port 19284 directly or gateway 18284)
  and reports client-side P50/P95/MAX against the 2000 ms SLA.

Examples (from ``backend/``):

    python scripts/readback_bench.py
    python scripts/readback_bench.py --http --base-url http://127.0.0.1:19284 \\
        --token "$(curl -s .../api/auth/login ... | jq -r .access_token)" \\
        --ids mat-lot-fu-001,mat-lot-fu-002
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# Allow direct execution: python scripts/readback_bench.py
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from src.domain.readback import (  # noqa: E402
    P95_BUDGET_MS,
    InMemoryReadbackStore,
    concurrent_readback,
    percentile_nearest_rank,
)

CONCURRENCY = 32


def default_ids(count: int = CONCURRENCY) -> list[str]:
    return [f"mat-lot-fu-{i + 1:03d}" for i in range(count)]


def run_in_process(ids: list[str], waves: int) -> int:
    store = InMemoryReadbackStore(
        {oid: {"original_id": oid, "frozen": True, "conclusion": {"eligible": True}}
         for oid in ids}
    )
    worst_p95 = 0.0
    for wave in range(1, waves + 1):
        report = concurrent_readback(ids, store, workers=CONCURRENCY)
        stats = report["latency"]
        worst_p95 = max(worst_p95, stats["p95_ms"])
        print(f"[in-process wave {wave}] found={report['found']}/{report['requested']} "
              f"p50={stats['p50_ms']:.3f}ms p95={stats['p95_ms']:.3f}ms "
              f"max={stats['max_ms']:.3f}ms wall={stats['wall_ms']:.2f}ms")
    ok = worst_p95 <= P95_BUDGET_MS
    print(f"P95 budget {P95_BUDGET_MS:.0f}ms across {waves} waves: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def _http_get(base_url: str, token: str, original_id: str,
              timeout: float) -> tuple[int, float, str | None]:
    url = f"{base_url.rstrip('/')}/api/manifests/readback/{original_id}"
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read()
            return response.status, (time.perf_counter() - started) * 1000.0, None
    except urllib.error.HTTPError as error:  # type: ignore[attr-defined]
        return error.code, (time.perf_counter() - started) * 1000.0, f"HTTP {error.code}"
    except Exception as error:  # noqa: BLE001
        return 0, (time.perf_counter() - started) * 1000.0, f"{type(error).__name__}: {error}"


def run_http(base_url: str, token: str, ids: list[str], waves: int, timeout: float) -> int:
    if not token:
        print("ERROR: --token is required for --http mode (log in via /api/auth/login).")
        return 2
    worst_p95 = 0.0
    all_status_ok = True
    for wave in range(1, waves + 1):
        outcomes: list[tuple[int, float]] = []
        errors: list[str] = []
        wall_start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=CONCURRENCY, thread_name_prefix="rb-http") as pool:
            for status, latency, error in pool.map(
                lambda oid: _http_get(base_url, token, oid, timeout), ids
            ):
                outcomes.append((status, latency))
                if error:
                    errors.append(error)
        wall_ms = (time.perf_counter() - wall_start) * 1000.0
        latencies = sorted(latency for _status, latency in outcomes)
        statuses = {status for status, _latency in outcomes}
        wave_ok = statuses == {200} and not errors
        all_status_ok = all_status_ok and wave_ok
        p95 = percentile_nearest_rank(latencies, 95) or 0.0
        p50 = percentile_nearest_rank(latencies, 50) or 0.0
        worst_p95 = max(worst_p95, p95)
        print(f"[http wave {wave}] statuses={sorted(statuses)} p50={p50:.2f}ms "
              f"p95={p95:.2f}ms max={latencies[-1]:.2f}ms wall={wall_ms:.1f}ms errors={len(errors)}")
        if errors:
            print("  first errors:", errors[:3])
    sla_ok = worst_p95 <= P95_BUDGET_MS
    print(f"HTTP P95 budget {P95_BUDGET_MS:.0f}ms; worst p95={worst_p95:.2f}ms; "
          f"all requests 200={all_status_ok}: {'PASS' if sla_ok and all_status_ok else 'FAIL'}")
    return 0 if sla_ok and all_status_ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="32-way readback P95 benchmark")
    parser.add_argument("--http", action="store_true", help="Benchmark a live HTTP deployment")
    parser.add_argument("--base-url", default="http://127.0.0.1:19284",
                        help="API base URL (use 18284 for the nginx gateway)")
    parser.add_argument("--token", default="", help="Bearer access token for HTTP mode")
    parser.add_argument("--ids", default="", help="Comma-separated original piece numbers")
    parser.add_argument("--waves", type=int, default=3, help="Number of 32-request waves")
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args(argv)

    ids = [item.strip() for item in args.ids.split(",") if item.strip()] or default_ids()
    if len(ids) < CONCURRENCY:
        ids = (ids + default_ids())[:CONCURRENCY]
    print(json.dumps({"concurrency": CONCURRENCY, "requests_per_wave": len(ids),
                      "waves": args.waves, "mode": "http" if args.http else "in-process"},
                     ensure_ascii=False))
    if args.http:
        return run_http(args.base_url, args.token, ids, args.waves, args.timeout)
    return run_in_process(ids, args.waves)


if __name__ == "__main__":
    raise SystemExit(main())
