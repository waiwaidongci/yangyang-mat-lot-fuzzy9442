from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from src.cache import write_allowed
from src.enums import Role
from src.errors import Problem
from src.principal import current_user, require
from src.schemas.retests import RetestInput, RetestRecordItem, RetestSubmitResult
from src.services import retests as retests_service

router = APIRouter(prefix="/retest-records", tags=["Late retest records"])


@router.post("", response_model=RetestSubmitResult, status_code=201)
def submit_retest(
    data: RetestInput,
    user=Depends(require(Role.ANALYST)),
):
    if not write_allowed(f"retest:{user['id']}", 20):
        raise Problem(429, "retest_limited", "Retest intake quota reached.")
    return retests_service.submit(data, user["id"])


@router.get("", response_model=list[RetestRecordItem])
def list_retests(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return retests_service.list_records(limit, offset)


@router.get("/{record_id}", response_model=RetestRecordItem)
def read_retest(record_id: UUID, _user=Depends(current_user)):
    return retests_service.get_record(record_id)
