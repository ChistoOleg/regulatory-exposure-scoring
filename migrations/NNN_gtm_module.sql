-- GTM module tables
--
-- Number to be assigned at integration; rename the file accordingly.
-- PostgreSQL syntax. Nothing here is created at runtime by the module.
--
-- The module keeps one piece of durable state: an append-only log of every
-- qualification decision, including the score breakdown that produced it. That
-- is what lets anyone answer, months later, why a given company was skipped or
-- ranked where it was. Inside a backend with concurrent workers this belongs in
-- the database rather than in a file that two workers can interleave writes to.

CREATE TABLE IF NOT EXISTS gtm_audit (
    id       BIGSERIAL PRIMARY KEY,
    at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    event    TEXT        NOT NULL,     -- 'decision', and any future event types
    payload  JSONB       NOT NULL      -- the full decision, with its derivation
);

CREATE INDEX IF NOT EXISTS gtm_audit_at_idx ON gtm_audit (at DESC);
CREATE INDEX IF NOT EXISTS gtm_audit_event_idx ON gtm_audit (event);

-- Retrieval by company, for "why was this company skipped" questions.
CREATE INDEX IF NOT EXISTS gtm_audit_company_idx
    ON gtm_audit ((payload ->> 'company_id'));
