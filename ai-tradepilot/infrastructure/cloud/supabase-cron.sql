-- Install only in approved staging as the project owner. New jobs start inactive.
-- The existing tradepilot-cloud-* jobs are left intact for an explicit cutover.
BEGIN;

CREATE SCHEMA IF NOT EXISTS tradepilot_scheduler;
REVOKE ALL ON SCHEMA tradepilot_scheduler FROM PUBLIC;

CREATE TABLE IF NOT EXISTS tradepilot_scheduler.dispatch_log (
    tick timestamptz NOT NULL,
    recovery boolean NOT NULL,
    http_status integer,
    github_run_id bigint,
    PRIMARY KEY (tick, recovery)
);
REVOKE ALL ON TABLE tradepilot_scheduler.dispatch_log FROM PUBLIC;

CREATE OR REPLACE FUNCTION tradepilot_scheduler.dispatch_research(recovery_run boolean)
RETURNS void
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog
AS $function$
DECLARE
    tick_at timestamptz := date_trunc('minute', now());
    ist_day date := (now() AT TIME ZONE 'Asia/Kolkata')::date;
    day_start timestamptz := ist_day::timestamp AT TIME ZONE 'Asia/Kolkata';
    dispatch_ref constant text := 'main';
    calendar jsonb;
    report_due timestamptz;
    agent record;
    token text;
    response_status integer;
    response_body text;
    run_identifier text;
