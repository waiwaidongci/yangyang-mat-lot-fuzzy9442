"""Frozen issued-manifest storage and original-number readback."""
from uuid import uuid4

from psycopg.types.json import Jsonb

from src.models import lots


def freeze_run(conn, run, review):
    """Snapshot every artifact row keyed by the lot's canonical original number.

    Idempotent per ``(run_id, original_id)``; later retests never update these
    rows.  Returns the number of manifest rows written.
    """
    dataset = conn.execute(
        "SELECT id, lot_fingerprint, checksum FROM datasets WHERE id=%s",
        (run["dataset_id"],),
    ).fetchone()
    fingerprint = dataset["lot_fingerprint"] if dataset else None
    lot = lots.get(conn, fingerprint) if fingerprint else None
    coupon_map = (lot["coupon_map"] if lot else None) or {}

    report = run["report"] or {}
    handoff = report.get("handoff", {})
    written = 0
    for record in report.get("artifact", {}).get("records", []):
        original_id = record.get("original_id") or coupon_map.get(
            record.get("coupon_key"), record["id"]
        )
        conclusion = {
            "run_id": str(run["id"]),
            "dataset_id": str(run["dataset_id"]),
            "dataset_sha256": report.get("dataset_sha256") or (dataset["checksum"] if dataset else None),
            "original_id": original_id,
            "current_id": record.get("id"),
            "coupon_key": record.get("coupon_key"),
            "texture_grade": record.get("texture_grade"),
            "alternate_grade": record.get("alternate_grade"),
            "grade_membership": record.get("grade_membership"),
            "alternate_membership": record.get("alternate_membership"),
            "reference_distance": record.get("reference_distance"),
            "in_validation_sample": record.get("in_validation_sample"),
            "review": bool(record.get("review")),
            "handoff": handoff,
            "verdict": review["verdict"] if review else None,
            "reviewer": review["reviewer"] if review else None,
            "review_note": review["note"] if review else None,
            "frozen": True,
        }
        conn.execute(
            """INSERT INTO issued_manifests
                   (id, run_id, lot_fingerprint, original_id, coupon_key, conclusion)
               VALUES (%s,%s,%s,%s,%s,%s)
               ON CONFLICT (run_id, original_id) DO NOTHING""",
            (uuid4(), run["id"], fingerprint, str(original_id),
             record.get("coupon_key"), Jsonb(conclusion)),
        )
        written += 1

    if fingerprint and lot is not None:
        lots.mark_handed_over(conn, fingerprint, run["id"])
    return written


def get_by_original(conn, original_id, lot_fingerprint=None):
    statement = """
        SELECT m.id, m.run_id, m.lot_fingerprint, m.original_id, m.coupon_key,
               m.conclusion, m.issued_at,
               r.state AS run_state, r.finished_at AS run_finished_at,
               rv.verdict AS verdict, rv.note AS review_note,
               u.username AS reviewer
        FROM issued_manifests m
        JOIN runs r ON r.id = m.run_id
        JOIN reviews rv ON rv.run_id = r.id
        JOIN users u ON u.id = rv.reviewer_id
        WHERE m.original_id = %s
    """
    args: list = [original_id]
    if lot_fingerprint:
        statement += " AND m.lot_fingerprint = %s"
        args.append(lot_fingerprint)
    statement += " ORDER BY m.issued_at DESC, m.id DESC LIMIT 1"
    return conn.execute(statement, args).fetchone()


def get_many_by_originals(conn, original_ids, lot_fingerprint=None):
    ids = list(original_ids)
    if not ids:
        return []
    statement = """
        SELECT DISTINCT ON (m.original_id)
               m.id, m.run_id, m.lot_fingerprint, m.original_id, m.coupon_key,
               m.conclusion, m.issued_at, r.state AS run_state,
               rv.verdict AS verdict, u.username AS reviewer
        FROM issued_manifests m
        JOIN runs r ON r.id = m.run_id
        JOIN reviews rv ON rv.run_id = r.id
        JOIN users u ON u.id = rv.reviewer_id
        WHERE m.original_id = ANY(%s)
    """
    args: list = [ids]
    if lot_fingerprint:
        statement += " AND m.lot_fingerprint = %s"
        args.append(lot_fingerprint)
    statement += " ORDER BY m.original_id, m.issued_at DESC, m.id DESC"
    return conn.execute(statement, args).fetchall()


def count_for_run(conn, run_id):
    return conn.execute(
        "SELECT count(*) AS n FROM issued_manifests WHERE run_id=%s", (run_id,)
    ).fetchone()["n"]
