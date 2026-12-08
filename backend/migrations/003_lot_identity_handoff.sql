-- Solo-BingwuYear-11: physical-lot identity, late retest guard and frozen manifest readback.
-- Renumbering after a different starting station must not change admission or review codes.

ALTER TABLE datasets ADD COLUMN IF NOT EXISTS lot_fingerprint char(64);
CREATE INDEX IF NOT EXISTS datasets_lot_fingerprint ON datasets (lot_fingerprint);

-- One row per physical batch (content fingerprint independent of label numbering).
CREATE TABLE IF NOT EXISTS physical_lots (
    fingerprint char(64) PRIMARY KEY,
    canonical_name text NOT NULL,
    station_count integer NOT NULL DEFAULT 5 CHECK (station_count BETWEEN 1 AND 20),
    -- coupon_key (measurement fingerprint) -> canonical original id (first-seen numbering)
    coupon_map jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(coupon_map) = 'object'),
    -- every label id ever imported for this lot -> canonical original id
    label_map jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(label_map) = 'object'),
    canonical_dataset_id uuid REFERENCES datasets(id),
    canonical_run_id uuid REFERENCES runs(id),
    issued_run_id uuid REFERENCES runs(id),
    status text NOT NULL DEFAULT 'registered'
        CHECK (status IN ('registered','adjudicated','handed_over','returned')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS physical_lots_status ON physical_lots (status, updated_at DESC);
CREATE INDEX IF NOT EXISTS physical_lots_canonical_dataset ON physical_lots (canonical_dataset_id);

-- Late-arriving retest records. Disposition is decided by the handover guard.
CREATE TABLE IF NOT EXISTS retest_records (
    id uuid PRIMARY KEY,
    lot_fingerprint char(64) NOT NULL REFERENCES physical_lots(fingerprint),
    original_id text NOT NULL CHECK (char_length(original_id) BETWEEN 1 AND 48),
    coupon_key char(64),
    readings jsonb NOT NULL CHECK (jsonb_typeof(readings) = 'object'),
    note text NOT NULL CHECK (char_length(note) BETWEEN 8 AND 600),
    source text NOT NULL DEFAULT 'late_lab' CHECK (source ~ '^[a-z0-9_-]{1,40}$'),
    disposition text NOT NULL DEFAULT 'queued'
        CHECK (disposition IN ('queued','rejudged','frozen_readback','ignored')),
    created_run_id uuid REFERENCES runs(id),
    arrived_at timestamptz NOT NULL DEFAULT now(),
    handled_at timestamptz
);
CREATE INDEX IF NOT EXISTS retest_records_lot ON retest_records (lot_fingerprint, arrived_at DESC);
CREATE INDEX IF NOT EXISTS retest_records_disposition ON retest_records (disposition, arrived_at DESC);

-- Frozen issued manifests keyed by ORIGINAL piece number. Never rewritten by later retests.
CREATE TABLE IF NOT EXISTS issued_manifests (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id),
    lot_fingerprint char(64) NOT NULL REFERENCES physical_lots(fingerprint),
    original_id text NOT NULL CHECK (char_length(original_id) BETWEEN 1 AND 48),
    coupon_key char(64),
    conclusion jsonb NOT NULL CHECK (jsonb_typeof(conclusion) = 'object'),
    issued_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, original_id)
);
CREATE INDEX IF NOT EXISTS issued_manifests_lot_original
    ON issued_manifests (lot_fingerprint, original_id);
CREATE INDEX IF NOT EXISTS issued_manifests_original ON issued_manifests (original_id);
CREATE INDEX IF NOT EXISTS issued_manifests_run ON issued_manifests (run_id);
