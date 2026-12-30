-- Install as a migration owner. The application role may not bypass RLS.
CREATE TABLE IF NOT EXISTS foundry_records (
  workspace text NOT NULL,
  task_id text NOT NULL,
  collection text NOT NULL,
  key text NOT NULL,
  value jsonb NOT NULL,
  PRIMARY KEY (workspace, task_id, collection, key)
);
CREATE UNIQUE INDEX IF NOT EXISTS foundry_session_owner
  ON foundry_records(workspace, key) WHERE collection='sessions';
CREATE INDEX IF NOT EXISTS foundry_dashboard_head
  ON foundry_records(workspace, task_id, ((value->>'seq')::bigint) DESC)
  WHERE collection='finance/dashboards';
-- A refresh can legitimately return the same rows for two periods. Its
-- publication identity is checked by SourceRefreshService under the task lock.
-- Install the upload-only constraint before retiring the earlier broad index.
CREATE UNIQUE INDEX IF NOT EXISTS foundry_upload_source
  ON foundry_records(workspace, task_id, (value->>'source_hash'))
  WHERE collection='datasets' AND NOT (value->'metadata' ? 'derived_from')
    AND (value->'transformation'->>'basis') IS DISTINCT FROM 'source_refresh_batch'
    AND NOT (value ? 'duplicate_allowed');
DROP INDEX IF EXISTS foundry_source;
CREATE TABLE IF NOT EXISTS foundry_sequences (
  workspace text NOT NULL, task_id text NOT NULL, n bigint NOT NULL,
  PRIMARY KEY(workspace, task_id)
);
CREATE TABLE IF NOT EXISTS foundry_events (
  workspace text NOT NULL, id bigint GENERATED ALWAYS AS IDENTITY,
  task_id text NOT NULL, stream text NOT NULL, payload jsonb NOT NULL,
  PRIMARY KEY(workspace, id)
);
CREATE INDEX IF NOT EXISTS foundry_event_cursor ON foundry_events(workspace, task_id, stream, id);
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['foundry_records','foundry_sequences','foundry_events'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',t);
    EXECUTE format('DROP POLICY IF EXISTS workspace_scope ON %I',t);
    EXECUTE format('CREATE POLICY workspace_scope ON %I USING (workspace=current_setting(''foundry.workspace'', true)) WITH CHECK (workspace=current_setting(''foundry.workspace'', true))',t);
  END LOOP;
END $$;
