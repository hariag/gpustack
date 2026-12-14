-- Disposable review database only, after workspace-usage-journal-pilot.sql.
-- Do not add to default migrations. No UPDATE/DELETE for the runtime role.
CREATE TABLE workspace_usage_pilot.submission (
    realm uuid NOT NULL,
    actor bigint NOT NULL CHECK (actor > 0),
    consumer bigint NOT NULL CHECK (consumer > 0),
    operation_key uuid NOT NULL,
    route bigint NOT NULL CHECK (route > 0),
    route_owner bigint NOT NULL CHECK (route_owner > 0),
    model_id text NOT NULL CHECK (char_length(model_id) BETWEEN 1 AND 255),
    invocation_contract text NOT NULL
        CHECK (invocation_contract ~ '^[A-Za-z0-9_.-]{1,80}$'),
    issued_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    admit_until timestamptz NOT NULL DEFAULT (CURRENT_TIMESTAMP + INTERVAL '3 minutes'),
    read_until timestamptz NOT NULL DEFAULT (CURRENT_TIMESTAMP + INTERVAL '15 minutes'),
    CHECK (issued_at < admit_until AND admit_until < read_until),
    PRIMARY KEY (realm, actor, consumer, operation_key)
);
CREATE INDEX submission_recent_scope ON workspace_usage_pilot.submission
    (realm, actor, consumer, issued_at);
