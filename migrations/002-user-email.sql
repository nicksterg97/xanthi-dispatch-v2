-- Additive, safe to run on either legacy or migrated schema as postgres.
BEGIN;
SET LOCAL lock_timeout='10s';
SELECT pg_advisory_xact_lock(6503087);
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS email text NOT NULL DEFAULT '';
COMMIT;
