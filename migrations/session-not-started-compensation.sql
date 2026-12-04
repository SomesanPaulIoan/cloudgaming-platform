-- A session that never becomes usable is still an interrupted customer
-- session. It is not billed, but receives the mandatory 60-minute bonus.
UPDATE compensation_rules
SET bonus_seconds = 3600, updated_at = clock_timestamp()
WHERE code = 'SESSION_NOT_STARTED' AND bonus_seconds = 0;
