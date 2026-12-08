import pytest

from src.domain import retest


def test_unhanded_lot_is_rejudged():
    decision = retest.classify_retest(lot_status="registered", issued_run_id=None)
    assert decision["disposition"] == retest.DISPOSITION_REJUDGE
    assert "尚未交接" in decision["reason"]


def test_handed_over_lot_is_frozen():
    decision = retest.classify_retest(lot_status="handed_over", issued_run_id="run-1")
    assert decision["disposition"] == retest.DISPOSITION_FROZEN
    assert "原编号回读原结论" in decision["reason"]


def test_approved_release_even_without_status_is_frozen():
    decision = retest.classify_retest(has_approved_release=True)
    assert decision["disposition"] == retest.DISPOSITION_FROZEN


def _row(cid, dry=0.4, wet=0.2, relief=0.4, recovery=73.0):
    return {"id": cid, "dry_grip": dry, "wet_grip": wet, "relief_mm": relief,
            "recovery_pct": recovery}


def test_merge_by_accumulated_label_map():
    rows = [_row("new-1"), _row("new-2", dry=0.9, relief=1.4, recovery=90.0)]
    merged = retest.merge_retest_readings(
        rows,
        {"ORIG-1": {"dry_grip": 0.41, "wet_grip": 0.22, "relief_mm": 0.42, "recovery_pct": 74.0}},
        label_to_original={"new-1": "ORIG-1", "new-2": "ORIG-2"},
    )
    assert merged[0]["dry_grip"] == 0.41
    assert merged[0]["recovery_pct"] == 74.0
    # Untouched coupon stays identical.
    assert merged[1]["dry_grip"] == 0.9


def test_merge_by_content_key_map():
    from src.domain.identity import coupon_key
    rows = [_row("mat-lot-fu-001"), _row("mat-lot-fu-002", dry=0.9, relief=1.4, recovery=90.0)]
    original_to_key = {"ORIG-1": coupon_key(rows[0])}
    merged = retest.merge_retest_readings(
        rows,
        {"ORIG-1": {"dry_grip": 0.42, "wet_grip": 0.23, "relief_mm": 0.43, "recovery_pct": 75.0}},
        original_to_coupon_key=original_to_key,
    )
    assert merged[0]["dry_grip"] == 0.42


def test_merge_unknown_original_raises():
    with pytest.raises(ValueError):
        retest.merge_retest_readings(
            [_row("a")],
            {"GHOST": {"dry_grip": 0.41, "wet_grip": 0.22, "relief_mm": 0.42, "recovery_pct": 74.0}},
        )
