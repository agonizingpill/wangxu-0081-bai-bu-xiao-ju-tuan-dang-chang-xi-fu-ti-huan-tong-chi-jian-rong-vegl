CREATE TABLE dress_calls (
    code text PRIMARY KEY, production text NOT NULL
);
CREATE TABLE cast_roles (
    code text PRIMARY KEY, call text NOT NULL REFERENCES dress_calls(code),
    performer text NOT NULL, palette text NOT NULL, silhouette text NOT NULL,
    chest_cm integer NOT NULL CHECK(chest_cm>0), height_cm integer NOT NULL CHECK(height_cm>0),
    fast_change boolean NOT NULL, UNIQUE(call,performer)
);
CREATE TABLE costume_stock (
    code text PRIMARY KEY, palette text NOT NULL, silhouette text NOT NULL,
    chest_cm integer NOT NULL CHECK(chest_cm>0), height_cm integer NOT NULL CHECK(height_cm>0),
    stretch integer NOT NULL CHECK(stretch BETWEEN 0 AND 4), quick_release boolean NOT NULL
);
CREATE TABLE current_wardrobe (
    role text PRIMARY KEY REFERENCES cast_roles(code), outfit text NOT NULL UNIQUE REFERENCES costume_stock(code)
);
CREATE TABLE trial_fittings (
    ref text PRIMARY KEY, chest_gap integer NOT NULL CHECK(chest_gap>=0), height_gap integer NOT NULL CHECK(height_gap>=0),
    stretch integer NOT NULL CHECK(stretch BETWEEN 0 AND 4),
    palette_match boolean NOT NULL, silhouette_match boolean NOT NULL, quick_fit boolean NOT NULL, accepted boolean NOT NULL
);
