CREATE TABLE substitution_cases (
    code text PRIMARY KEY, role text NOT NULL REFERENCES cast_roles(code),
    original text NOT NULL REFERENCES costume_stock(code), damage_memo text NOT NULL,
    state text NOT NULL DEFAULT 'review' CHECK(state IN ('review','queued','ranked','replaced'))
);
CREATE UNIQUE INDEX one_open_costume_issue ON substitution_cases(role) WHERE state<>'replaced';
CREATE TABLE temporary_custody (
    case_code text PRIMARY KEY REFERENCES substitution_cases(code),
    original text NOT NULL UNIQUE REFERENCES costume_stock(code),
    bag_ref text NOT NULL UNIQUE, rack text NOT NULL, checked_by text NOT NULL REFERENCES users(username)
);
CREATE TABLE backup_ranks (
    case_code text NOT NULL REFERENCES substitution_cases(code), outfit text NOT NULL REFERENCES costume_stock(code),
    fit_vote double precision NOT NULL CHECK(fit_vote BETWEEN 0 AND 1),
    gower_distance double precision NOT NULL CHECK(gower_distance BETWEEN 0 AND 1),
    palette_match boolean NOT NULL, fit_eligible boolean NOT NULL,
    reference_hash text NOT NULL CHECK(length(reference_hash)=64),
    PRIMARY KEY(case_code,outfit)
);
