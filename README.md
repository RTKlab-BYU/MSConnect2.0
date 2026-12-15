# MSConnect

MSConnect is an on-prem SDMS/LIMS scaffold for LC-MS proteomics. The MVP tracks organizational structure, users, projects, experiments, samples, runs, raw files, and peptide/protein result data.

Execution plans live in [`plans/`](plans/), ordered from v1 deployment to legacy transfer, then QC integration and AI integration.

## Stack

- Django
- SQLite
- Docker Compose
- nginx
- Watched-share raw file ingestion
- Repo-embedded acquisition agent and processor agents

## Repository Layout

MSConnect follows a conventional Django project layout with a small extension layer for research tools:

```text
msconnect/              Django project settings, root URLs, WSGI/ASGI
core/                   Canonical LIMS/SDMS models, API, agent auth, processor job lifecycle
ingest/                 Raw-file discovery/import services and result-table import helpers
ui/                     Built React app mount and legacy compatibility URLs
frontend/               React/Vite source for /app/*
capabilities/           Optional researcher/tool Django apps
docker/                 Optional specialized processor image definitions
docs/                   Architecture notes and work logs
incoming/               Host-mounted watched-share input, ignored by git
raw-storage/            Host-mounted managed raw-file storage, ignored by git
results/                Host-mounted processing outputs/artifacts, ignored by git
```

The stable domain model lives in `core`: projects, samples, runs, raw files, processing jobs, derivatives, artifacts, protein/peptide IDs, and quants. New tools should integrate at that boundary instead of duplicating those concepts.

## Domain Model

MSConnect uses a simple hierarchy:

- `Project` is the umbrella record for a study or cohort.
- `Experiment` is one acquisition series under a project.
- `Sample` belongs to one experiment.
- `Run` belongs to one sample.
- `RawFile` is the uploaded file paired to a run.

Minimum project metadata should stay small: lab, code, title, and PI, plus optional status and description. Experiment-level metadata should carry the acquisition-series details: project, name, optional hypothesis, optional dates, and freeform metadata.

Acquisition agent pairing is intentionally filename-first. The planned `expected_filename` on a run/worklist entry is the primary matching contract; `run_name` remains a fallback for legacy or compatibility cases.

## Local On-Prem Run

1. Create the environment file:

```sh
cp .env.example .env
```

2. Build and start the stack:

```sh
docker compose up --build
```

The image build now compiles the React app and boots Django under a startup lock, so the direct Django app is published at `http://localhost:8000/` without a separate manual frontend build. The nginx reverse proxy is published at `http://localhost:8080/` by default so local machines that already use port 80 do not block the stack.

3. On first web startup, MSConnect creates the superuser configured by
   `MSCONNECT_BOOTSTRAP_SUPERUSER_USERNAME`, `MSCONNECT_BOOTSTRAP_SUPERUSER_EMAIL`,
   and `MSCONNECT_BOOTSTRAP_SUPERUSER_PASSWORD` in `.env`. Set those before the
   first `docker compose up`; the bootstrap is skipped once any superuser exists.
   If no password is supplied, a random one is printed once in the web startup log.

4. Open the Django admin:

```text
http://localhost/admin/
```

For app-level invitations, role assignment, and email verification setup, see
[`docs/user-access.md`](docs/user-access.md). The in-app admin page is
`/app/admin/users/`.

## Local Push Checks

Enable the repo-managed Git hooks once per clone:

```sh
make install-hooks
```

After this, `git push` runs the same local gates we expect before GitHub CI:

```sh
make ci-local
```

The gate runs Python lint, frontend lint, rebuilds the Django image from the current tree, runs `manage.py check`, verifies migrations with `makemigrations --check --dry-run`, and runs the Django test suite.

## Agent Services

The deployment now runs three repo-embedded application services from the same image:

- `web`: Django API/UI server
- `acquisition-agent`: instrument-file ingestion agent
- `processor`: queued processing command runner

All three services stay in the same repo and can be deployed together from one tag and one image.

For the first multi-host operational layout, see `docs/three-machine-deployment.md` and the role-specific environment templates under `docs/env.*.example`.

`acquisition agent` and `processor` wait for the `web` healthcheck before starting, and their API client retries transient connection and HTTP 5xx errors. This keeps local three-container simulations from failing during Django migration/startup races.

