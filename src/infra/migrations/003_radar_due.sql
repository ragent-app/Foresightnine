CREATE INDEX IF NOT EXISTS research_state_radar_due_idx
ON research_state_documents ((document->>'next_check_at'), document_key)
WHERE collection = 'watch_subscriptions' AND document->>'enabled' = 'true';

CREATE INDEX IF NOT EXISTS research_state_continuous_topic_idx
ON research_state_documents ((document->>'account_id'), (document->>'topic_id'), (document->>'created_at'), document_key)
WHERE collection = 'continuous_research_snapshots';

CREATE INDEX IF NOT EXISTS research_state_continuous_pending_idx
ON research_state_documents ((document->>'account_id'), (document->>'topic_id'))
WHERE collection = 'continuous_research_snapshots'
  AND document->'pending_proposals' @> '[{"status":"pending"}]'::jsonb
  AND COALESCE(document->>'is_simulated','false') = 'false';
