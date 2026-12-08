from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from src.principal import current_user
from src.schemas.readback import ReadbackBatchInput
from src.services import readback as readback_service

router = APIRouter(prefix="/manifests", tags=["Issued manifest readback"])


@router.get("/readback/{original_id}")
def readback_one(
    original_id: Annotated[str, Path(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")],
    lot: Annotated[str | None, Query(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")] = None,
    _user=Depends(current_user),
):
    """Read the frozen original conclusion by the original piece number."""
    return readback_service.read_original(original_id, lot)


@router.post("/readback/batch")
def readback_batch(data: ReadbackBatchInput, _user=Depends(current_user)):
    return readback_service.read_batch(data.ids, data.lot_fingerprint)
