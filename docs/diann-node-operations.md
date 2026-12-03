# DIA-NN processor node operations

The default Compose service named `processor` is the pinned DIA-NN 2.7.0 +
Nextflow 26.10.6 worker. It reports engine `diann`, version `2.7.0`, and profile
`diann:2.7.0`; it reads raw files and references read-only, writes results, and
keeps Nextflow scratch data in a Docker volume. This replaces the old generic
command processor and the separate `processor-diann` profile service.

## Choose a node runtime

For the maxquant Windows processor, use the repository's **native WSL2**
worker. WSL runs Python, Java, and Nextflow; the workflow invokes the installed
Windows DIA-NN executable. This avoids requiring Docker Desktop on that
computer. The separate Compose processor remains available for deployments
that operate the pinned Linux worker image.

Mount the Samba shares in WSL at `/mnt/msconnect/raw`,
`/mnt/msconnect/results`, and `/mnt/msconnect/shared`. The configured shares
are `msconnect-raw`, `msconnect-results`, and `msconnect-shared`; raw and
shared are read-only and results is writable. On the current Ethernet network,
the API is `http://10.55.69.67:8083/api` and Samba is TCP 445 on `10.55.69.67`.
Do not use the old Tailscale address. Confirm TCP 445 from the Windows client
and TCP 8083 before mounting/starting the worker.

## Pull and update a live server

Run this from the deployment checkout on the live server. Back up the database
first and review pending jobs before replacing the worker; starting a processor
lets it claim eligible queued jobs.

For a Postgres deployment, create a backup before updating:

```sh
sudo ops/backup-msconnect-postgres.sh \
  --project-dir /opt/msconnect2 \
  --env-file /opt/msconnect2/.env \
  --project-name msconnect-methodlab \
  --output /srv/msconnect-methodlab/backup/database/msconnect-pre-diann.dump
```

```sh
cd /opt/msconnect2
git status --short
git fetch origin
git switch main
git pull --ff-only origin main

scripts/check-production-env.sh /opt/msconnect2/.env
```

If the checkout has local changes, stop and preserve/reconcile them before
pulling. Keep the deployment `.env` outside Git and mode `0600`. It must contain
the API/database settings, durable mount paths, and `MSCONNECT_PROCESSOR_TOKEN`.
Set `MSCONNECT_DIANN_IMAGE` to the approved image name if it is in a registry;
otherwise Compose builds the pinned image locally from this checkout.
If the existing env file still pins DIA-NN 2.0, update `MSCONNECT_DIANN_IMAGE`
to `msconnect-processor-diann:2.7.0-nextflow` (or the matching private-registry
tag) before building.

Use the deployment's existing Compose project name, `.env`, and overlays. The
examples below use `msconnect-methodlab`:

```sh
docker compose -p msconnect-methodlab --env-file /opt/msconnect2/.env \
  -f docker-compose.msconnect2.server.yml -f docker-compose.production.yml \
  config --services

# Stop only the current processor while keeping the API and database online.
docker compose -p msconnect-methodlab --env-file /opt/msconnect2/.env \
  -f docker-compose.msconnect2.server.yml -f docker-compose.production.yml \
  stop processor

# Build the updated API and pinned DIA-NN worker, then start the server.
docker compose -p msconnect-methodlab --env-file /opt/msconnect2/.env \
  -f docker-compose.msconnect2.server.yml -f docker-compose.production.yml \
  up -d --build web nginx postgres

docker compose -p msconnect-methodlab --env-file /opt/msconnect2/.env \
  -f docker-compose.msconnect2.server.yml -f docker-compose.production.yml \
  exec web python manage.py migrate

curl -f http://127.0.0.1/readyz/
```

For TLS terminated by a separate proxy, check the public `/readyz/` URL as
well. After confirming the queue contains work you intend to run, either build
the image on the server or pull its approved registry tag, then start the
worker:

