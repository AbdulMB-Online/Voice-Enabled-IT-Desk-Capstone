-- The desk's own records. Every row belongs to one run, and goes when its run is deleted.
-- Never edit a file that has been applied: add the next one. init-db checks this.
-- Nothing private is kept here, and nothing that was said on a call.

CREATE TABLE run (
    run_id      text PRIMARY KEY,
    service_url text NOT NULL,
    mode        text NOT NULL,
    begun_at    timestamptz NOT NULL DEFAULT now()
);

-- The reference graph: what the desk has looked up so far, and how it is related.

CREATE TABLE graph_node (
    run_id text NOT NULL REFERENCES run ON DELETE CASCADE,
    kind   text NOT NULL CHECK (kind IN
        ('site', 'building', 'component', 'service', 'resource', 'article', 'routing')),
    id     text NOT NULL,
    record jsonb NOT NULL,
    PRIMARY KEY (run_id, kind, id)
);

-- The target may not be loaded yet, so it has no foreign key. That is how a gap is found.
CREATE TABLE graph_edge (
    run_id      text NOT NULL,
    source_kind text NOT NULL,
    source_id   text NOT NULL,
    relation    text NOT NULL CHECK (relation IN
        ('depends_on', 'serves', 'in_site', 'part_of', 'guides', 'owned_by')),
    target_kind text NOT NULL,
    target_id   text NOT NULL,
    PRIMARY KEY (run_id, source_kind, source_id, relation, target_kind, target_id),
    FOREIGN KEY (run_id, source_kind, source_id) REFERENCES graph_node ON DELETE CASCADE
);

-- Call records.

CREATE TABLE call_record (
    run_id       text NOT NULL REFERENCES run ON DELETE CASCADE,
    call_id      text NOT NULL,
    started_at   timestamp NOT NULL,
    service_id   text,
    symptom_code text,
    device_image text,
    refs         text[] NOT NULL,
    record       jsonb NOT NULL,
    PRIMARY KEY (run_id, call_id)
);
CREATE INDEX call_record_by_case
    ON call_record (run_id, service_id, symptom_code, device_image, started_at DESC);

CREATE TABLE resolution_step (
    run_id  text NOT NULL REFERENCES run ON DELETE CASCADE,
    call_id text NOT NULL,
    seq     integer NOT NULL,
    step    jsonb NOT NULL,
    PRIMARY KEY (run_id, call_id, seq)
);

CREATE TABLE incident_signal (
    run_id       text NOT NULL REFERENCES run ON DELETE CASCADE,
    call_id      text NOT NULL,
    service_id   text NOT NULL,
    site_id      text NOT NULL,
    symptom_code text NOT NULL,
    started_at   timestamp NOT NULL,
    signal       jsonb NOT NULL,
    PRIMARY KEY (run_id, service_id, site_id, symptom_code, call_id)
);

-- Traces, apart from the rest because fewer may read them.

CREATE SCHEMA trace;
CREATE TABLE trace.event (
    position bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id uuid NOT NULL UNIQUE,  -- given by the app, so an event sent again is kept once
    run_id   text NOT NULL REFERENCES public.run ON DELETE CASCADE,
    call_id  text,
    event    jsonb NOT NULL
);
CREATE INDEX event_by_run ON trace.event (run_id, position);
CREATE INDEX event_by_call ON trace.event (run_id, call_id, position);

-- The app keeps records and adds traces. It can neither read a trace nor delete a run.
GRANT SELECT ON schema_version TO deskagent_writer, deskagent_trace_reader;
GRANT SELECT, INSERT ON run, resolution_step TO deskagent_writer;
GRANT SELECT, INSERT, UPDATE ON graph_node, call_record, incident_signal TO deskagent_writer;
GRANT SELECT, INSERT, DELETE ON graph_edge TO deskagent_writer;
GRANT USAGE ON SCHEMA trace TO deskagent_writer, deskagent_trace_reader;
GRANT INSERT ON trace.event TO deskagent_writer;

-- The export and the dashboard. They change nothing.
GRANT SELECT ON run, call_record, resolution_step, incident_signal, trace.event
    TO deskagent_trace_reader;