BEGIN
    -- Serialize the budget check and dispatch intent across both cron paths.
    IF NOT pg_try_advisory_xact_lock(870109) THEN
        RETURN;
    END IF;
    SELECT windows INTO calendar FROM public.research_sessions WHERE day = ist_day;
    IF calendar = '[]'::jsonb THEN
        RETURN;
    END IF;
    SELECT user_id, heartbeat, runtime INTO agent FROM public.agent_state WHERE mode = 'running';
    IF NOT FOUND THEN
        RETURN;
    END IF;
    IF recovery_run THEN
        SELECT max((bounds->>1)::timestamptz) + interval '5 minutes' INTO report_due
        FROM jsonb_array_elements(calendar) AS boundaries(bounds);
        IF agent.heartbeat >= tick_at - interval '4 minutes'
            AND agent.runtime->>'cloud_day' = ist_day::text
            AND agent.runtime->>'state' <> 'data_unavailable'
            AND (
                report_due IS NULL OR tick_at < report_due + interval '5 minutes'
                OR EXISTS (
                    SELECT 1 FROM public.telegram_deliveries
                    WHERE user_id = agent.user_id AND event_key = 'report:' || ist_day::text
                )
            )
            AND NOT EXISTS (
                SELECT 1 FROM public.telegram_deliveries
                WHERE user_id = agent.user_id AND status = 'pending'
                    AND kind IN ('market_open', 'market_update', 'market_close', 'report')
                    AND available_at <= now()
                    AND (expires_at IS NULL OR expires_at > now())
                    AND (attempts = 0 OR error IS NOT NULL)
            )
        THEN
            RETURN;
        END IF;
        IF (SELECT count(*) FROM tradepilot_scheduler.dispatch_log
            WHERE recovery AND tick >= day_start AND tick < day_start + interval '24 hours') >= 3
        THEN
            RETURN;
        END IF;
    END IF;

    INSERT INTO tradepilot_scheduler.dispatch_log(tick, recovery) VALUES (tick_at, recovery_run)
    ON CONFLICT DO NOTHING;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    DELETE FROM tradepilot_scheduler.dispatch_log WHERE tick < now() - interval '45 days';

    SELECT nullif(decrypted_secret, '') INTO token FROM vault.decrypted_secrets
    WHERE name = 'tradepilot_github_actions_dispatch_token';
    IF token IS NOT NULL THEN
        BEGIN
            SET LOCAL http.curlopt_connecttimeout_ms = '3000';
            SET LOCAL http.curlopt_timeout_ms = '8000';
            SELECT response.status, response.content INTO response_status, response_body
            FROM extensions.http(ROW(
                'POST',
                'https://api.github.com/repos/velmirai/tradepilot-ai/actions/workflows/scheduled-research.yml/dispatches',
                ARRAY[
                    extensions.http_header('Accept', 'application/vnd.github+json'),
                    extensions.http_header('Authorization', 'Bearer ' || token),
                    extensions.http_header('User-Agent', 'TradePilot-Supabase-Cron'),
                    extensions.http_header('X-GitHub-Api-Version', '2026-03-10')
                ],
                'application/json',
                jsonb_build_object('ref', dispatch_ref, 'inputs', jsonb_build_object(
                    'operation', 'research',
                    'send_telegram', true,
                    'scheduled_tick', to_char(tick_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"')
                ))::text
            )::extensions.http_request) AS response;
        EXCEPTION WHEN OTHERS THEN
            -- An HTTP timeout can mean GitHub accepted the request. Keep the intent and
            -- let the next watchdog tick check PostgreSQL, rather than immediately resend.
            response_status := NULL;
        END;
    END IF;
    IF response_status = 200 THEN
        BEGIN
            run_identifier := response_body::jsonb->>'workflow_run_id';
        EXCEPTION WHEN invalid_text_representation THEN
            run_identifier := NULL;
        END;
    END IF;
    UPDATE tradepilot_scheduler.dispatch_log
    SET http_status = response_status,
        github_run_id = CASE WHEN run_identifier ~ '^[0-9]{1,18}$' THEN run_identifier::bigint END
    WHERE tick = tick_at AND recovery = recovery_run;
END;
$function$;
REVOKE ALL ON FUNCTION tradepilot_scheduler.dispatch_research(boolean) FROM PUBLIC;

DO $install$
DECLARE
    job record;
    job_id bigint;
BEGIN
    IF to_regprocedure('cron.schedule(text,text,text)') IS NULL
        OR to_regprocedure('extensions.http(extensions.http_request)') IS NULL THEN
        RAISE EXCEPTION 'Enable Supabase Cron and the http extension in the extensions schema';
    END IF;
    IF coalesce(current_setting('cron.timezone', true), 'GMT') NOT IN ('UTC', 'GMT', 'Etc/UTC') THEN
        RAISE EXCEPTION 'TradePilot Cron expressions require UTC';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname IN ('anon', 'authenticated', 'tradepilot_cloud_api', 'tradepilot_cloud_worker')
          AND has_table_privilege(oid, 'vault.decrypted_secrets', 'SELECT')
    ) THEN
        RAISE EXCEPTION 'Restrict access to Vault before installing the TradePilot dispatcher';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM vault.decrypted_secrets
        WHERE name = 'tradepilot_github_actions_dispatch_token' AND decrypted_secret <> ''
    ) THEN
        RAISE EXCEPTION 'Add the repository-scoped TradePilot dispatch credential in Vault';
    END IF;

    FOR job IN SELECT * FROM (VALUES
        ('tradepilot-reliability-open',      '35,45 3 * * 1-5',    false),
        ('tradepilot-reliability-session',   '1,16,31,46 4-9 * * 1-5', false),
        ('tradepilot-reliability-close',     '1,6,20 10 * * 1-5',  false),
        ('tradepilot-reliability-watch-open','50 3 * * 1-5',      true),
        ('tradepilot-reliability-watch-day', '5,20,35,50 4-9 * * 1-5', true),
        ('tradepilot-reliability-watch-end', '10,25 10 * * 1-5',   true)
    ) AS schedule(name, expression, recovery)
    LOOP
        IF NOT EXISTS (SELECT 1 FROM cron.job WHERE jobname = job.name AND username = current_user)
        THEN
            job_id := cron.schedule(
                job.name, job.expression,
                'SELECT tradepilot_scheduler.dispatch_research(' || job.recovery::text || ')'
            );
            PERFORM cron.alter_job(job_id, active := false);
        END IF;
    END LOOP;
END;
$install$;

COMMIT;

SELECT jobname, schedule, active
FROM cron.job
WHERE username = current_user AND jobname LIKE 'tradepilot-reliability-%'
ORDER BY jobname;
