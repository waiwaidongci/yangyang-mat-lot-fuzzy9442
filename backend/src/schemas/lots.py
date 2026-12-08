from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class RenumberRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    start_station: int = Field(ge=0, le=4, description="New starting station index (0..4) among the five rotating stations.")
    name: str | None = Field(default=None, min_length=3, max_length=120, pattern=r"^[^/\\]+$")


class NumberingLink(BaseModel):
    slot: int
    station: int
    station_index: int
    original_id: str
    new_id: str


class RenumberResult(BaseModel):
    lot_fingerprint: str
    start_station: int
    station_count: int
    dataset_id: UUID
    dataset_name: str
    dataset_checksum: str
    row_count: int
    renumbered: bool
    mapping: dict[str, str]
    numbering: list[NumberingLink]


class LotListItem(BaseModel):
    fingerprint: str
    canonical_name: str
    station_count: int
    status: str
    canonical_dataset_id: UUID | None = None
    canonical_run_id: UUID | None = None
    issued_run_id: UUID | None = None
    label_count: int | None = None
    created_at: datetime
    updated_at: datetime


class LotDetail(LotListItem):
    coupon_map: dict[str, str]
    label_map: dict[str, str]
    datasets: list[dict[str, Any]]
    runs: list[dict[str, Any]]
    manifest_count: int
