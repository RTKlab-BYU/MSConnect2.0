# Archive Storage Operations

MSConnect stores archive metadata in its database and archive ZIP files on configured filesystem roots. The `archive-worker` service checks for imported or processed raw files on its interval (300 seconds by default), writes one archive copy, then writes a verified copy to every configured backup root. The worker keeps the source raw file in active storage.

Use **Administration → Storage & archives** to review mounted root capacity, archive records and copies, project filtering, and acquisition/processing node heartbeats. The page reports what the server containers can see; it cannot mount a device or change Docker host mounts.

## Storage tiers and redundancy

Configure paths inside the worker container with:

```dotenv
MSCONNECT_ARCHIVE_ROOTS=/data/archive,/data/archive-2
MSCONNECT_BACKUP_ROOTS=/data/backup,/data/backup-offsite
MSCONNECT_STORAGE_WARN_PERCENT=80
MSCONNECT_STORAGE_BLOCK_PERCENT=95
```

The worker chooses one archive root with enough free bytes and below the block threshold, preferring the lowest used percentage. It writes a backup copy to **each** configured backup root. Mount every listed container path into the `archive-worker` service in `docker-compose.yml`; environment settings alone do not make host drives visible in Docker. Keep each copy in a separate failure domain where possible: separate disk/device first, then separate host or site for disaster recovery.

Adding an archive root changes placement for future archive jobs; it does not rebalance or copy historical archives to the new root. Adding a backup root causes the worker to create the missing backup copy for previously archived files on later passes.

Example host mounts for two archive and two backup roots:

```yaml
    volumes:
      - ${RAW_STORAGE_HOST_PATH:-./raw-storage}:/data/raw:ro
      - ${ARCHIVE_HOST_PATH:-./archives}:/data/archive
      - ${ARCHIVE_HOST_PATH_2:-./archives-2}:/data/archive-2
      - ${BACKUP_HOST_PATH:-./backups}:/data/backup
      - ${BACKUP_HOST_PATH_2:-./backups-2}:/data/backup-offsite
```

Set host-side paths in the deployment `.env`, mount the physical or network devices on the host, and make the directories readable/writable by the container user. For a new root, add its volume mapping and its `/data/...` path to the matching comma-separated setting. Then recreate the worker:

```sh
docker compose up -d --build archive-worker
docker compose exec archive-worker python manage.py storage_capacity_report
```

The storage page prepares these host-side Compose and `.env` edits. It does not edit deployment files or mount hardware directly. After the worker restarts, it automatically picks up imported and processed files that still need verified copies.

## Operating and verifying the archive

Run a one-time pass or let the continuous service process the backlog:

```sh
docker compose run --rm archive-worker python manage.py archive_raw_files --limit 50
docker compose up -d archive-worker
docker compose exec web python manage.py verify_archives --restore-test --limit 100
docker compose exec web python manage.py generate_operations_report --output /app/data/operations-report.txt
```

The admin storage page lists the latest 100 archive records by default and can filter records by project or search filename, project code, and archive path. Use the project filter to review a project’s raw-file collection and confirm that each archive and backup copy is verified.

The worker limit applies to successful archives. Already-complete records do not consume the limit, and a failed file is logged while the worker continues through the batch. Fix the source path, mount, permissions, or free-space issue shown in the error; the next pass retries that file.

## Cold storage and retention

The current application supports mounted, online filesystem roots. It does not move files to an offline tape, cloud lifecycle tier, or unmounted disk, and it does not delete active raw files after archival. Do not move or remove files behind the database’s recorded paths: verification and restore use those paths.

For a mounted cold tier, configure it as an archive or backup root and keep it mounted whenever verification or restore is needed. The worker may write new archives there; the tier is not an automatic retention destination or tiering policy. Keep the hot raw copy until the lab has approved a retention policy and completed a restore drill from the intended cold copy.

Offline or object-store cold storage needs a future storage adapter with explicit copy state, lifecycle/retention rules, and restore-to-online workflow. Until then, use the filesystem archive and backup roots as durable online copies, verify checksums regularly, run restore tests on a sample, and keep a separate database backup so archive metadata can be recovered with the files.

## Remote hosts and additional workers

The archive command accesses Django’s database and the raw/archive files directly. It is not currently a remote token-authenticated agent. A remote archive host must run the matching MSConnect application version, reach the database, read the raw storage paths recorded in the database, and write all configured archive/backup paths. Restrict database and storage network access to that host and use a private network.

Run only one archive worker against a given database and shared output roots. Workers do not claim or lease individual files yet; concurrent instances can race on the same temporary ZIP path. Scale-out requires a database-backed job claim/lease before adding workers. Processor/acquisition remote-node connectivity does not imply archive-worker connectivity.

`check_agent_runtime --role archive` is not a supported preflight role. The preflight command currently supports acquisition agents and processors only.