Long-running services use Docker's `unless-stopped` restart policy. Processing claims are renewable leases: a processor renews its lease while an engine runs, and the API requeues or fails abandoned attempts after the configured recovery grace period. The acquisition agent requires two stable acquisition observations by default before copying a file or vendor directory.

Health and readiness endpoints:

```sh
curl -f http://localhost:8080/healthz/
curl -f http://localhost:8080/readyz/
```

Agent preflight checks verify DNS, TCP connectivity, bearer-token role, API ping, and shared storage before a worker is put into service:

```sh
docker compose run --rm acquisition-agent python manage.py check_agent_runtime --role acquisition_agent --write-test
docker compose run --rm processor python manage.py check_agent_runtime --role processor --engine diann --write-test
```

Each component is a Django management command run from the same container image:

```sh
# Main API/UI server, normally run by docker compose service `web`
python manage.py migrate
python manage.py collectstatic --noinput
gunicorn msconnect.wsgi:application --bind 0.0.0.0:8000

# Watched-share ingestion service, normally run by service `acquisition-agent`
python manage.py run_acquisition_agent --match-run-by-name

# Processing worker service, normally run by service `processor`
python manage.py run_processor_agent

# One-shot utility examples
python manage.py index_mzml_spectra --project 6
python manage.py seed_pride_pxd053992 --import-now --limit 2
```

## Raw File Ingestion

The `acquisition-agent` service polls `INCOMING_RAW_ROOT`, copies recognized raw file paths into `RAW_FILE_STORAGE_ROOT`, and reports imports back to the main API.

Default host paths are:

- `./incoming` for files from the MS computer or mounted network share
- `./raw-storage` for immutable managed raw file storage
- `./data` for SQLite

Lease and acquisition-completeness settings can be tuned per deployment with `MSCONNECT_PROCESSING_LEASE_SECONDS`, `MSCONNECT_PROCESSING_RECOVERY_GRACE_SECONDS`, and `ACQUISITION_AGENT_STABILITY_CHECKS`.

Run one import pass manually:

```sh
docker compose run --rm acquisition-agent python manage.py run_acquisition_agent --once --match-run-by-name
```

Run an acquisition-agent loop:

```sh
docker compose run --rm acquisition-agent python manage.py run_acquisition_agent --match-run-by-name
```

The acquisition agent links files to runs by expected filename first, then falls back to run-name matching when `--match-run-by-name` is enabled.

### Recommended DIA-NN workflow

For real test folders, the cleanest operator flow is acquisition-agent-first with exact filename matching and an explicit two-pass DIA-NN preset:

1. Create a filename-matched worklist before the files are picked up.
2. Put the files under `INCOMING_RAW_ROOT` or mount the source folder there.
3. Use the `DIA-NN speclib build` preset on the first sample from a new chemistry/FASTA/instrument setup.
4. Use the `DIA-NN speclib reuse` preset for later samples on the same setup so they run against the generated speclib instead of rebuilding it.
5. Start the DIANN stack and keep the worker running.
6. Watch the queue and logs while the acquisition agent imports and the DIANN worker claims jobs.

Example:

```sh
docker compose exec web python manage.py create_filename_worklist \
  --code OPS-DIANN \
  --filename SampleA.raw \
  --filename SampleB.raw

make diann-up
make diann-logs
```

Use `--create-placeholders` only when you want the command to synthesize local files under `INCOMING_RAW_ROOT`; for your `/Volumes/T7_Shield/tempDataMS` test set, the real files should be copied or mounted instead.

For DIA-NN project setup, keep researcher choices in `tags.experimental` and let site defaults provide `tags.performance` through deployment metadata. The worker should stay single-threaded per node by default.

## Canonical Docs

Use these docs as the source of truth instead of spreading the same guidance across multiple markdown files:

- `docs/processing-engines.md` for engine, version, and runtime contracts.
- `docs/diann-nextflow-operations.md` for the pinned DIA-NN workflow, shared references, library reuse, and processor setup.
- `docs/diann-node-operations.md` for pulling the release on a live server and bringing up Linux, WSL2, or Docker DIA-NN nodes.
- `docs/three-machine-deployment.md` for the acquisition agent/server/processor topology.
- `docs/live-stack-smoke-runbook.md` for end-to-end verification.
- `docs/app-review-guide.md` for the React `/app/*` surface.
- `docs/findings-plugins.md` for the vendored Claude Code and Codex Findings Workflow plugins and their local installation guides.

