"""Late-arriving retest records: adjudication guard and row merge.

Business rule (改造要求): a late retest record may only trigger re-adjudication
of a batch that has **not** yet been handed over.  Once an approved release
manifest has been issued, the published list is frozen and downstream
readback by original number always returns the original conclusion; the late
record is recorded but never mutates the issued artifact.
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence

from src.domain.identity import CHANNELS, coupon_key

DISPOSITION_REJUDGE = "rejudged"
DISPOSITION_FROZEN = "frozen_readback"
DISPOSITION_IGNORED = "ignored"

HANDED_OVER_STATUSES = {"handed_over"}


def is_handed_over(*, lot_status: str | None = None, issued_run_id: Any = None,
                   has_approved_release: bool = False) -> bool:
    """A lot is handed over once an approved release manifest exists."""
    return (
        has_approved_release
        or bool(issued_run_id)
        or (lot_status in HANDED_OVER_STATUSES)
    )


def classify_retest(*, lot_status: str | None = None, issued_run_id: Any = None,
                    has_approved_release: bool = False) -> dict[str, str]:
    """Return the disposition decision and the Chinese reason for a late record."""
    if is_handed_over(lot_status=lot_status, issued_run_id=issued_run_id,
                      has_approved_release=has_approved_release):
        return {
            "disposition": DISPOSITION_FROZEN,
            "reason": (
                "该实物批次已交接并签发清单；晚到复测记录不重判、不改写已发清单，"
                "按原编号回读原结论。"
            ),
        }
    return {
        "disposition": DISPOSITION_REJUDGE,
        "reason": "批次尚未交接，晚到复测记录并入实物观测并重新分级交接判定。",
    }


def merge_retest_readings(
    rows: Sequence[Mapping[str, Any]],
    updates_by_original_id: Mapping[str, Mapping[str, float]],
    label_to_original: Mapping[str, str] | None = None,
    original_to_coupon_key: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Return copies of ``rows`` with retest measurements merged by original id.

    Matching priority:

    1. ``label_to_original`` maps the row's current ``id`` to its canonical
       original number (the accumulated numbering map of the physical lot);
    2. ``original_to_coupon_key`` maps original ids to the original content key,
       matched against each row's :func:`coupon_key` (works for unchanged
       measurements);
    3. direct match of the row ``id`` with the original id.

    Every updated original id must resolve to exactly one row.
    """
    merged = [dict(row) for row in rows]
    index_by_id = {str(row["id"]): position for position, row in enumerate(merged)}
    index_by_key = {coupon_key(row): position for position, row in enumerate(merged)}

    for original_id, readings in updates_by_original_id.items():
        target: int | None = None
        if label_to_original:
            for current_id, canonical in label_to_original.items():
                if canonical == original_id and current_id in index_by_id:
                    target = index_by_id[current_id]
                    break
        if target is None and original_to_coupon_key:
            key = original_to_coupon_key.get(original_id)
            if key is not None and key in index_by_key:
                target = index_by_key[key]
        if target is None and original_id in index_by_id:
            target = index_by_id[original_id]
        if target is None:
            raise ValueError(f"Retest original id {original_id!r} cannot be matched to a batch coupon.")
        clean = {field: float(readings[field]) for field in CHANNELS}
        merged[target].update(clean)
    return merged
