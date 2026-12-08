import json
import logging

from src.database import pool
from src.domain import grading
from src.domain.contract import Parameters
from src.models import audit, datasets, lots as lots_model, runs


logger = logging.getLogger(__name__)


def process_one():
    with pool.connection() as conn:
        job = runs.claim(conn)
        if job is None:
            return False
        dataset = datasets.retrieve(conn, job["dataset_id"])
        lot = None
        canonical_rows = None
        if dataset.get("lot_fingerprint"):
            lot = lots_model.get(conn, dataset["lot_fingerprint"])
            if lot is not None and lot.get("canonical_dataset_id"):
                canonical_dataset = datasets.retrieve(conn, lot["canonical_dataset_id"])
                if canonical_dataset is not None:
                    canonical_rows = canonical_dataset["rows"]
        original_by_key = (lot["coupon_map"] if lot else None)

    report = None
    failure = None
    try:
        parameters = Parameters.model_validate(job["parameters"])
        result = grading.grade_lot(
            dataset["rows"],
            fuzziness=parameters.fuzziness,
            policy=parameters.sampling_policy_value(),
            sample_size=parameters.validation_sample_size,
            fingerprint=dataset.get("lot_fingerprint"),
            original_by_key=original_by_key,
            canonical_rows=canonical_rows,
        )
        records = result["records"]
        if not records or any(set(record) != set(records[0]) for record in records):
            raise ValueError("Calculation returned inconsistent output rows.")

        # Cross-check against the lot's canonical adjudicated run when present:
        # the admission verdict and original review codes must be unchanged for
        # the same physical lot regardless of numbering.
        invariance = {"checked": False}
        if lot is not None and lot.get("canonical_run_id") and str(lot["canonical_run_id"]) != str(job["id"]):
            with pool.connection() as conn:
                canonical_run = runs.retrieve(conn, lot["canonical_run_id"])
            if canonical_run is not None and canonical_run.get("report"):
                old_handoff = canonical_run["report"].get("handoff", {})
                new_handoff = result["handoff"]
                invariance = {
                    "checked": True,
                    "canonical_run_id": str(lot["canonical_run_id"]),
                    "verdict_unchanged": bool(old_handoff.get("eligible")) == bool(new_handoff["eligible"]),
                    "review_codes_unchanged": sorted(old_handoff.get("review_ids", []))
                    == sorted(new_handoff["review_ids"]),
                    "canonical_review_ids": old_handoff.get("review_ids", []),
                    "current_review_ids": new_handoff["review_ids"],
                }

        report = {
            "dataset_sha256": dataset["checksum"],
            "observations": dataset["row_count"],
            "metrics": result["metrics"],
            "diagnostics": result["diagnostics"],
            "handoff": result["handoff"],
            "sampling": result["sampling"],
            "identity": result["identity"],
            "admission_assessment": result["admission_assessment"],
            "invariance": invariance,
            "artifact": {"columns": list(records[0]), "records": records},
        }
        json.dumps(report, allow_nan=False)
    except ValueError as error:
        failure = str(error)[:300]
        report = None
    except Exception:
        logger.exception("Run %s failed", job["id"])
        failure = "Calculation failed. Review the runtime log and submit a new run."
        report = None

    with pool.connection() as conn:
        saved = runs.finish(conn, job["id"], job["claim_token"], report, failure)
        if saved:
            audit.record(conn, job["created_by"], "run.failed" if failure else "run.succeeded",
                         job["id"], {"attempt": job["attempts"]})
            if not failure and dataset.get("lot_fingerprint"):
                lots_model.attach_run(conn, dataset["lot_fingerprint"], job["id"])
    return True
