# streamlab-api latency SLO burn

Pages when 99% of GET /api/videos must finish under 500 ms and the budget burns over 14.4x.

## Check

1. `list_alerts`: is the availability SLO burning too? If so, start with api-availability.
2. Compare the API's p99 (`http_request_duration_seconds`) with the database round trip
   (`streamlab_db_query_duration_seconds`) and the server-side time (`pg_stat_statements_mean_exec_time`).
   - Round trip slow, server time normal: latency between the API and Postgres (network, proxy).
   - Server time slow too: a slow query or lock contention in Postgres.
3. Tail the `api` and `postgres` logs for slow-query warnings.

## Mitigate

Escalate to the database owner. Do not restart Postgres during business hours.
