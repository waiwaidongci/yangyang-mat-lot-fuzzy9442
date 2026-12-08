from typing import Annotated

from fastapi import APIRouter, Depends, Query

from src.cache import client
from src.database import pool
from src.domain import contract, decision, sampling, stations
from src.enums import Role
from src.models import audit
from src.principal import require


router = APIRouter(tags=["Operations"])


@router.get("/healthz")
def health():
    with pool.connection() as conn:
        conn.execute("SELECT 1").fetchone()
    client.ping()
    return {"status": "healthy", "project": contract.SLUG, "postgres": "ready", "redis": "ready"}


@router.get("/api/workflow")
def workflow():
    return {
        "project": contract.SLUG, "title": contract.TITLE, "method": contract.METHOD,
        "team": contract.TEAM, "workflow": contract.WORKFLOW, "downstream": contract.DOWNSTREAM,
        "resource": f"/api/{contract.RESOURCE}", "sample_file": contract.SAMPLE_FILE,
        "observation": contract.Observation.model_json_schema(),
        "parameters": contract.Parameters.model_json_schema(),
        "handoff_rule": decision.RULE,
        "station_rotation": {
            "station_count": stations.STATION_COUNT,
            "feed_cycle": [item["station"] for item in stations.station_cycle_summary()],
            "renumber_rule": "same physical coupons; only the starting station label rotation changes",
        },
        "validation_sampling": {
            "policies": list(sampling.POLICIES),
            "default_policy": sampling.DEFAULT_POLICY,
            "default_ratio": sampling.DEFAULT_SAMPLE_RATIO,
            "min_sample_size": sampling.MIN_SAMPLE_SIZE,
            "grade_count": 3,
            "conflict_rule": (
                "Proportional allocation and one-representative-per-grade can conflict for a rare "
                "grade; the run report records the chosen side, under-sampled/omitted grades and "
                "the admission delta between policies and the legacy id-stride holdout."
            ),
        },
        "late_retest_rule": (
            "Late retest records only re-adjudicate lots not yet handed over; issued manifests are "
            "frozen and read back by original number."
        ),
        "readback_sla": {"concurrency": 32, "p95_max_ms": 2000},
    }


@router.get("/api/audit")
def recent_audit(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    _user=Depends(require(Role.REVIEWER)),
):
    with pool.connection() as conn:
        return audit.recent(conn, limit)
