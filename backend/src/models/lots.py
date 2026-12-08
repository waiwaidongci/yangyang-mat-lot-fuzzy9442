"""Physical-lot registry access."""
from psycopg.types.json import Jsonb


def get(conn, fingerprint):
    return conn.execute(
        "SELECT * FROM physical_lots WHERE fingerprint=%s", (fingerprint,)
    ).fetchone()


def list_lots(conn, limit, offset):
    return conn.execute(
        """SELECT fingerprint, canonical_name, station_count, status,
                  canonical_dataset_id, canonical_run_id, issued_run_id,
                  created_at, updated_at,
                  (SELECT count(*) FROM jsonb_object_keys(COALESCE(label_map, '{}'::jsonb))) AS label_count
           FROM physical_lots
           ORDER BY created_at DESC, fingerprint DESC
           LIMIT %s OFFSET %s""",
        (limit, offset),
    ).fetchall()


def insert_new(conn, *, fingerprint, canonical_name, station_count, coupon_map,
               label_map, canonical_dataset_id):
    return conn.execute(
        """INSERT INTO physical_lots
               (fingerprint, canonical_name, station_count, coupon_map, label_map,
                canonical_dataset_id, status)
           VALUES (%s,%s,%s,%s,%s,%s,'registered')
           RETURNING *""",
        (fingerprint, canonical_name, station_count, Jsonb(coupon_map),
         Jsonb(label_map), canonical_dataset_id),
    ).fetchone()


def merge_label_map(conn, fingerprint, label_map):
    """Merge newly seen labels into the accumulated numbering map."""
    return conn.execute(
        """UPDATE physical_lots
              SET label_map = COALESCE(label_map, '{}'::jsonb) || %s::jsonb,
                  updated_at = now()
            WHERE fingerprint=%s
            RETURNING *""",
        (Jsonb(label_map), fingerprint),
    ).fetchone()


def attach_run(conn, fingerprint, run_id):
    return conn.execute(
        """UPDATE physical_lots
              SET canonical_run_id = COALESCE(canonical_run_id, %s),
                  status = CASE WHEN status = 'registered' THEN 'adjudicated' ELSE status END,
                  updated_at = now()
            WHERE fingerprint=%s
            RETURNING *""",
        (run_id, fingerprint),
    ).fetchone()


def mark_status(conn, fingerprint, status, *, issued_run_id=None):
    return conn.execute(
        """UPDATE physical_lots
              SET status=%s,
                  issued_run_id = COALESCE(%s, issued_run_id),
                  updated_at = now()
            WHERE fingerprint=%s
            RETURNING *""",
        (status, issued_run_id, fingerprint),
    ).fetchone()


def mark_handed_over(conn, fingerprint, run_id):
    return mark_status(conn, fingerprint, "handed_over", issued_run_id=run_id)