## Processing Agent

The processor services claim jobs from the main API, run pinned engine commands on local networked workers or through the optional Slurm profile, and report artifacts back under `RESULTS_ROOT`. Stable acquisition-agent imports queue the per-sample jobs; the Analysis workspace can create snapshot-based project/experiment batches with a dependency-gated DIA-NN multi-file rollup. See `docs/processing-engines.md` for network storage and BYU Slurm setup.

V1 pipeline execution is driven by `ProcessingPipeline.parameters`:

```json
{
  "command": ["my-tool", "--input", "{raw_file_path}", "--out", "{results_dir}"],
  "env": {"PROJECT_CODE": "{run_name}"},
  "working_dir": "{results_dir}",
  "result_files": {
    "protein_table": "proteins.csv",
    "peptide_table": "peptides.tsv"
  }
}
```

Supported result declarations include:

- `protein_table`: CSV/TSV file imported into `ProteinQuant` and `ProteinIdentification`.
- `peptide_table`: CSV/TSV file imported into `PeptideQuant` and `PeptideIdentification`.
- `stats_json`: JSON object copied into `ProcessingJob.stats`.
- `artifact_files`: retained files recorded as `ProcessingJobArtifact` rows.
- `derivatives`: files such as mzML or spectrum indexes recorded as `RawFileDerivative` rows.

The demo showcase and PRIDE smoke utilities seed executable pipeline commands that write protein/peptide CSV artifacts under `RESULTS_ROOT`, so the `processor` container can exercise claim/start/complete/result-import behavior without a DIA-NN installation.

Run one processor pass manually:

```sh
docker compose run --rm processor python manage.py run_processor_agent --once
```

## End-to-End Smoke Test

Use this flow to prove web, acquisition agent, processor, networking, shared storage, queueing, processing, result import, and artifact recording are functioning together:

```sh
docker compose up -d --build web acquisition-agent processor nginx
curl -f http://localhost:8080/readyz/
docker compose run --rm acquisition-agent python manage.py check_agent_runtime --role acquisition_agent --write-test
docker compose run --rm processor python manage.py check_agent_runtime --role processor --engine diann --write-test
docker compose exec web python manage.py create_e2e_smoke_fixture --code E2E-SMOKE
docker compose run --rm acquisition-agent python manage.py run_acquisition_agent --once --match-run-by-name
docker compose run --rm processor python manage.py run_processor_agent --once
docker compose exec web python manage.py verify_e2e_smoke_fixture --code E2E-SMOKE
```

After a successful run, `/app/admin` and `/app/processing/admin` should show green live nodes, current IPs, heartbeat age, and the completed smoke job artifacts.

For a more detailed live-stack checklist, including real DIA-NN file pickup, project/QC dashboard confirmation, and optional archive verification, see [docs/live-stack-smoke-runbook.md](docs/live-stack-smoke-runbook.md).

## Tagged Operations Smoke Test

Use this flow when validating several projects and experiments with sample, HYE, PRTC, library, blank, and wash runs. It uses generated placeholder raw-like files and the repo's generic demo processor, so it does not require licensed DIA-NN or vendor tools.

```sh
docker compose up -d --build web acquisition-agent processor nginx
docker compose exec web python manage.py migrate
docker compose exec web python manage.py create_tagged_operations_fixture --code-prefix OPS-TAGGED
docker compose run --rm acquisition-agent python manage.py run_acquisition_agent --once --match-run-by-name
for i in $(seq 1 12); do docker compose run --rm processor python manage.py run_processor_agent --once; done
docker compose exec web python manage.py verify_tagged_operations_fixture --code-prefix OPS-TAGGED
```

The verifier checks current migrations, acquisition agent imports, run/raw role alignment, HYE and PRTC `qc_program` tags, processable job queueing, completed processor jobs, result imports, artifacts, runtime manifests, and agent heartbeats.

## Lab-Drive Archive and Backup

MSConnect can archive imported raw files to lab-owned mounted drives without S3 or MinIO. Configure active raw storage, archive roots, and backup roots with environment variables:

```sh
RAW_FILE_STORAGE_ROOT=/data/raw
RESULTS_ROOT=/data/results
MSCONNECT_ARCHIVE_ROOTS=/data/archive
MSCONNECT_BACKUP_ROOTS=/data/backup
MSCONNECT_STORAGE_WARN_PERCENT=80
MSCONNECT_STORAGE_BLOCK_PERCENT=95
```

