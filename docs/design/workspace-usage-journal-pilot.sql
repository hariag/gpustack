-- Review-only schema. Provision in a dedicated, disposable PostgreSQL database.
-- NOT a GPUStack migration. Do not run against the default deployment database.
CREATE SCHEMA workspace_usage_pilot;
CREATE TABLE workspace_usage_pilot.attempt (
    realm uuid NOT NULL,
    actor bigint NOT NULL CHECK (actor > 0),
    consumer bigint NOT NULL CHECK (consumer > 0),
    operation_key uuid NOT NULL,
    route bigint NOT NULL CHECK (route > 0),
    route_owner bigint NOT NULL CHECK (route_owner > 0),
    request_mac bytea NOT NULL CHECK (octet_length(request_mac) = 32),
    attempt_id uuid NOT NULL CHECK (attempt_id <> operation_key),
    placement bigint[] NOT NULL CHECK (cardinality(placement) = 5 AND array_ndims(placement) = 1 AND array_lower(placement, 1) = 1 AND array_position(placement, NULL) IS NULL AND 0 < ALL (placement)),
    observed_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (realm, actor, consumer, operation_key),
    UNIQUE (realm, actor, consumer, operation_key, attempt_id)
);

CREATE TABLE workspace_usage_pilot.engine_terminal (
    realm uuid NOT NULL,
    actor bigint NOT NULL,
    consumer bigint NOT NULL,
    operation_key uuid NOT NULL,
    attempt_id uuid NOT NULL,
    evidence_mac bytea NOT NULL CHECK (octet_length(evidence_mac) = 32),
    input_tokens bigint NOT NULL CHECK (input_tokens BETWEEN 1 AND 1000000),
    output_tokens bigint NOT NULL CHECK (output_tokens BETWEEN 1 AND 1000000),
    total_tokens bigint NOT NULL CHECK (total_tokens <= 1000000 AND total_tokens = input_tokens + output_tokens),
    cached_input_tokens bigint CHECK (cached_input_tokens BETWEEN 0 AND input_tokens),
    finish_reason text NOT NULL CHECK (finish_reason IN ('stop', 'length')),
    observed_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (realm, actor, consumer, operation_key),
    FOREIGN KEY (realm, actor, consumer, operation_key, attempt_id)
        REFERENCES workspace_usage_pilot.attempt (realm, actor, consumer, operation_key, attempt_id)
);

CREATE TABLE workspace_usage_pilot.stream_outcome (
    realm uuid NOT NULL,
    actor bigint NOT NULL,
    consumer bigint NOT NULL,
    operation_key uuid NOT NULL,
    attempt_id uuid NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('asgi_sent', 'withheld', 'incomplete')),
    observed_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (realm, actor, consumer, operation_key),
    FOREIGN KEY (realm, actor, consumer, operation_key, attempt_id)
        REFERENCES workspace_usage_pilot.attempt (realm, actor, consumer, operation_key, attempt_id)
);
