# streamlab-api availability SLO burn

Pages when more than 0.1% of requests fail and the budget burns over 14.4x.

## Check

1. `query_prometheus` `http_requests_total` by code: which status codes, which routes?
2. Is the API itself up (`up{job="streamlab-api"}`) and stable (`container_restarts_total`)? If not, see api-crash-loop.
3. Tail the `api` logs. Database errors (`connection refused`, pool exhausted) point at Postgres or the
   proxy in front of it; check `pg_up` and `pg_isready`.
4. 5xx from `/thumbnails` come from the CDN and do not count toward this SLO.

## Mitigate

If the database is unreachable, escalate to the database owner and post an update every 15 minutes.
