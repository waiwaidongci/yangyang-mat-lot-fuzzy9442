import random

import pytest

from src.domain import grading, stations
from src.domain.identity import coupon_map, lot_fingerprint
from src.domain.fixture import sample_rows

EXPECTED_REVIEW_IDS = [
    "mat-lot-fu-005", "mat-lot-fu-033", "mat-lot-fu-059", "mat-lot-fu-060",
    "mat-lot-fu-086", "mat-lot-fu-113", "mat-lot-fu-114", "mat-lot-fu-167",
    "mat-lot-fu-168",
]


@pytest.fixture(scope="module")
def base_result():
    rows = sample_rows()
    cmap = coupon_map(rows)
    result = grading.grade_lot(
        rows, 2.0, policy="representative_first",
        fingerprint=lot_fingerprint(rows), original_by_key=cmap, canonical_rows=rows,
    )
    return rows, cmap, result


def test_canonical_lot_is_admissible_with_original_review_codes(base_result):
    _rows, _cmap, result = base_result
    handoff = result["handoff"]
    assert handoff["eligible"] is True
    assert handoff["review_ids"] == EXPECTED_REVIEW_IDS
    assert handoff["review_id_basis"] == "canonical_original_number"
    assert result["metrics"]["holdout_mean_distance"] <= 0.52
    # The reformed stratified sample keeps the legacy id-stride metric as a comparison.
    legacy = result["admission_assessment"]["legacy_id_stride_canonical_numbering"]
    assert legacy["metric"] == pytest.approx(0.352065, abs=1e-6)
    assert legacy["eligible"] is True


@pytest.mark.parametrize("start", range(5))
def test_rotation_keeps_verdict_and_review_codes(base_result, start):
    base_rows, cmap, base = base_result
    rotated = stations.rotate_numbering(base_rows, start)
    result = grading.grade_lot(
        rotated.rows, 2.0, policy="representative_first",
        fingerprint=base["identity"]["lot_fingerprint"], original_by_key=cmap,
    )
    assert result["identity"]["lot_fingerprint"] == base["identity"]["lot_fingerprint"]
    assert result["handoff"]["observed"] == base["handoff"]["observed"]
    assert result["handoff"]["eligible"] == base["handoff"]["eligible"]
    assert result["handoff"]["review_ids"] == EXPECTED_REVIEW_IDS

    base_grades = {r["coupon_key"]: r["texture_grade"] for r in base["records"]}
    for record in result["records"]:
        assert record["texture_grade"] == base_grades[record["coupon_key"]]
        assert record["original_id"] in EXPECTED_REVIEW_IDS or record["review"] is False


def test_shuffled_renumbered_rows_are_invariant(base_result):
    base_rows, cmap, base = base_result
    rotated = stations.rotate_numbering(base_rows, 2)
    shuffled = list(rotated.rows)
    random.Random(4242).shuffle(shuffled)
    result = grading.grade_lot(
        shuffled, 2.0, policy="representative_first",
        fingerprint=base["identity"]["lot_fingerprint"], original_by_key=cmap,
    )
    assert result["handoff"]["observed"] == base["handoff"]["observed"]
    assert result["handoff"]["review_ids"] == EXPECTED_REVIEW_IDS


def test_proportional_policy_also_stable_under_rotation():
    rows = sample_rows()
    cmap = coupon_map(rows)
    fp = lot_fingerprint(rows)
    base = grading.grade_lot(rows, 2.0, policy="proportional", fingerprint=fp, original_by_key=cmap)
    rotated = stations.rotate_numbering(rows, 4).rows
    again = grading.grade_lot(rotated, 2.0, policy="proportional", fingerprint=fp, original_by_key=cmap)
    assert again["handoff"]["observed"] == base["handoff"]["observed"]
    assert again["handoff"]["eligible"] == base["handoff"]["eligible"]
    assert again["handoff"]["review_ids"] == base["handoff"]["review_ids"]


def test_report_documents_sampling_choice_and_admission_assessment(base_result):
    _rows, _cmap, result = base_result
    plan = result["sampling"]
    assert plan["policy"] == "representative_first"
    assert "resolution_note" in plan and plan["resolution_note"]
    assessment = result["admission_assessment"]
    assert assessment["threshold"] == 0.52
    assert {"primary", "alternative", "legacy_id_stride_current_numbering",
            "legacy_id_stride_canonical_numbering"} <= set(assessment)
    assert isinstance(assessment["sampling_conflict_changes_admission"], bool)


def test_grade_lot_rejects_too_few_rows():
    with pytest.raises(ValueError):
        grading.grade_lot([{"id": "a", "dry_grip": 0.4, "wet_grip": 0.2,
                            "relief_mm": 0.4, "recovery_pct": 70.0}])
