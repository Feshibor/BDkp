CREATE TABLE clients (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name text NOT NULL CHECK (char_length(btrim(full_name)) BETWEEN 2 AND 100),
    phone text NOT NULL UNIQUE CHECK (phone ~ '^\+7[0-9]{10}$'),
    enabled boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE models (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (char_length(btrim(name)) BETWEEN 2 AND 70),
    range_km smallint NOT NULL CHECK (range_km BETWEEN 1 AND 300)
);

CREATE TABLE scooters (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL UNIQUE CHECK (code ~ '^[A-Z0-9-]{3,16}$'),
    model_id integer NOT NULL REFERENCES models ON UPDATE RESTRICT ON DELETE RESTRICT,
    battery smallint NOT NULL CHECK (battery BETWEEN 0 AND 100),
    in_service boolean NOT NULL DEFAULT true
);

CREATE TABLE tariffs (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (char_length(btrim(name)) BETWEEN 2 AND 70),
    start_price numeric(9,2) NOT NULL CHECK (start_price BETWEEN 0 AND 100000),
    minute_price numeric(7,2) NOT NULL CHECK (minute_price BETWEEN 0.01 AND 9999),
    enabled boolean NOT NULL DEFAULT true
);

CREATE TABLE extras (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (char_length(btrim(name)) BETWEEN 2 AND 70),
    price numeric(9,2) NOT NULL CHECK (price BETWEEN 0 AND 100000),
    enabled boolean NOT NULL DEFAULT true
);

CREATE TABLE bookings (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    client_id integer NOT NULL REFERENCES clients ON UPDATE RESTRICT ON DELETE RESTRICT,
    scooter_id integer NOT NULL REFERENCES scooters ON UPDATE RESTRICT ON DELETE RESTRICT,
    tariff_id integer NOT NULL REFERENCES tariffs ON UPDATE RESTRICT ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    starts_at timestamptz NOT NULL,
    ends_at timestamptz NOT NULL,
    state text NOT NULL DEFAULT 'booked' CHECK (state IN ('booked','active','done','cancelled')),
    start_price numeric(9,2) NOT NULL CHECK (start_price >= 0),
    minute_price numeric(7,2) NOT NULL CHECK (minute_price > 0),
    CHECK (ends_at - starts_at BETWEEN interval '5 minutes' AND interval '12 hours'),
    CONSTRAINT scooter_time_excl EXCLUDE USING gist
        (scooter_id WITH =, tstzrange(starts_at,ends_at,'[)') WITH &&)
        WHERE (state IN ('booked','active'))
);
CREATE UNIQUE INDEX one_active_ride ON bookings(scooter_id) WHERE state='active';

CREATE TABLE booking_extras (
    booking_id bigint NOT NULL REFERENCES bookings ON UPDATE RESTRICT ON DELETE CASCADE,
    extra_id integer NOT NULL REFERENCES extras ON UPDATE RESTRICT ON DELETE RESTRICT,
    price numeric(9,2) NOT NULL CHECK (price >= 0),
    PRIMARY KEY (booking_id, extra_id)
);

CREATE TABLE rides (
    booking_id bigint PRIMARY KEY REFERENCES bookings ON UPDATE RESTRICT ON DELETE RESTRICT,
    started_at timestamptz NOT NULL,
    start_battery smallint NOT NULL CHECK (start_battery BETWEEN 20 AND 100),
    returned_at timestamptz,
    end_battery smallint CHECK (end_battery BETWEEN 0 AND 100),
    CHECK ((returned_at IS NULL) = (end_battery IS NULL)),
    CHECK (returned_at IS NULL OR returned_at >= started_at)
);

CREATE TABLE payments (
    booking_id bigint PRIMARY KEY REFERENCES rides(booking_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
    paid_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    method text NOT NULL CONSTRAINT payment_method CHECK (method IN ('cash','card','sbp')),
    amount numeric(12,2) NOT NULL CHECK (amount > 0)
);

CREATE TABLE repairs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    scooter_id integer NOT NULL REFERENCES scooters ON UPDATE RESTRICT ON DELETE RESTRICT,
    reason text NOT NULL CHECK (char_length(btrim(reason)) BETWEEN 3 AND 300),
    opened_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    closed_at timestamptz,
    cost numeric(10,2) CHECK (cost BETWEEN 0 AND 99999999),
    CHECK ((closed_at IS NULL) = (cost IS NULL)),
    CHECK (closed_at IS NULL OR closed_at >= opened_at)
);
CREATE UNIQUE INDEX one_open_repair ON repairs(scooter_id) WHERE closed_at IS NULL;

CREATE TABLE audit_log (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    happened_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    actor name NOT NULL DEFAULT session_user,
    tx bigint NOT NULL DEFAULT txid_current(),
    entity text NOT NULL,
    object_id bigint NOT NULL,
    operation text NOT NULL CHECK (operation IN ('INSERT','UPDATE','DELETE')),
    before_row jsonb, after_row jsonb
);