The archive worker creates ZIP files from imported or processed managed raw files or vendor directories, verifies checksums, and records both the logical `RawFileArchive` and each physical `RawFileArchiveCopy`. It chooses one archive root with available capacity and writes a backup copy to every configured backup root. Active raw files are retained; archive creation does not enforce retention or delete source files.

Administrators can review mounted storage capacity, project archive records, copy verification, and connected collection nodes under **Administration → Storage & archives**. Physical disks and network shares must first be mounted on the server and exposed to Docker. The page generates the Compose and `.env` setup needed to add a root; the archive worker then discovers files that need copies on its normal interval.

For multiple archive roots, cold-storage boundaries, remote-host requirements, and restore guidance, see [Archive Storage Operations](docs/archive-storage-operations.md). Cold storage is currently supported only as a mounted filesystem root. The worker is single-instance; do not scale it horizontally until database-backed job claiming is added.

```sh
docker compose exec web python manage.py storage_capacity_report --projected-files 120 --average-raw-gb 4
docker compose run --rm archive-worker python manage.py archive_raw_files --limit 50
docker compose exec web python manage.py verify_archives --restore-test
docker compose exec web python manage.py generate_operations_report --output /app/data/operations-report.txt
```

For continuous archive processing, start the archive worker with the rest of the stack:

```sh
docker compose up -d web acquisition-agent processor archive-worker nginx
```

For real engine routing, create DIA-NN and Skyline worklists from filenames already placed under `incoming/`:

```sh
docker compose exec web python manage.py create_engine_operations_fixture \
  --code OPS-ENGINES \
  --diann-file SampleA.mzML \
  --diann-fasta /data/shared/reference/human.fasta \
  --diann-library /data/shared/reference/project.speclib \
  --skyline-file SampleA.mzML \
  --skyline-document /data/shared/skyline/project.sky

docker compose --profile engines up -d processor processor-skyline
```

DIA-NN jobs use the default `processor` service. Skyline jobs require a compatible `skyline` processor node. One-shot command-runner smoke jobs can still use the default processor when their pipeline has no engine requirement.

## Agent Auth

Acquisition agent and processor containers authenticate to the main API with static bearer tokens:

- `MSCONNECT_ACQUISITION_AGENT_TOKEN`
- `MSCONNECT_PROCESSOR_TOKEN`

Supported raw-like extensions are `.raw`, `.RAW`, `.mzML`, `.mzXML`, `.wiff`, `.scan`, and vendor directory suffixes such as `.d`.

Ingestion failures are persisted in the `IngestionFailure` model (visible in Django admin) with source path, reason, and repeat count.

## Result Table Import

Import protein and peptide result tables and attach them to a `ProcessingJob`:

```sh
docker compose run --rm web python manage.py import_result_tables \
  --job-id 1 \
  --protein-table /app/media/results/proteins.csv \
  --peptide-table /app/media/results/peptides.tsv
```

Expected columns:

- Protein table: `accession` and a quant column (`value`/`abundance`/`intensity`/`quantity`), plus optional `label`, `unit`, `score`, `q_value`, `coverage_percent`, `peptide_count`, `organism`.
- Peptide table: `sequence` and a quant column (`value`/`abundance`/`intensity`/`quantity`), plus optional `modified_sequence`, `charge`, `label`, `unit`, `score`, `q_value`, `retention_time_seconds`, `mz`.

## Adding Researcher Tool Capabilities

Use a Django app for each new tool or service. This keeps experiments modular while preserving one deployment image and one canonical data model.

Create a capability app:

```sh
docker compose run --rm web python manage.py start_capability spectral_library
```

This creates:

```text
capabilities/spectral_library/
  __init__.py
  apps.py
  models.py
  services.py
  api_urls.py
  management/commands/run_spectral_library.py
  tests.py
  README.md
```

Capability apps under `capabilities/` are auto-discovered when they contain `apps.py` and `__init__.py`. You can disable discovery with:

```sh
MSCONNECT_AUTO_DISCOVER_CAPABILITIES=0
```

You can also explicitly install apps with:

```sh
MSCONNECT_EXTRA_APPS=capabilities.spectral_library,capabilities.custom_tool
```

When manually dropping in a Django app folder, make sure its `apps.py` uses the full package path:

