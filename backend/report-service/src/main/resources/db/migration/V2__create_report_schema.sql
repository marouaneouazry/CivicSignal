CREATE TABLE report.categories (
    code varchar(64) PRIMARY KEY,
    id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    label varchar(150) NOT NULL,
    active boolean NOT NULL DEFAULT true,
    CONSTRAINT categories_code_format CHECK (code ~ '^[A-Z][A-Z0-9_]*$'),
    CONSTRAINT categories_label_nonblank CHECK (label ~ '[^[:space:]]')
);

CREATE TABLE report.reports (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL,
    description varchar(1000) NOT NULL,
    category_code varchar(64) REFERENCES report.categories (code),
    latitude double precision NOT NULL,
    longitude double precision NOT NULL,
    location public.geography(Point, 4326)
        GENERATED ALWAYS AS (public.ST_SetSRID(public.ST_MakePoint(longitude, latitude), 4326)::public.geography)
        STORED NOT NULL,
    severity varchar(8),
    priority varchar(2),
    status varchar(24) NOT NULL DEFAULT 'SUBMITTED',
    embedding_ref text,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT reports_description_nonblank CHECK (description ~ '[^[:space:]]'),
    CONSTRAINT reports_latitude_range CHECK (latitude BETWEEN -90 AND 90),
    CONSTRAINT reports_longitude_range CHECK (longitude BETWEEN -180 AND 180),
    CONSTRAINT reports_severity_values CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    CONSTRAINT reports_priority_values CHECK (priority IN ('P1', 'P2', 'P3', 'P4')),
    CONSTRAINT reports_status_values CHECK (status IN (
        'SUBMITTED', 'UNDER_ANALYSIS', 'AWAITING_VALIDATION', 'ASSIGNED', 'IN_PROGRESS', 'RESOLVED', 'REJECTED'
    )),
    CONSTRAINT reports_timestamp_order CHECK (updated_at >= created_at)
);

CREATE INDEX reports_owner_created_idx ON report.reports (user_id, created_at DESC, id);
CREATE INDEX reports_created_idx ON report.reports (created_at DESC, id);
CREATE INDEX reports_category_idx ON report.reports (category_code);
CREATE INDEX reports_location_gist ON report.reports USING gist (location);
-- Bounds are axis-aligned longitude/latitude rectangles, not geodesic polygons.
CREATE INDEX reports_bounds_gist ON report.reports USING gist ((location::public.geometry));

CREATE TABLE report.attachments (
    id uuid PRIMARY KEY,
    report_id uuid NOT NULL REFERENCES report.reports (id),
    object_key text NOT NULL UNIQUE,
    file_name varchar(255) NOT NULL,
    content_type varchar(32) NOT NULL,
    size_bytes bigint NOT NULL,
    uploaded_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT attachments_object_key_nonblank CHECK (object_key ~ '[^[:space:]]'),
    CONSTRAINT attachments_file_name_nonblank CHECK (file_name ~ '[^[:space:]]'),
    CONSTRAINT attachments_content_type_values CHECK (content_type IN ('image/jpeg', 'image/png', 'image/webp')),
    CONSTRAINT attachments_size_range CHECK (size_bytes BETWEEN 1 AND 5242880)
);

CREATE INDEX attachments_report_idx ON report.attachments (report_id);
