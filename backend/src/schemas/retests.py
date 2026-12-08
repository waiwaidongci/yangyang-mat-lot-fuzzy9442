from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from src.domain.contract import Observation  # reuse the exact measurement ranges


class RetestReadings(BaseModel):
    """Re-measured four channels for one coupon; ranges mirror Observation."""
    model_config = ConfigDict(extra="forbid", strict=True)
    dry_grip: float = Field(ge=0.05, le=2)
    wet_grip: float = Field(ge=0.02, le=1.6)
    relief_mm: float = Field(ge=0.03, le=5)
    recovery_pct: float = Field(ge=0, le=100)


class RetestInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    original_id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    readings: RetestReadings
    note: str = Field(min_length=8, max_length=600)
    lot_fingerprint: str | None = Field(default=None, min_length=64, max_length=64,
                                        pattern=r"^[0-9a-f]{64}$")
    dataset_id: UUID | None = None
    run_id: UUID | None = None
    source: str = Field(default="late_lab", min_length=1, max_length=40,
                        pattern=r"^[a-z0-9_-]+$")


class RetestRecordItem(BaseModel):
    id: UUID
    lot_fingerprint: str
    original_id: str
    coupon_key: str | None = None
    readings: dict[str, float]
    note: str
    source: str
    disposition: str
    created_run_id: UUID | None = None
    arrived_at: datetime
    handled_at: datetime | None = None
    canonical_name: str | None = None


class RetestSubmitResult(BaseModel):
    record: RetestRecordItem
    disposition: str
    reason: str
    run: dict[str, Any] | None = None
    readback: dict[str, Any] | None = None
