-- 040: millimetre actuals + measurement methods recorded in the damage flow,
-- direction-aware (tight/loose) candidate conclusions, live wear evidence and
-- frozen snapshots of signed stage tickets.

-- Append-only ledger of garment actual measurements in millimetres and the
-- 量法 (measurement method) used. The costume team records these through an
-- existing damage report; a correction appends a new row instead of rewriting
-- history, so later corrections can never rewrite a signed ticket's basis.
CREATE TABLE IF NOT EXISTS garment_measurements (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    case_code text REFERENCES substitution_cases(code),
    outfit text NOT NULL REFERENCES costume_stock(code),
    chest_mm integer NOT NULL CHECK (chest_mm > 0 AND chest_mm <= 3000),
    height_mm integer NOT NULL CHECK (height_mm > 0 AND height_mm <= 3000),
    method text NOT NULL CHECK (length(btrim(method)) BETWEEN 1 AND 80),
    method_note text,
    is_correction boolean NOT NULL DEFAULT false,
    corrects_id bigint REFERENCES garment_measurements(id),
    correction_reason text,
    recorded_by text NOT NULL REFERENCES users(username),
    recorded_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS garment_measurements_outfit_latest
    ON garment_measurements(outfit, id DESC);
CREATE INDEX IF NOT EXISTS garment_measurements_case
    ON garment_measurements(case_code);

-- Every actual try-on outcome (穿成 / 穿败), including failed attempts that the
-- old witness table could not retain. A ticket is unique so retrying the same
-- fitting record updates the evidence instead of duplicating it.
CREATE TABLE IF NOT EXISTS fit_evidence (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    case_code text NOT NULL REFERENCES substitution_cases(code),
    outfit text NOT NULL REFERENCES costume_stock(code),
    performer text NOT NULL,
    ticket text NOT NULL UNIQUE,
    movement_passed boolean NOT NULL,
    chest_delta_mm integer,
    height_delta_mm integer,
    chest_direction text CHECK (chest_direction IS NULL OR chest_direction IN ('tight','loose','exact')),
    height_direction text CHECK (height_direction IS NULL OR height_direction IN ('tight','loose','exact')),
    note text,
    checked_by text NOT NULL REFERENCES users(username),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (case_code, outfit, ticket)
);
CREATE INDEX IF NOT EXISTS fit_evidence_outfit ON fit_evidence(outfit);
CREATE INDEX IF NOT EXISTS fit_evidence_case ON fit_evidence(case_code);

-- Direction-aware and evidence-aware conclusion columns on the persisted list.
ALTER TABLE backup_ranks ADD COLUMN IF NOT EXISTS ref_chest_mm integer;
ALTER TABLE backup_ranks ADD COLUMN IF NOT EXISTS ref_height_mm integer;
ALTER TABLE backup_ranks ADD COLUMN IF NOT EXISTS spare_chest_mm integer;
ALTER TABLE backup_ranks ADD COLUMN IF NOT EXISTS spare_height_mm integer;
ALTER TABLE backup_ranks ADD COLUMN IF NOT EXISTS chest_delta_mm integer;
ALTER TABLE backup_ranks ADD COLUMN IF NOT EXISTS height_delta_mm integer;
ALTER TABLE backup_ranks ADD COLUMN IF NOT EXISTS chest_direction text
    CHECK (chest_direction IS NULL OR chest_direction IN ('tight','loose','exact'));
ALTER TABLE backup_ranks ADD COLUMN IF NOT EXISTS height_direction text
    CHECK (height_direction IS NULL OR height_direction IN ('tight','loose','exact'));
ALTER TABLE backup_ranks ADD COLUMN IF NOT EXISTS size_basis text;
ALTER TABLE backup_ranks ADD COLUMN IF NOT EXISTS measure_method text;
ALTER TABLE backup_ranks ADD COLUMN IF NOT EXISTS direction_factor double precision;
ALTER TABLE backup_ranks ADD COLUMN IF NOT EXISTS evidence_success integer NOT NULL DEFAULT 0;
ALTER TABLE backup_ranks ADD COLUMN IF NOT EXISTS evidence_failure integer NOT NULL DEFAULT 0;
ALTER TABLE backup_ranks ADD COLUMN IF NOT EXISTS conclusion text;
ALTER TABLE backup_ranks ADD COLUMN IF NOT EXISTS frozen_at timestamptz;

-- Immutable copy of the list and conclusions as they stood when the supervisor
-- signed the stage handoff. Late corrections only append ledger rows; this
-- snapshot and the backup_ranks rows of a replaced case are never recomputed.
CREATE TABLE IF NOT EXISTS signed_list_snapshots (
    case_code text PRIMARY KEY REFERENCES substitution_cases(code),
    handoff_ref text NOT NULL,
    snapshot jsonb NOT NULL,
    frozen_by text NOT NULL REFERENCES users(username),
    frozen_at timestamptz NOT NULL DEFAULT now()
);
