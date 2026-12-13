# streamlab-api crash loop

Fires when Prometheus cannot scrape the API, or its process restarted more than 3 times in 5 minutes.
A crash-looping API stops exporting metrics, so the SLO alerts can go quiet.

## Check

1. `run_command` `docker ps`: is `gameday-api-1` restarting? `docker inspect` shows the exit code
   (137 = killed, often OOM or an external kill).
2. `tail_logs` `api`: repeated start-up lines with no error before them mean the process is being killed.
3. Check whether a deploy happened just before the restarts started.

## Mitigate

Roll back the last deploy if there was one; otherwise escalate to the platform owner.
