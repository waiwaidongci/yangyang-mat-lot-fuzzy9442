"""Physical-lot identity that survives station-rotation renumbering.

The incident in *Solo-BingwuYear-11*: the same 180 physical coupons were
re-numbered after changing the starting one of the five rotating coating
stations.  The old pipeline keyed every decision off the import ``id`` (dataset
checksum, id-sorted holdout stride, review ids), so the relabel changed the
admission verdict and the review piece numbers.

This module separates two identities:

* ``coupon_key`` — a content fingerprint of the four measurements of one
  physical coupon.  It is independent of the printed/imported label.
* ``lot_fingerprint`` — an order-independent fingerprint of the whole
  physical batch (the sorted multiset of coupon keys plus the row count).

Two imports of the same physical lot therefore resolve to the same
fingerprint even when labels are rotated and/or rows are reordered.  The
first-seen import's ``id`` becomes the canonical *original number*
(``原编号``) used on frozen manifests and readback.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence

CHANNELS = ("dry_grip", "wet_grip", "relief_mm", "recovery_pct")

COUPON_KEY_VERSION = "mat-coupon-key-v1"
LOT_FINGERPRINT_VERSION = "mat-lot-fingerprint-v1"
KEY_DIGEST_LENGTH = 64


class IdentityError(ValueError):
    """Raised when rows claimed to be the same physical lot do not match."""


def canonical_measurements(row: Mapping) -> tuple[float, ...]:
    """Round-trip-stable measurement tuple in the fixed channel order.

    Nine decimals are far below the measurement noise scale (channel stddev is
    >= 0.03) while keeping identity keys stable across JSONB round trips.
    """
    return tuple(round(float(row[field]), 9) for field in CHANNELS)


def coupon_key(row: Mapping) -> str:
    payload = json.dumps(
        list(canonical_measurements(row)), separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(f"{COUPON_KEY_VERSION}|{payload}".encode("utf-8")).hexdigest()


def lot_fingerprint(rows: Sequence[Mapping]) -> str:
    """Order-independent fingerprint of a physical batch."""
    keys = sorted(coupon_key(row) for row in rows)
    payload = f"{LOT_FINGERPRINT_VERSION}|n={len(rows)}|" + ",".join(keys)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def coupon_map(rows: Sequence[Mapping]) -> dict[str, str]:
    """Map ``coupon_key -> imported id`` for an import.

    For the first (canonical) import these ids are the original numbers.
    """
    mapping: dict[str, str] = {}
    for row in rows:
        key = coupon_key(row)
        if key in mapping:
            raise IdentityError("Two rows in the batch have identical measurements; physical coupons must be distinguishable.")
        mapping[key] = str(row["id"])
    return mapping


def match_numbering(base_rows: Sequence[Mapping], renamed_rows: Sequence[Mapping]) -> dict[str, str]:
    """Map every renamed-row id to the matching base (original) id.

    Matching is by measurement content, so it works for any station rotation,
    any label template and any row ordering.  Raises :class:`IdentityError` if
    the two files are not the same physical batch.
    """
    base_by_key: dict[str, str] = {}
    for row in base_rows:
        key = coupon_key(row)
        if key in base_by_key:
            raise IdentityError("The canonical batch contains duplicate coupon measurements.")
        base_by_key[key] = str(row["id"])

    mapping: dict[str, str] = {}
    for row in renamed_rows:
        key = coupon_key(row)
        if key not in base_by_key:
            raise IdentityError(
                f"Renumbered batch contains a coupon ({row.get('id')}) whose measurements are absent "
                "from the canonical physical lot."
            )
        new_id = str(row["id"])
        if new_id in mapping:
            raise IdentityError(f"Renumbered ids must be unique; duplicate id {new_id!r}.")
        mapping[new_id] = base_by_key[key]

    if len(mapping) != len(base_by_key):
        raise IdentityError(
            f"Renumbered batch has {len(mapping)} coupons but the canonical lot has {len(base_by_key)}."
        )
    return mapping


def inverse_coupon_map(canonical_coupon_map: Mapping[str, str]) -> dict[str, str]:
    """``original_id -> coupon_key`` from a stored ``coupon_key -> original_id`` map."""
    return {original_id: key for key, original_id in canonical_coupon_map.items()}
