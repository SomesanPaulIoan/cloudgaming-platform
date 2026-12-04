BEGIN;
CREATE OR REPLACE VIEW session_transition_timings AS
SELECT session_id,state,at,
       lag(at) OVER (PARTITION BY session_id ORDER BY id) AS previous_at,
       EXTRACT(epoch FROM at-lag(at) OVER (PARTITION BY session_id ORDER BY id))::double precision
           AS duration_seconds
FROM events;
COMMIT;
