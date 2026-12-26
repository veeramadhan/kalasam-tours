-- Run only in a separately approved cloud staging database as its owner.
-- Create the two login roles and assign their passwords before this script.
BEGIN;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
DO $$
BEGIN
    IF to_regrole('anon') IS NOT NULL THEN
        EXECUTE 'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon';
    END IF;
    IF to_regrole('authenticated') IS NOT NULL THEN
        EXECUTE 'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM authenticated';
    END IF;
END
$$;

GRANT USAGE ON SCHEMA public TO tradepilot_cloud_worker, tradepilot_cloud_api;

GRANT SELECT ON alembic_version, instruments, research_sessions, historical_bars,
  history_coverage, ml_models, agent_state, agent_records, cloud_evidence,
  market_observations, telegram_state, telegram_deliveries TO tradepilot_cloud_worker;
GRANT SELECT (id) ON users TO tradepilot_cloud_worker;
GRANT INSERT, UPDATE ON instruments, agent_state, agent_records, historical_bars,
  history_coverage, market_observations, telegram_state, telegram_deliveries
  TO tradepilot_cloud_worker;
GRANT INSERT ON research_sessions, cloud_evidence TO tradepilot_cloud_worker;

GRANT SELECT ON ALL TABLES IN SCHEMA public TO tradepilot_cloud_api;
GRANT INSERT, UPDATE ON auth_sessions, cloud_login_window, agent_state TO tradepilot_cloud_api;
GRANT UPDATE (password_hash) ON users TO tradepilot_cloud_api;
GRANT INSERT ON audit_logs, agent_records TO tradepilot_cloud_api;
GRANT UPDATE (cancel_requested) ON research_jobs TO tradepilot_cloud_api;
COMMIT;
