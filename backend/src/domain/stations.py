"""Five rotating coating stations and start-station renumbering.

The line has five 覆纹工位 that feed coupons in a fixed cyclic order.  The
canonical numbering starts at station 1: production slot ``i`` (0-based feed
sequence) carries the original code ``...-{i+1:03d}`` and is served by station
``i % 5``.

When the same physical batch is renumbered after choosing a *different starting
station*, only the label rotation changes.  For a new start station ``s``
(0-based), the physical slot ``i`` receives sequence number
``((i - s) mod n) + 1``.  The measurement rows themselves never move.

The content-based identity in :mod:`src.domain.identity` is the authoritative
link between old and new labels; this module provides the explicit station
math and a reproducible renumbering operation used by the lot API and the
verification script.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

STATION_COUNT = 5
DEFAULT_ID_PREFIX = "mat-lot-fu"
DEFAULT_ID_WIDTH = 3


@dataclass(frozen=True)
class NumberingLink:
    """One physical coupon's labels under the two start stations."""

    slot: int
    station: int
    original_id: str
    new_id: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "slot": self.slot,
            "station": self.station + 1,  # human-facing 1-based station number
            "station_index": self.station,
            "original_id": self.original_id,
            "new_id": self.new_id,
        }


@dataclass(frozen=True)
class RotatedNumbering:
    rows: list[dict[str, Any]]
    links: list[NumberingLink]
    start_station: int
    station_count: int

    @property
    def mapping(self) -> dict[str, str]:
        """``new_id -> original_id``."""
        return {link.new_id: link.original_id for link in self.links}

    @property
    def inverse_mapping(self) -> dict[str, str]:
        """``original_id -> new_id``."""
        return {link.original_id: link.new_id for link in self.links}

    def links_as_dicts(self) -> list[dict[str, Any]]:
        return [link.as_dict() for link in self.links]


def station_of_slot(slot: int, station_count: int = STATION_COUNT) -> int:
    """0-based station serving production slot ``slot``."""
    return slot % station_count


def rotated_sequence(slot: int, start_station: int, count: int) -> int:
    """1-based sequence number assigned to ``slot`` under the new start."""
    if not 0 <= start_station < STATION_COUNT:
        raise ValueError(f"start_station must be in 0..{STATION_COUNT - 1}")
    return ((slot - start_station) % count) + 1


def make_id(prefix: str, sequence: int, width: int = DEFAULT_ID_WIDTH) -> str:
    return f"{prefix}-{sequence:0{width}d}"


def infer_prefix(example_id: str, default: str = DEFAULT_ID_PREFIX) -> str:
    """Best-effort recovery of the ``prefix`` part before ``-NNN``."""
    if not example_id:
        return default
    if "-" in example_id:
        head, _, tail = example_id.rpartition("-")
        if tail.isdigit():
            return head
    return example_id


def rotate_numbering(
    rows: Sequence[dict[str, Any]],
    start_station: int,
    *,
    prefix: str | None = None,
    station_count: int = STATION_COUNT,
    width: int = DEFAULT_ID_WIDTH,
) -> RotatedNumbering:
    """Return relabelled copies of ``rows`` rotated to ``start_station``.

    ``rows`` must be in canonical feed-slot order (the original import order
    for the first registration of the lot).  Measurement fields are copied
    unchanged; only ``id`` is rewritten.
    """
    count = len(rows)
    if count == 0:
        raise ValueError("Cannot renumber an empty batch.")
    if not 0 <= start_station < station_count:
        raise ValueError(f"start_station must be in 0..{station_count - 1}")

    resolved_prefix = prefix or infer_prefix(str(rows[0].get("id", "")), DEFAULT_ID_PREFIX)
    rotated_rows: list[dict[str, Any]] = []
    links: list[NumberingLink] = []
    for slot, row in enumerate(rows):
        original_id = str(row["id"])
        sequence = rotated_sequence(slot, start_station, count)
        new_id = make_id(resolved_prefix, sequence, width)
        rotated_rows.append({**row, "id": new_id})
        links.append(
            NumberingLink(
                slot=slot,
                station=station_of_slot(slot, station_count),
                original_id=original_id,
                new_id=new_id,
            )
        )
    return RotatedNumbering(
        rows=rotated_rows,
        links=links,
        start_station=start_station,
        station_count=station_count,
    )


def station_cycle_summary(station_count: int = STATION_COUNT) -> list[dict[str, int]]:
    """Describe the rotating feed cycle for API/documentation consumers."""
    return [{"station": index + 1, "station_index": index, "every_nth_slot": station_count}
            for index in range(station_count)]
