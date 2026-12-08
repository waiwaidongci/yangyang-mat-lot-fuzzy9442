import hashlib
import json

from src.database import pool
from src.domain.contract import MIN_ROWS, normalize
from src.domain.identity import lot_fingerprint
from src.errors import Problem
from src.models import audit, datasets
from src.services import lots as lots_service


def prepare(data):
    try:
        rows = normalize([row.model_dump() for row in data.rows])
    except ValueError as error:
        raise Problem(422, "invalid_observations", str(error)) from None
    if len(rows) < MIN_ROWS:
        raise Problem(422, "insufficient_rows", f"This project requires at least {MIN_ROWS} observations.")
    checksum = hashlib.sha256(
        json.dumps(rows, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(),
    ).hexdigest()
    return rows, checksum


def ingest(data, actor_id):
    rows, checksum = prepare(data)
    fingerprint = lot_fingerprint(rows)
    with pool.connection() as conn:
        item, created = datasets.insert(
            conn, data.name, checksum, rows, actor_id, lot_fingerprint=fingerprint
        )
        if item["checksum"] != checksum:
            raise Problem(409, "dataset_name_conflict", "That name already identifies different observations.")
        # Register/link the physical lot so renumbered re-imports share identity.
        lot, lot_info = lots_service.link_import(
            conn, dataset_id=item["id"], name=data.name, rows=rows
        )
        datasets.attach_lot(conn, item["id"], lot["fingerprint"])
        if created:
            audit.record(conn, actor_id, "dataset.ingested", item["id"],
                         {"rows": len(rows), "checksum": checksum,
                          "lot_fingerprint": lot["fingerprint"],
                          "lot_created": lot_info["created"]})
        else:
            audit.record(conn, actor_id, "dataset.relinked", item["id"],
                         {"rows": len(rows), "lot_fingerprint": lot["fingerprint"],
                          "renumbered": lot_info["renumbered"]})
    return item


def detail(dataset_id):
    with pool.connection() as conn:
        record = datasets.retrieve(conn, dataset_id)
    if record is None:
        raise Problem(404, "dataset_missing", "Observation batch was not found.")
    return {**record, "preview": record["rows"][:5]}


def list_batches(limit, offset):
    with pool.connection() as conn:
        return datasets.latest(conn, limit, offset)
