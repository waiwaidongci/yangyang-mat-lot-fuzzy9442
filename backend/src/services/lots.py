"""Physical-lot identity services: registration, linking and station renumbering."""
from uuid import UUID

from src.database import pool
from src.domain import stations
from src.domain.identity import coupon_key, coupon_map, lot_fingerprint
from src.errors import Problem
from src.models import datasets as datasets_model
from src.models import lots as lots_model


def link_import(conn, *, dataset_id, name: str, rows: list[dict],
                station_count: int = stations.STATION_COUNT):
    """Register or link an imported dataset to its physical lot.

    First sight of a content fingerprint becomes the canonical lot and its
    import ids become the original numbers.  A later import with the same
    measurements (any station rotation / row order) merges its labels into
    the accumulated numbering map.

    Returns ``(lot, info)`` where ``info`` describes whether this import is a
    renumbered copy.
    """
    fingerprint = lot_fingerprint(rows)
    local_coupon_map = coupon_map(rows)  # coupon_key -> this import's id
    existing = lots_model.get(conn, fingerprint)

    if existing is None:
        # Canonical numbering: every imported id is its own original code.
        label_map = {str(row["id"]): str(row["id"]) for row in rows}
        lot = lots_model.insert_new(
            conn,
            fingerprint=fingerprint,
            canonical_name=name,
            station_count=station_count,
            coupon_map=local_coupon_map,
            label_map=label_map,
            canonical_dataset_id=dataset_id,
        )
        return lot, {"created": True, "renumbered": False, "fingerprint": fingerprint}

    canonical_coupon_map = existing["coupon_map"] or {}
    unknown = [key for key in local_coupon_map if key not in canonical_coupon_map]
    if unknown:
        raise Problem(
            422, "lot_content_mismatch",
            "The rows share a lot fingerprint but contain coupons absent from the canonical lot.",
        )

    # Resolve every current label to the canonical original number via content key.
    label_map = {
        str(row["id"]): canonical_coupon_map[coupon_key(row)]
        for row in rows
    }
    lot = lots_model.merge_label_map(conn, fingerprint, label_map)
    renumbered = any(new_id != original_id for new_id, original_id in label_map.items())
    return lot, {"created": False, "renumbered": renumbered, "fingerprint": fingerprint}


def list_lots(limit: int, offset: int):
    with pool.connection() as conn:
        return lots_model.list_lots(conn, limit, offset)


def detail(fingerprint: str):
    with pool.connection() as conn:
        lot = lots_model.get(conn, fingerprint)
        if lot is None:
            raise Problem(404, "lot_missing", "Physical lot was not found.")
        batch_rows = datasets_model.for_lot(conn, fingerprint)
        run_rows = conn.execute(
            """SELECT r.id, r.dataset_id, r.state, r.parameters, r.created_at,
                      r.finished_at, r.failure,
                      d.name AS dataset_name
               FROM runs r JOIN datasets d ON d.id = r.dataset_id
               WHERE d.lot_fingerprint=%s
               ORDER BY r.created_at DESC, r.id DESC""",
            (fingerprint,),
        ).fetchall()
        manifest_count = conn.execute(
            "SELECT count(*) AS n FROM issued_manifests WHERE lot_fingerprint=%s",
            (fingerprint,),
        ).fetchone()["n"]
    return {
        **lot,
        "datasets": [dict(row) for row in batch_rows],
        "runs": [dict(row) for row in run_rows],
        "manifest_count": manifest_count,
    }


def numbering(fingerprint: str):
    detail = detail(fingerprint)
    return {
        "lot_fingerprint": fingerprint,
        "canonical_name": detail["canonical_name"],
        "station_count": detail["station_count"],
        "coupon_map": detail["coupon_map"],
        "label_map": detail["label_map"],
    }


def renumber_and_import(fingerprint: str, start_station: int, actor_id, name: str | None = None):
    """Create a new dataset that is the same physical lot under a rotated start station."""
    # Imported lazily to avoid a module-level service cycle.
    from src.schemas.datasets import DatasetInput
    from src.services import datasets as datasets_service

    with pool.connection() as conn:
        lot = lots_model.get(conn, fingerprint)
        if lot is None:
            raise Problem(404, "lot_missing", "Physical lot was not found.")
        canonical_dataset_id = lot["canonical_dataset_id"]
        canonical = datasets_model.retrieve(conn, canonical_dataset_id) if canonical_dataset_id else None
        if canonical is None:
            raise Problem(409, "canonical_dataset_missing",
                          "The lot has no canonical dataset to rotate numbering from.")
        canonical_rows = canonical["rows"]
        canonical_name = lot["canonical_name"]

    rotated = stations.rotate_numbering(
        canonical_rows, start_station, station_count=lot["station_count"] or stations.STATION_COUNT
    )
    dataset_name = name or f"{canonical_name}#start-station-{start_station + 1}"
    payload = DatasetInput(name=dataset_name, rows=rotated.rows)
    dataset = datasets_service.ingest(payload, actor_id)
    return {
        "lot_fingerprint": fingerprint,
        "start_station": start_station,
        "station_count": rotated.station_count,
        "dataset_id": dataset["id"],
        "dataset_name": dataset["name"],
        "dataset_checksum": dataset["checksum"],
        "row_count": dataset["row_count"],
        "renumbered": True,
        "mapping": rotated.mapping,
        "numbering": rotated.links_as_dicts(),
    }
