"""Frozen-manifest readback by original piece number."""
from src.database import pool
from src.errors import Problem
from src.models import manifests as manifests_model


def _serialize(row) -> dict:
    return {
        "original_id": row["original_id"],
        "lot_fingerprint": row["lot_fingerprint"],
        "run_id": str(row["run_id"]),
        "manifest_id": str(row["id"]),
        "issued_at": row["issued_at"],
        "run_state": row["run_state"],
        "verdict": row["verdict"],
        "reviewer": row["reviewer"],
        "conclusion": row["conclusion"],
        # Convenience: the frozen per-piece verdict fields at top level too.
        "texture_grade": row["conclusion"].get("texture_grade") if row["conclusion"] else None,
        "review": row["conclusion"].get("review") if row["conclusion"] else None,
        "handoff_eligible": (
            row["conclusion"].get("handoff", {}).get("eligible") if row["conclusion"] else None
        ),
    }


def read_original(original_id: str, lot_fingerprint: str | None = None) -> dict:
    """Read the frozen original conclusion for one original piece number.

    This path never recomputes grading and never touches late retest records.
    """
    with pool.connection() as conn:
        row = manifests_model.get_by_original(conn, original_id, lot_fingerprint)
    if row is None:
        raise Problem(
            404, "manifest_original_missing",
            f"No issued manifest found for original piece number {original_id!r}.",
        )
    return _serialize(row)


def read_batch(ids: list[str], lot_fingerprint: str | None = None) -> dict:
    """Batch readback used by the concurrent fan-out / bulk endpoint."""
    unique_ids = list(dict.fromkeys(ids))
    with pool.connection() as conn:
        rows = manifests_model.get_many_by_originals(conn, unique_ids, lot_fingerprint)
    items = [_serialize(row) for row in rows]
    found = {item["original_id"] for item in items}
    missing = [original_id for original_id in unique_ids if original_id not in found]
    return {
        "requested": len(unique_ids),
        "found": len(items),
        "missing": missing,
        "items": items,
    }
