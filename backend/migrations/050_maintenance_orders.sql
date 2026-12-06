CREATE TABLE maintenance_orders (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    exhibit_code text NOT NULL,
    version integer NOT NULL,
    shift_date date NOT NULL,
    marker_code text NOT NULL,
    total_reduction double precision NOT NULL,
    worst_route_reduction double precision NOT NULL,
    routes_helped integer NOT NULL CHECK(routes_helped>0),
    rationale jsonb NOT NULL CHECK(jsonb_typeof(rationale)='object'),
    claimed_by text NOT NULL REFERENCES users(username),
    claimed_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (exhibit_code,shift_date),
    FOREIGN KEY (exhibit_code,version) REFERENCES exhibit_versions(exhibit_code,version),
    FOREIGN KEY (exhibit_code,version,marker_code) REFERENCES star_markers(exhibit_code,version,code)
);
