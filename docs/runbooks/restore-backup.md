# Restore a backup

The `postgres-backup` CronJob writes a `pg_dump` (custom format) to the
`postgres-backups` volume every night at 02:30 UTC and keeps the last seven.

> Reference data can always be regenerated from the images:
> `./deploy.sh --tag <sha> --force-reload`. Restoring a dump is faster and
> also recovers anything loaded by hand.

## List backups

```bash
kubectl -n railway run backup-shell --rm -it --restart=Never --image=busybox \
  --overrides='{"spec":{"volumes":[{"name":"b","persistentVolumeClaim":{"claimName":"postgres-backups"}}],
    "containers":[{"name":"backup-shell","image":"busybox","stdin":true,"tty":true,
    "command":["ls","-lh","/backups"],"volumeMounts":[{"name":"b","mountPath":"/backups"}]}]}}'
```

## Take a backup now

```bash
kubectl -n railway create job --from=cronjob/postgres-backup backup-manual-$(date +%s)
```

## Restore

1. Stop the writers so nothing changes the database during the restore:

   ```bash
   kubectl -n railway scale deploy/simulation-worker deploy/simulation-api --replicas=0
   ```

2. Run `pg_restore` from a pod that mounts the backup volume:

   ```bash
   kubectl -n railway apply -f - <<'YAML'
   apiVersion: v1
   kind: Pod
   metadata:
     name: postgres-restore
     namespace: railway
   spec:
     restartPolicy: Never
     securityContext: { runAsUser: 999, runAsGroup: 999, fsGroup: 999 }
     volumes:
       - name: backups
         persistentVolumeClaim: { claimName: postgres-backups }
     containers:
       - name: restore
         image: postgis/postgis:18-3.6
         envFrom: [{ secretRef: { name: postgres-secrets } }]
         command: ["sh", "-ec"]
         args:
           - |
             export PGPASSWORD="$POSTGRES_PASSWORD"
             file="$(ls -1t /backups/*.dump | head -1)"   # or a specific file
             echo "restoring $file"
             pg_restore --host postgres-service --username "$POSTGRES_USER" \
               --dbname "$POSTGRES_DB" --clean --if-exists --no-owner "$file"
         volumeMounts: [{ name: backups, mountPath: /backups }]
   YAML
   kubectl -n railway logs -f pod/postgres-restore
   kubectl -n railway delete pod postgres-restore
   ```

3. Start the writers again and let the worker rebuild its snapshot:

   ```bash
   kubectl -n railway scale deploy/simulation-worker --replicas=1
   kubectl -n railway scale deploy/simulation-api --replicas=1
   kubectl -n railway exec deploy/redis -- redis-cli SET system:reference-data:generation "restore-$(date +%s)"
   ```

The HPA scales `simulation-api` back up as needed.

## Off-node copies

The backup volume lives on the same node as the database. For real disaster
recovery copy `/backups` off the node (object storage, restic) on a schedule.
