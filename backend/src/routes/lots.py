from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from src.cache import write_allowed
from src.enums import Role
from src.errors import Problem
from src.principal import current_user, require
from src.schemas.lots import LotDetail, LotListItem, RenumberRequest, RenumberResult
from src.services import lots as lots_service

router = APIRouter(prefix="/lots", tags=["Physical lot identity"])


@router.get("", response_model=list[LotListItem])
def list_lots(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return lots_service.list_lots(limit, offset)


@router.get("/{fingerprint}", response_model=LotDetail)
def lot_detail(
    fingerprint: Annotated[str, Path(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")],
    _user=Depends(current_user),
):
    return lots_service.detail(fingerprint)


@router.get("/{fingerprint}/numbering")
def lot_numbering(
    fingerprint: Annotated[str, Path(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")],
    _user=Depends(current_user),
):
    return lots_service.numbering(fingerprint)


@router.post("/{fingerprint}/renumber", response_model=RenumberResult, status_code=201)
def renumber_lot(
    payload: RenumberRequest,
    fingerprint: Annotated[str, Path(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")],
    user=Depends(require(Role.ANALYST)),
):
    if not write_allowed(f"ingest:{user['id']}", 12):
        raise Problem(429, "ingest_limited", "Ingestion quota reached.")
    return lots_service.renumber_and_import(
        fingerprint, payload.start_station, user["id"], payload.name
    )
