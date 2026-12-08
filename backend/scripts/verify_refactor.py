"""Reproducible acceptance check for the Solo-BingwuYear-11 handoff refactor.

Runs entirely in-process (no PostgreSQL/Redis/HTTP):

1. Same 180-piece Q8 lot under every one of the five starting stations (and
   shuffled row order) keeps the admission verdict, metric, per-coupon grades
   and the canonical original review codes.
2. The stratified validator allocates by whole-batch grade shares; all three
   grades are represented by default; the rare-grade conflict is resolved by
   an explicit policy with under-sampled grades reported.
3. The late-retest guard distinguishes handed-over (frozen readback) from
   not-yet-handed lots (re-adjudication).
4. 32-way concurrent readback meets the P95 <= 2000 ms budget.

Run from ``backend/``:  python scripts/verify_refactor.py
"""
from __future__ import annotations

import random
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from src.domain import grading, readback, retest, sampling, stations  # noqa: E402
from src.domain.fixture import sample_rows  # noqa: E402
from src.domain.identity import coupon_map, lot_fingerprint  # noqa: E402

EXPECTED_REVIEW = [
    "mat-lot-fu-005", "mat-lot-fu-033", "mat-lot-fu-059", "mat-lot-fu-060",
    "mat-lot-fu-086", "mat-lot-fu-113", "mat-lot-fu-114", "mat-lot-fu-167",
    "mat-lot-fu-168",
]
failures: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    print(f"[{'PASS' if condition else 'FAIL'}] {name} {detail}")
    if not condition:
        failures.append(name)


def main() -> int:
    rows = sample_rows()
    cmap = coupon_map(rows)
    fp = lot_fingerprint(rows)
    base = grading.grade_lot(rows, 2.0, policy="representative_first",
                            fingerprint=fp, original_by_key=cmap, canonical_rows=rows)
    check("canonical Q8 lot eligible", base["handoff"]["eligible"] is True,
          f"metric={base['handoff']['observed']}")
    check("canonical review codes are the nine originals",
          base["handoff"]["review_ids"] == EXPECTED_REVIEW)

    base_grades = {r["coupon_key"]: r["texture_grade"] for r in base["records"]}
    for start in range(5):
        rotated = stations.rotate_numbering(rows, start)
        result = grading.grade_lot(rotated.rows, 2.0, policy="representative_first",
                                   fingerprint=fp, original_by_key=cmap)
        shuffled = list(rotated.rows)
        random.Random(100 + start).shuffle(shuffled)
        shuffled_result = grading.grade_lot(shuffled, 2.0, policy="representative_first",
                                            fingerprint=fp, original_by_key=cmap)
        grades_same = all(
            r["texture_grade"] == base_grades[r["coupon_key"]] for r in result["records"]
        )
        check(
            f"start-station {start}: verdict/metric/review/grades invariant (incl. shuffled)",
            (result["handoff"]["eligible"] == base["handoff"]["eligible"]
             and result["handoff"]["observed"] == base["handoff"]["observed"]
             and result["handoff"]["review_ids"] == EXPECTED_REVIEW
             and shuffled_result["handoff"]["review_ids"] == EXPECTED_REVIEW
             and shuffled_result["handoff"]["observed"] == base["handoff"]["observed"]
             and grades_same),
            f"metric={result['handoff']['observed']}",
        )

    # Rare-grade conflict: 165 / 13 / 2 with a 36-seat validation sample.
    populations = {1: 165, 2: 13, 3: 2}
    keys = {g: [f"g{g}-{i}" for i in range(c)] for g, c in populations.items()}
    rep = sampling.build_sample_plan(populations, keys, 36, "representative_first", fingerprint="rare")
    prop = sampling.build_sample_plan(populations, keys, 36, "proportional", fingerprint="rare")
    rep_alloc = {a["grade"]: a["allocated"] for a in rep["allocations"]}
    prop_alloc = {a["grade"]: a["allocated"] for a in prop["allocations"]}
    check("representative policy keeps all three grades",
          rep["omitted_grades"] == [] and rep_alloc == {1: 31, 2: 4, 3: 1}, str(rep_alloc))
    check("representative policy names under-sampled abundant grade",
          rep["under_sampled_grades"] == [1] and "少抽2片" in rep["resolution_note"])
    check("proportional policy side omits rare grade 3",
          prop["omitted_grades"] == [3] and prop_alloc == {1: 33, 2: 3, 3: 0}, str(prop_alloc))
    check("conflict report carries the admission-assessment hook",
          "admission_assessment" in base and "conflict" in base["sampling"]
          and isinstance(base["admission_assessment"]["sampling_conflict"], bool))

    # Late retest guard.
    check("un-handed lot -> rejudge",
          retest.classify_retest(lot_status="registered")["disposition"] == "rejudged")
    check("handed-over lot -> frozen readback",
          retest.classify_retest(lot_status="handed_over", issued_run_id="r1")["disposition"]
          == "frozen_readback")

    # 32-way concurrent readback P95.
    ids = [f"mat-lot-fu-{i + 1:03d}" for i in range(32)]
    store = readback.InMemoryReadbackStore({oid: {"original_id": oid} for oid in ids},
                                          delay_seconds=0.004)
    report = readback.concurrent_readback(ids, store, workers=32)
    check("32-way readback all found", report["found"] == 32)
    check("32-way readback P95 <= 2000 ms",
          report["latency"]["p95_ms"] <= readback.P95_BUDGET_MS,
          f"p95={report['latency']['p95_ms']:.2f}ms")

    print("\n" + ("ALL REFACTOR ACCEPTANCE CHECKS PASSED" if not failures
                  else f"FAILURES: {failures}"))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
