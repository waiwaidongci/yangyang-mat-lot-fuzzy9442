"""Late retest intake with the handover guard.

Handed-over lots: record the retest and return the frozen original readback;
nothing is recomputed or rewritten.  Not-yet-handed lots: merge the retest
readings into the physical batch (matched by canonical original number),
create a retest dataset on the same lot and enqueue a fresh adjudication run.
"""
from src.cache import wake_worker
from src.database import pool
from src.domain.retest import classify_retest, merge_retest_readings
from src.domain.identity import inverse_coupon_map
from src.errors import Problem
from src.models import audit, datasets as datasets_model
from src.models import lots as lots_model
from src.models import manifests as manifests_model
from src.models import retests as retests_model
from src.models import runs as runs_model
from src.schemas.datasets import DatasetInput
from src.schemas.runs import RunInput
from src.services import datasets as datasets_service
from src.services.readback import _serialize as serialize_manifest


def _resolve_lot(conn, *, lot_fingerprint=None, dataset_id=None, run_id=None,
                  original_id=None):
    if lot_fingerprint:
        lot = lots_model.get(conn, lot_fingerprint)
        if lot is None:
            raise Problem(404, "lot_missing", "Physical lot was not found.")
        return lot
    if dataset_id is not None:
        dataset = datasets_model.retrieve(conn, dataset_id)
        if dataset is None:
            raise Problem(404, "dataset_missing", "Observation batch was not found.")
        if not dataset.get("lot_fingerprint"):
            raise Problem(409, "lot_not_linked", "That dataset is not linked to a physical lot.")
        lot = lots_model.get(conn, dataset["lot_fingerprint"])
        if lot is None:
            raise Problem(404, "lot_missing", "Physical lot was not found.")
        return lot
    if run_id is not None:
        run = runs_model.retrieve(conn, run_id)
        if run is None:
            raise Problem(404, "run_missing", "Run was not found.")
        dataset = datasets_model.retrieve(conn, run["dataset_id"])
        if dataset is None or not dataset.get("lot_fingerprint"):
            raise Problem(409, "lot_not_linked", "The run's dataset is not linked to a physical lot.")
        lot = lots_model.get(conn, dataset["lot_fingerprint"])
        if lot is None:
            raise Problem(404, "lot_missing", "Physical lot was not found.")
        return lot
    if original_id:
        # A late retest may arrive carrying only the canonical original piece
        # number: resolve through frozen manifests first, then the lot maps.
        manifest = conn.execute(
            """SELECT lot_fingerprint FROM issued_manifests
               WHERE original_id=%s ORDER BY issued_at DESC LIMIT 1""",
            (original_id,),
        ).fetchone()
        fingerprint = manifest["lot_fingerprint"] if manifest else None
        if fingerprint is None:
            match = conn.execute(
                """SELECT fingerprint FROM physical_lots
                   WHERE EXISTS (SELECT 1 FROM jsonb_each_text(COALESCE(label_map,'{}'::jsonb)) e(k,v)
                                 WHERE e.value=%s)
                      OR EXISTS (SELECT 1 FROM jsonb_each_text(COALESCE(coupon_map,'{}'::jsonb)) e(k,v)
                                 WHERE e.value=%s)
                   ORDER BY created_at DESC LIMIT 1""",
                (original_id, original_id),
            ).fetchone()
            fingerprint = match["fingerprint"] if match else None
        if fingerprint is not None:
            lot = lots_model.get(conn, fingerprint)
            if lot is not None:
                return lot
    raise Problem(422, "lot_reference_required",
                  "Provide lot_fingerprint, dataset_id, run_id or a known original_id to locate the physical batch.")


def _target_rows(conn, lot, explicit_dataset_id):
    if explicit_dataset_id is not None:
        dataset = datasets_model.retrieve(conn, explicit_dataset_id)
        if dataset is None:
            raise Problem(404, "dataset_missing", "Observation batch was not found.")
        if dataset.get("lot_fingerprint") != lot["fingerprint"]:
            raise Problem(409, "retest_lot_mismatch", "The referenced dataset belongs to a different physical lot.")
        return dataset
    linked = datasets_model.for_lot(conn, lot["fingerprint"])
    if linked:
        return datasets_model.retrieve(conn, linked[0]["id"])
    if lot["canonical_dataset_id"]:
        canonical = datasets_model.retrieve(conn, lot["canonical_dataset_id"])
        if canonical is not None:
            return canonical
    raise Problem(409, "lot_has_no_dataset", "The physical lot has no importable observations.")