```py
class SpectralLibraryConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "capabilities.spectral_library"
    label = "spectral_library"
```

If a capability exposes `api_urls.py`, MSConnect mounts it at:

```text
/api/capabilities/<capability-slug>/
```

If it exposes `urls.py`, MSConnect mounts it at:

```text
/capabilities/<capability-slug>/
```

Development rules for capability apps:

- Put tool-specific wrappers, parsers, and command builders in `services.py`.
- Put long-running or one-shot work in `management/commands/`.
- Store new persisted tool data in the capability app only when it is truly tool-specific.
- Reuse `core` records for shared concepts: `Project`, `Sample`, `Run`, `RawFile`, `ProcessingPipeline`, `ProcessingJob`, `RawFileDerivative`, `ProcessingJobArtifact`, `ProteinQuant`, and `PeptideQuant`.
- For processor integration, create or update a `ProcessingPipeline` whose `parameters.command` calls a management command, writes outputs under `{results_dir}`, and declares `result_files`/`artifact_files`.
- Add migrations with `python manage.py makemigrations <capability_app>` and tests with `python manage.py test <capability_app>`.
- Rebuild/restart Docker after adding a new app so Django settings can discover it.

Minimal processor-capability pattern:

```json
{
  "command": [
    "python",
    "manage.py",
    "run_spectral_library",
    "{job_id}",
    "{results_dir}",
    "--raw-file",
    "{raw_file_path}"
  ],
  "working_dir": "/app",
  "result_files": {
    "protein_table": "proteins.csv",
    "peptide_table": "peptides.csv",
    "stats_json": "stats.json",
    "delimiter": ","
  },
  "artifact_files": [
    {"artifact_type": "raw_output", "path": "tool-report.json", "format": "json"}
  ]
}
```

This lets a researcher drop in a normal Django app, add commands/services for their tool, and wire it through `ProcessingPipeline` without changing the stable `core` workflow.

## Core Workflow

1. Configure University, Facility, Lab, Instruments, and Instrument Configurations.
2. Submit pre-acquisition project intake requests, review them, and promote approved requests to canonical `Project` records.
3. Import raw files from the watched share.
4. Link raw files to Runs.
5. Register processing pipelines and store peptide/protein IDs and quantification outputs.

## React App

The React application is the user-facing UI and is mounted at `/app/*`.

Open the app at:

```text
http://localhost:8000/app/projects
```

Legacy `/ui/*` URLs now redirect to their closest `/app/*` route for bookmark compatibility.

## Retired Legacy UI

The old Django-template UI under `ui/templates/ui/**` and `ui/static/ui/**` has been removed. Django admin, API routes, auth routes, and `/app/*` remain available.

## Backups

Back up these paths together so database records and raw files stay consistent:

- SQLite database: `MSCONNECT_DATA_HOST_PATH`
- raw file storage: `RAW_STORAGE_HOST_PATH`
- processing logs and results: `RESULTS_HOST_PATH`
- media uploads: `MSCONNECT_MEDIA_HOST_PATH`

## Tagged Deployments

Git tags matching `v*.*.*` publish the shared application image to Docker Hub.
Every successful push to `main` also publishes an immutable `main-<commit>`
image after the test job passes. Use that image for method-lab validation, then
promote a reviewed digest or version tag to facility production.

Deploy a tagged release by setting:

```sh
MSCONNECT_IMAGE=docker.io/rtklabgroup/msconnect:vX.Y.Z
```

For the latest tested `main` commit, use:

```sh
MSCONNECT_IMAGE=docker.io/rtklabgroup/msconnect:main-<full-git-sha>
```

Then run:

```sh
docker compose pull
docker compose up -d
```

## HYE Standard

MSConnect uses this fixed HYE composition standard for QC ratios. `A` and `B`
are the two HYE mixtures; `B/A` is the expected abundance ratio for each
organism. Worklists and HYE QC results should use the standard profile recorded
with the acquisition. Changes to these reference values require a new, named
standard version so historical worklists retain their original QC basis.

| Organism | A fraction | B fraction | Ideal B/A |
| --- | ---: | ---: | ---: |
| Homo sapiens | 0.65 | 0.65 | 1.00 |
| Saccharomyces cerevisiae | 0.30 | 0.15 | 0.50 |
| Escherichia coli | 0.05 | 0.20 | 4.00 |
