"""Read only due subscriptions, without loading the account's complete history."""
from datetime import datetime, timezone

from .storage import PostgresDocumentRepository
from .storage import account_items


def _rows(repository, sql, parameters):
    cursor = repository._ambient_cursor()
    if cursor is not None:
        cursor.execute(sql, parameters)
        return cursor.fetchall()
    with repository._connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return cursor.fetchall()


def due_subscriptions(repository, now: datetime, limit: int, leases=None):
    if isinstance(repository, PostgresDocumentRepository):
        # UTC ISO strings retain chronological order and support a JSONB expression index.
        cutoff = now.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')
        sql = """SELECT s.document_key, s.document FROM research_state_documents s
                 LEFT JOIN research_state_documents l ON l.collection = 'runtime_maintenance_leases'
                   AND l.document_key = 'lease:radar_sub:' || s.document_key
                 WHERE s.collection = 'watch_subscriptions' AND s.document->>'enabled' = 'true'
                   AND (s.document->>'next_check_at' IS NULL OR s.document->>'next_check_at' <= %s)
                   AND (l.document IS NULL OR COALESCE((l.document->>'lease_expires_ts')::double precision, 0) <= %s)
                 ORDER BY s.document->>'next_check_at' NULLS FIRST, s.document_key LIMIT %s"""
        rows = _rows(repository, sql, (cutoff, now.timestamp(), limit))
        return [repository._value_loader(repository._document_from_row(row[1:])) for row in rows]
    values = [v for _, v in repository.items() if v.enabled and (v.next_check_at is None or v.next_check_at <= now)]
    if leases is not None:
        values = [v for v in values if float((leases.get(f'lease:radar_sub:{v.subscription_id}') or {}).get('lease_expires_ts') or 0) <= now.timestamp()]
    values.sort(key=lambda s: (s.next_check_at or datetime.min.replace(tzinfo=timezone.utc), s.account_id, s.subscription_id))
    return values[:limit]


def topic_snapshots(repository, account_id: str, topic_id: str):
    if isinstance(repository, PostgresDocumentRepository):
        sql = """SELECT document_key, document FROM research_state_documents
                 WHERE collection = 'continuous_research_snapshots' AND document->>'account_id' = %s AND document->>'topic_id' = %s
                 ORDER BY document->>'created_at', document_key"""
        rows = _rows(repository, sql, (account_id, topic_id))
        return [repository._value_loader(repository._document_from_row(row[1:])) for row in rows]
    return [v for _, v in account_items(repository, account_id) if getattr(v, "topic_id", None) == topic_id]


def current_topic_snapshot(repository, account_id: str, topic_id: str):
    if isinstance(repository, PostgresDocumentRepository):
        sql = """SELECT document_key, document FROM research_state_documents
                 WHERE collection = 'continuous_research_snapshots' AND document->>'account_id' = %s
                   AND document->>'topic_id' = %s AND COALESCE(document->>'is_simulated', 'false') = 'false'
                 ORDER BY document->>'created_at' DESC, document_key DESC LIMIT 1"""
        rows = _rows(repository, sql, (account_id, topic_id))
        if rows:
            return repository._value_loader(repository._document_from_row(rows[0][1:]))
        return None
    snapshots = topic_snapshots(repository, account_id, topic_id)
    real = [s for s in snapshots if not s.is_simulated]
    return max(real, key=lambda s: (s.created_at, s.snapshot_id), default=None)


def decided_proposal_snapshots(repository, account_id: str, topic_id: str):
    if isinstance(repository, PostgresDocumentRepository):
        sql = """SELECT document_key, document FROM research_state_documents
                 WHERE collection = 'continuous_research_snapshots' AND document->>'account_id' = %s
                   AND document->>'topic_id' = %s AND COALESCE(document->>'is_simulated', 'false') = 'false'
                   AND EXISTS (SELECT 1 FROM jsonb_array_elements(COALESCE(document->'pending_proposals', '[]'::jsonb)) AS proposal
                               WHERE proposal->>'status' IN ('accepted', 'rejected', 'kept_dissent'))
                 ORDER BY document->>'created_at', document_key"""
        rows = _rows(repository, sql, (account_id, topic_id))
        return [repository._value_loader(repository._document_from_row(row[1:])) for row in rows]
    snapshots = topic_snapshots(repository, account_id, topic_id)
    return sorted((s for s in snapshots if not s.is_simulated and any(
        p.status in ("accepted", "rejected", "kept_dissent") for p in s.pending_proposals)),
        key=lambda s: (s.created_at, s.snapshot_id))


def pending_review_snapshots(repository, account_id: str, topic_id: str | None = None):
    """Read pending evidence and just one current real version per affected topic."""
    if isinstance(repository, PostgresDocumentRepository):
        sql = """WITH pending AS (
                  SELECT document_key, document FROM research_state_documents
                   WHERE collection = 'continuous_research_snapshots' AND document->>'account_id' = %s
                     AND COALESCE(document->>'is_simulated','false') = 'false'
                     AND document->'pending_proposals' @> '[{"status":"pending"}]'::jsonb
                     AND (%s::text IS NULL OR document->>'topic_id' = %s)
                 ), topics AS (SELECT DISTINCT document->>'topic_id' AS tid FROM pending)
                 SELECT document_key, document FROM pending
                 UNION ALL
                 SELECT head.document_key, head.document FROM topics
                 CROSS JOIN LATERAL (
                     SELECT document_key, document FROM research_state_documents
                      WHERE collection = 'continuous_research_snapshots' AND document->>'account_id' = %s
                        AND document->>'topic_id' = topics.tid AND COALESCE(document->>'is_simulated','false') = 'false'
                      ORDER BY document->>'created_at' DESC, document_key DESC LIMIT 1
                 ) AS head
                 WHERE NOT EXISTS (SELECT 1 FROM pending WHERE pending.document_key = head.document_key)"""
        rows = _rows(repository, sql, (account_id, topic_id, topic_id, account_id))
        result = [repository._value_loader(repository._document_from_row(row[1:])) for row in rows]
    else:
        real = [s for _, s in account_items(repository, account_id)
                if not s.is_simulated and (topic_id is None or s.topic_id == topic_id)]
        heads, pending = {}, {}
        for s in sorted(real, key=lambda s: (s.created_at, s.snapshot_id)):
            heads[s.topic_id] = s
            if any(p.status == "pending" for p in s.pending_proposals):
                pending[s.snapshot_id] = s
        for tid in {s.topic_id for s in pending.values()}:
            pending[heads[tid].snapshot_id] = heads[tid]
        result = list(pending.values())
    return sorted(result, key=lambda s: (s.created_at, s.snapshot_id))