```sh
docker compose -p msconnect-methodlab --env-file /opt/msconnect2/.env \
  -f docker-compose.msconnect2.server.yml -f docker-compose.production.yml \
  build processor

# Use this instead of `build` when the approved image is already in a registry.
docker compose -p msconnect-methodlab --env-file /opt/msconnect2/.env \
  -f docker-compose.msconnect2.server.yml -f docker-compose.production.yml \
  pull processor

docker compose -p msconnect-methodlab --env-file /opt/msconnect2/.env \
  -f docker-compose.msconnect2.server.yml -f docker-compose.production.yml \
  up -d processor

docker compose -p msconnect-methodlab --env-file /opt/msconnect2/.env \
  -f docker-compose.msconnect2.server.yml -f docker-compose.production.yml \
  ps processor
docker compose -p msconnect-methodlab --env-file /opt/msconnect2/.env \
  -f docker-compose.msconnect2.server.yml -f docker-compose.production.yml \
  logs --tail=100 processor
```

The processor can also be started by the Linux systemd helper with
`ops/install-msconnect-node.sh --role processor`; its default service list is
now `processor` and therefore uses this DIA-NN image.

### Keep the existing `processor-1` record

The default service keeps the existing agent name `processor-1` unless
`DIANN_AGENT_NAME` is set. Its next heartbeat updates that row to engine
`diann`; existing job history remains attached. If you prefer a new name, set
`DIANN_AGENT_NAME` in `.env`, provision that same name in Admin → Agent setup,
and retire the old node after the new one reports healthy. Do not run the old
generic processor and the DIA-NN worker concurrently under one name.

For the built-in server worker, the container reads
`MSCONNECT_PROCESSOR_TOKEN` from `.env`. For remote workers, provision a
separate key per computer in Admin → Agent setup and keep it only in that
computer's private env file.

### Provision the server-local worker with an individual key

For a fresh node identity, create a processor in Admin → Agent setup and choose
`diann-server-01`. Put the one-time key into the server `.env` as
`MSCONNECT_PROCESSOR_TOKEN` and set `DIANN_AGENT_NAME=diann-server-01`. Keep the
file mode `0600`, then start the `processor` service. The one-time key is active
when the node is created, so its setup script can check the connection without
an extra activation step. On an existing deployment where `processor-1` is already registered,
either continue using its configured service token and existing name or create
a new identity and retire `processor-1` after the new node reports healthy.

## Add a Windows/WSL2 node

1. Install WSL2 with Ubuntu and open the Ubuntu terminal. Install the native
   prerequisites using the generated setup block; Docker Desktop is not
   required for this node:

   ```sh
   python3 --version
   java -version
   nextflow -version
   ```

2. In **Admin → Agent setup**, register a DIA-NN processor with a unique name
   and use the WSL2 setup block. Enter the Ethernet API URL and the server's
   hyphenated share names. The one-time key is active immediately. Run the
   generated block inside Ubuntu/WSL, not PowerShell. Keep SMB credentials in
   the root-only CIFS credentials file; the worker env file holds the processor
   key and runtime configuration.

3. Confirm the setup reports the API reachable, all three CIFS mounts point to
   `10.55.69.67`, and raw/shared are readable while results is writable. Run
   the generated `discover` and `check` commands. Confirm the node reports
   DIA-NN `2.7.0` and that the shared version catalog contains the matching
   WSL executable path.

4. Validate in two stages. First run DIA-NN 2.7.0 locally on maxquant against
   one raw file on that computer and a compatible local reference. Then queue
   one MSConnect job and confirm the worker reads input from the raw share,
   writes report/log/manifest files to the results share, and the server
   imports them. The first stage verifies the engine/input combination; the
   second verifies API, network mounts, scheduling, and output handoff.

5. Start in the foreground for the first supervised job:

   ```powershell
   .\processor\run.ps1 -ProjectDir C:\MSConnect2 -EnvFile '\\wsl.localhost\Ubuntu\home\rtklab\.config\msconnect\diann-worker.env' -WslProjectDir /mnt/c/MSConnect2 -Distro Ubuntu -Action run
   ```

   The worker claims all eligible jobs automatically, so inspect the queue
   before starting it. For sign-in startup, use `processor\install.ps1` and
   verify the scheduled task exists and runs under the interactive Windows
   user.

## Native WSL2 without Docker

For more details on network troubleshooting, runtime setup, and the verified
maxquant checkpoint, see [native WSL2 processor setup lessons](native-wsl2-processor-setup-lessons.md).
