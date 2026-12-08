"""Late retest record access."""
from uuid import uuid4

from psycopg.types.json import Jsonb


def insert(conn, *, lot_fingerprint, original_id, coupon_key, readings, note,
           source="late_lab"):
    return conn.execute(
        """INSERT INTO retest_records
               (id, lot_fingerprint, original_id, coupon_key, readings, note, source)
           VALUES (%s,%s,%s,%s,%s,%s,%s)
           RETURNING *""",
        (uuid4(), lot_fingerprint, original_id, coupon_key,
         Jsonb(readings), note, source),
    ).fetchone()


def get(conn, record_id):
    return conn.execute("SELECT * FROM retest_records WHERE id=%s", (record_id,)).fetchone()


def list_records(conn, limit, offset):
    return conn.execute(
        """SELECT r.*, l.canonical_name
           FROM retest_records r
           LEFT JOIN physical_lots l ON l.fingerprint = r.lot_fingerprint
           ORDER BY r.arrived_at DESC, r.id DESC
           LIMIT %s OFFSET %s""",
        (limit, offset),
    ).fetchall()


def mark_handled(conn, record_id, disposition, created_run_id=None):
    return conn.execute(
        """UPDATE retest_records
              SET disposition=%s, created_run_id=%s, handled_at=now()
            WHERE id=%s
            RETURNING *""",
        (disposition, created_run_id, record_id),
    ).fetchone()
