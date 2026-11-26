-- Run with the production role as a read-only check before taking a schema lock.
BEGIN TRANSACTION READ ONLY;

SELECT rig, count(*) AS assigned_sessions
FROM sessions
WHERE rig IS NOT NULL AND state NOT IN ('COMPLETED','FAILED')
GROUP BY rig HAVING count(*) > 1;

-- Nonzero counts require investigation before enabling exclusion constraints.
-- Use table facilities available before scheduling-v2.sql has run.
SELECT count(*) FILTER (WHERE a.rig=b.rig) AS rig_overlaps,
       count(*) FILTER (WHERE a.account_id=b.account_id) AS account_overlaps
FROM gpu_bookings a JOIN gpu_bookings b
  ON a.id<b.id
 AND (a.rig=b.rig OR a.account_id=b.account_id)
 AND a.starts_at<b.ends_at AND b.starts_at<a.ends_at
WHERE to_jsonb(a)->>'released_at' IS NULL
  AND to_jsonb(b)->>'released_at' IS NULL;

SELECT name, installed_version, default_version
FROM pg_available_extensions WHERE name='btree_gist';

COMMIT;
