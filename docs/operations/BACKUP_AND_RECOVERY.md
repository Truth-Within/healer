# Backup and Recovery

Targets for a future production environment (none exists yet). **RPO ≤ 15 minutes, RTO ≤ 4 hours.**

## What must be backed up
| Asset | Method | Retention |
|---|---|---|
| PostgreSQL (all tables incl. audit) | managed point-in-time recovery (WAL) + daily logical dump (`pg_dump -Fc`) | PITR 14 days; daily 35 days; monthly 12 months |
| Encrypted file store (`HEALER_FILE_STORAGE_DIR` or object store) | versioned object storage or daily snapshot | 35 days |
| `HEALER_FILE_ENCRYPTION_KEY`, `HEALER_JWT_SECRET` | secret manager with versioning; offline sealed copy held by two named people | indefinite |
| Infrastructure config | this repository + environment config in the secret manager | git history |

Files are encrypted by the application, so file backups are useless without the key, and the key is useless without
the files: store them separately. Backups must be encrypted at rest and kept in the approved hosting region.

## Database backup commands
```bash
# Logical dump (run from a host with network access to the DB; credentials from the secret manager)
pg_dump --format=custom --no-owner --file=healer-$(date -u +%Y%m%dT%H%MZ).dump "$DATABASE_URL"
```

## Restore procedure (tested only in development so far)
1. Declare an incident (see `INCIDENT_RESPONSE.md`); stop the worker to avoid sending duplicate messages.
2. Create a **new** database instance; never restore over the damaged one.
3. Restore: PITR to the chosen timestamp, or
   `createdb healer_restore && pg_restore --no-owner --dbname=healer_restore <dump>`.
   The target needs the `postgis`, `citext` and `btree_gist` extensions available.
4. Run `alembic current` to confirm the schema version matches the deployed code; `alembic upgrade head` if the dump
   predates the current release.
5. Restore the file store to the same point in time; verify a sample of documents decrypts (download through the API
   as a test patient in staging).
6. Point the API at the restored database, start the API, check `/health/ready`, then start the worker.
7. Reconcile anything after the restore point: payment provider events (re-delivered webhooks are idempotent),
   outbound messages, appointments created in the gap (notify affected users).

## Testing
Restore drills quarterly into an isolated environment, timed against RTO, with a written record. **Not yet
performed** — no production or staging environment exists.

## Deletion and backups
Data erased on a deletion request remains in backups until they expire (≤ 35 days for dailies, 12 months for
monthlies). State this in the privacy notice; on restore, re-apply erasures recorded after the backup point.
