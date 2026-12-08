from uuid import uuid4

from psycopg.types.json import Jsonb


SUMMARY = "id, name, checksum, row_count, created_at, lot_fingerprint"


def insert(conn, name, checksum, rows, actor_id, lot_fingerprint=None):
    created = conn.execute(
        f"INSERT INTO datasets(id,name,checksum,rows,row_count,created_by,lot_fingerprint) "
        f"VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(name) DO NOTHING RETURNING {SUMMARY}",
        (uuid4(), name, checksum, Jsonb(rows), len(rows), actor_id, lot_fingerprint),
    ).fetchone()
    if created:
        return created, True
    return conn.execute(f"SELECT {SUMMARY} FROM datasets WHERE name=%s", (name,)).fetchone(), False


def retrieve(conn, dataset_id):
    return conn.execute("SELECT * FROM datasets WHERE id=%s", (dataset_id,)).fetchone()


def latest(conn, limit, offset):
    return conn.execute(
        f"SELECT {SUMMARY} FROM datasets ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
        (limit, offset),
    ).fetchall()


def for_lot(conn, lot_fingerprint):
    return conn.execute(
        f"SELECT {SUMMARY} FROM datasets WHERE lot_fingerprint=%s ORDER BY created_at DESC, id DESC",
        (lot_fingerprint,),
    ).fetchall()


def attach_lot(conn, dataset_id, lot_fingerprint):
    return conn.execute(
        "UPDATE datasets SET lot_fingerprint=%s WHERE id=%s",
        (lot_fingerprint, dataset_id),
    )
