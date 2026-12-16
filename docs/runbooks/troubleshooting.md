# Troubleshooting

## Trains do not move or the map is empty

1. Is the worker publishing?

   ```bash
   kubectl -n railway logs deploy/simulation-worker --tail=20
   ```

   - `tick_completed` with `"published": true` every interval: the write
     side is fine, check the gateway (step 2).
   - `"reason": "reference_data_not_ready"`: the snapshot could not be built;
     check that `job/raildbsetup` completed and PostgreSQL is reachable.
   - `tick_failed` with a traceback: a code or data error; roll back
     ([rollback](rollback.md)) and investigate.
   - Nothing at all: the replica is a standby. Check who holds the lease:
     `kubectl -n platform exec deploy/redis -- redis-cli GET system:locks:simulation-worker-leader`.

2. Is the gateway serving the generation?

   ```bash
   curl -fsS https://api.rthfi.com/ready
   curl -s https://api.rthfi.com/metrics | grep -E 'gateway_active_trains|gateway_ws_sessions'
   ```

3. In the browser's network tab, `/ws/trajectory` should receive a
   `snapshot` and then a `delta` every 20 s.

## Delays look stale

```bash
kubectl -n railway port-forward deploy/raildatacollector 8001:8001 &
curl -s localhost:8001/api/v1/status
curl -s -X POST localhost:8001/api/v1/collect/delays
```

`last_run.outcome=source_unavailable` means the SRT tracking service is
down; the previous snapshot expires two hours after the last success, after
which trains run to the timetable.

## The setup job fails

```bash
kubectl -n railway logs job/raildbsetup
```

The log ends with an issue summary per step. A *railroad* failure (import
below the sanity thresholds) means a broken source extract in the image; a
*migrations* failure needs the migration fixed. Fix and release again; the
running services keep serving the previous data meanwhile.

## Requests get 429

The gateway rate-limits each client to `RATE_LIMIT_PER_MINUTE` with a burst
of `RATE_LIMIT_BURST` (per replica). If legitimate clients are limited, check
that `FORWARDED_ALLOW_IPS` lets uvicorn see the real client address behind
Traefik; otherwise every request appears to come from the ingress.
