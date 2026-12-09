CREATE TABLE performer_witnesses (
    case_code text PRIMARY KEY, outfit text NOT NULL, ticket text NOT NULL UNIQUE,
    checked_by text NOT NULL REFERENCES users(username),
    FOREIGN KEY(case_code,outfit) REFERENCES backup_ranks(case_code,outfit)
);
CREATE TABLE substitution_cards (
    case_code text PRIMARY KEY REFERENCES performer_witnesses(case_code),
    bag_ref text NOT NULL REFERENCES temporary_custody(bag_ref),
    handoff_ref text NOT NULL UNIQUE, approved_by text NOT NULL REFERENCES users(username)
);
