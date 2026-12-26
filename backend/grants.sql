GRANT USAGE ON SCHEMA public TO monitor_app;
GRANT SELECT ON companies TO monitor_app;
GRANT SELECT, INSERT ON users, devices, identity_mappings, events, collection_coverage,
    policies, policy_versions, alerts, replay_runs, replay_matches TO monitor_app;
GRANT UPDATE ON users, devices, identity_mappings, collection_coverage, policies, policy_versions TO monitor_app;
GRANT UPDATE (status, reviewed_by, reviewed_at) ON alerts TO monitor_app;
GRANT UPDATE (status, coverage_status, events_evaluated, matches_count) ON replay_runs TO monitor_app;