def submit(data, actor_id):
    readings = data.readings.model_dump()
    with pool.connection() as conn:
        lot = _resolve_lot(
            conn,
            lot_fingerprint=data.lot_fingerprint,
            dataset_id=data.dataset_id,
            run_id=data.run_id,
            original_id=data.original_id,
        )
        fingerprint = lot["fingerprint"]
        original_to_key = inverse_coupon_map(lot["coupon_map"] or {})
        coupon_key = original_to_key.get(data.original_id)

        record = retests_model.insert(
            conn,
            lot_fingerprint=fingerprint,
            original_id=data.original_id,
            coupon_key=coupon_key,
            readings=readings,
            note=data.note,
            source=data.source,
        )
        audit.record(conn, actor_id, "retest.arrived", record["id"],
                      {"lot": fingerprint, "original_id": data.original_id})

        decision = classify_retest(
            lot_status=lot["status"],
            issued_run_id=lot["issued_run_id"],
            has_approved_release=bool(lot["issued_run_id"]),
        )
        disposition = decision["disposition"]

        if disposition == "frozen_readback":
            retests_model.mark_handled(conn, record["id"], "frozen_readback")
            frozen_row = manifests_model.get_by_original(conn, data.original_id, fingerprint)
            audit.record(conn, actor_id, "retest.frozen_readback", record["id"],
                         {"original_id": data.original_id})
            readback = serialize_manifest(frozen_row) if frozen_row else None
            return {
                "record": dict(record),
                "disposition": disposition,
                "reason": decision["reason"],
                "run": None,
                "readback": readback,
            }

        # Not handed over: merge the retest readings into the target batch.
        target = _target_rows(conn, lot, data.dataset_id)
        merged = merge_retest_readings(
            target["rows"],
            {data.original_id: readings},
            label_to_original=lot["label_map"] or {},
            original_to_coupon_key=original_to_key,
        )
        # Publish the re-adjudicated version under canonical original numbers so
        # its review codes stay the stable 原编号.
        label_map = lot["label_map"] or {}
        for row in merged:
            canonical_id = label_map.get(str(row["id"]))
            if canonical_id:
                row["id"] = canonical_id

        base_name = (lot["canonical_name"] or "mat-lot").replace("/", "-")[:100]
        retest_name = f"{base_name}#retest-{record['id'].hex[:8]}"
        payload = DatasetInput(name=retest_name, rows=merged)
        rows, checksum = datasets_service.prepare(payload)
        new_dataset, _created = datasets_model.insert(
            conn, retest_name, checksum, rows, actor_id, lot_fingerprint=fingerprint
        )
        datasets_model.attach_lot(conn, new_dataset["id"], fingerprint)

        run_input = RunInput(dataset_id=new_dataset["id"])
        run, _run_created = runs_model.enqueue(conn, run_input, actor_id, None)
        retests_model.mark_handled(conn, record["id"], "rejudged", created_run_id=run["id"])
        audit.record(conn, actor_id, "retest.rejudged", record["id"],
                     {"lot": fingerprint, "original_id": data.original_id,
                      "dataset_id": str(new_dataset["id"]), "run_id": str(run["id"])})
        result = {
            "record": dict(record),
            "disposition": "rejudged",
            "reason": decision["reason"],
            "run": dict(run),
            "readback": None,
        }
    wake_worker()
    return result


def list_records(limit: int, offset: int):
    with pool.connection() as conn:
        return retests_model.list_records(conn, limit, offset)


def get_record(record_id):
    with pool.connection() as conn:
        record = retests_model.get(conn, record_id)
    if record is None:
        raise Problem(404, "retest_missing", "Retest record was not found.")
    return record
