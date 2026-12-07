# Processing Engines

MSConnect keeps the Django app image separate from heavy or licensed search engines. The default `processor` service remains a generic command runner. Engine-specific workers can be enabled with Compose profiles when the site has approved binaries and licenses.

## Reproducibility Contract

Every processor job writes `runtime-manifest.json` under `RESULTS_ROOT/jobs/<job id>/` and registers it as a processing artifact. The manifest captures:

- adapter name, executable path, declared version, and detected version output
- redacted command line
- job working directory and results directory
- shared storage roots visible to the processor
- host OS, CPU count, Python runtime, hostname, and selected environment variables
- raw input file size, mtime, and SHA-256 when the file is not larger than the hashing limit
- scrubbed pipeline parameters

The same runtime metadata is also stored in `ProcessingJob.stats.runtime` on successful completion. Failed jobs preserve `runtime_manifest_path` when the manifest was written before failure.

For best replication, pipeline definitions should set a pinned `software_version` and, when the default probe is not correct for a vendor CLI, a `version_command` array:

```json
{
  "software_version": "DIA-NN 1.9.2 site build 2026-07",
  "version_command": ["diann"]
}
```

For DIA-NN, use explicit presets instead of implicit guessing:

- `DIA-NN speclib build` runs prediction from the approved FASTA first, then searches the raw input against that library in a separate invocation.
- `DIA-NN speclib reuse` runs later samples against the generated speclib without rebuilding it.
- `DIA-NN smoke test` is a fast launcher check only and is not the production search path.

Keep the DIA-NN worker single-threaded per node by default so the predictor does not saturate CPU or RAM on a shared processor host.

## Shared Storage

Processors need the same logical paths for raw files, result outputs, references, workflows, libraries, and enterprise handoff folders. Configure these roots consistently across Linux containers and Windows workers:

- `RAW_FILE_STORAGE_ROOT`: immutable managed raw-file storage.
- `RESULTS_ROOT`: processor output root where logs, manifests, tables, reports, and exports are written.
- `PROCESSOR_SHARED_STORAGE_ROOT`: top-level shared mount used by processors for references and cross-engine handoff.

Linux containers normally mount these as `/data/raw`, `/data/results`, and `/data/shared`. Windows enterprise workers should mount the same shares at stable paths, for example `Z:\msconnect\raw`, `Z:\msconnect\results`, and `Z:\msconnect\shared`, and run the processor agent with matching environment variables.

## Project Reanalysis Batches

The project workspace's **Analysis** section queues a versioned analysis batch for one experiment or every experiment in a project. A batch captures the DIA-NN pipeline settings, reference paths and SHA-256 checksums, selected sample raw-file IDs, and the requested executor. It queues one sample job per sample-role run, followed by a DIA-NN multi-file experiment job. HYE/PRTC control runs are excluded from the sample set. The experiment job waits for every sample job and writes DIA-NN individual reports and matrices; its outputs remain attached to the batch job so experiment-level results are not attributed to the first sample.

Linux DIA-NN workers consume mzML for Thermo `.raw` acquisitions. With `MSCONNECT_AUTO_QUEUE_SPECTRA_CONVERSION=1`, the acquisition agent queues an msconvert prerequisite for the pre-acquisition DIA-NN pipeline, and the DIA-NN job waits for its ready derivative. Run the `processor-pwiz` conversion service alongside the DIA-NN workers. Bruker `.d` directory acquisitions are consumed directly and skip this conversion path.

Reference FASTA and SPECLIB uploads from project setup are stored under `PROCESSOR_SHARED_STORAGE_ROOT/reference-assets/`, content-addressed by checksum, and shared by workers. An uploaded reference is attached to the project or experiment; the analysis batch snapshots its checksum and verifies that the referenced file still exists before queuing.

Local-backend DIA-NN jobs use the `DIA-NN threads per job` value configured on the processor node that claims the job (default `8`, allowed range `1–128`). This node setting replaces the thread count in a saved project preset while the job runs, so each machine can use its own CPU capacity. Slurm-backend jobs retain the thread count in their batch settings.

## BYU Slurm Executor

The `processor-slurm` Compose profile runs a lightweight API agent on a network host. It claims only jobs marked for the Slurm backend, stages raw inputs and references to an HPC scratch directory with `rsync`, submits an Apptainer command with `sbatch`, renews its API lease while Slurm runs, and syncs all result files back into the shared `RESULTS_ROOT` before completing the job. Reference assets are cached on the HPC shared filesystem by SHA-256, and raw inputs are cached for the lifetime of each analysis batch so individual jobs and the experiment rollup do not repeatedly transfer the same files. Batch input staging is removed after a successful rollup; shared reference cache entries persist for reuse. The remote root must be visible to every compute node; raw/reference sources must be mounted into the agent at their configured paths.

Build or transfer a site-approved DIA-NN SIF to HPC storage, provision an SSH key restricted to the required scratch directory and Slurm commands, and populate a pinned `known_hosts` file. Configure the `MSCONNECT_SLURM_*` settings shown in `docs/env.processor.example`, then start the profile:

```sh
docker compose --profile slurm up -d processor-slurm
docker compose --profile conversion up -d processor-pwiz
```

At minimum, configure `MSCONNECT_SLURM_HOST`, `MSCONNECT_SLURM_USER`, `MSCONNECT_SLURM_REMOTE_ROOT`, and `MSCONNECT_SLURM_CONTAINER_IMAGE`; set the site partition, account, CPUs, memory, and time limit to match BYU allocation policy. Mount the private key at `MSCONNECT_SLURM_SSH_KEY_PATH` and the verified host key file at `MSCONNECT_SLURM_KNOWN_HOSTS_PATH`. The SIF needs DIA-NN and its runtime dependencies, and must be readable from allocated compute nodes. Local processors continue to claim local-executor jobs independently.

For an HPC-only rollout, use the Analysis executor selector to submit a batch to **BYU Slurm**. Select **Local processors** for jobs that should stay on the networked worker pool. Both executor lanes use the same job snapshots and artifact return path. Thermo conversion jobs remain on the local `processor-pwiz` lane; Slurm sample and rollup jobs stage the resulting mzML files.

## Boot Processor Nodes

Each processor node is a long-running Django management command with a processor token, a stable node name, shared storage roots, and an engine identity. The engine identity is reported in heartbeats and appears in `/app/admin` and `/app/processing/admin`.

Linux or container workers:

```sh
MSCONNECT_PROCESSOR_ENGINE=diann \
MSCONNECT_AGENT_NAME=diann-01 \
MSCONNECT_AGENT_TOKEN=<processor-token> \
MSCONNECT_API_BASE_URL=http://msconnect-server:8000/api \
RAW_FILE_STORAGE_ROOT=/mnt/msconnect/raw \
RESULTS_ROOT=/mnt/msconnect/results \
PROCESSOR_SHARED_STORAGE_ROOT=/mnt/msconnect \
.venv/bin/python manage.py run_processor_agent --engine diann
```

Windows enterprise workers:

```powershell
$env:MSCONNECT_PROCESSOR_ENGINE='proteome-discoverer'
$env:MSCONNECT_AGENT_NAME='pd-win-01'
$env:MSCONNECT_AGENT_TOKEN='<processor-token>'
$env:MSCONNECT_API_BASE_URL='http://msconnect-server:8000/api'
$env:RAW_FILE_STORAGE_ROOT='\\nas\msconnect\raw'
$env:RESULTS_ROOT='\\nas\msconnect\results'
$env:PROCESSOR_SHARED_STORAGE_ROOT='\\nas\msconnect'
.\.venv\Scripts\python manage.py run_processor_agent --engine proteome-discoverer
```

Use one node name per live process, such as `diann-01`, `fragpipe-01`, `skyline-win-01`, `spectronaut-win-01`, and `pd-win-01`. For persistent operations, wrap the same command in `systemd`, Docker Compose, Windows Task Scheduler, or a Windows service runner. `pause` and `drain` controls stop a node from claiming new jobs; `stop` and `restart` acknowledge the control and exit the process so the host supervisor can stop or restart it. Run one DIA-NN worker process per node.

Before starting a long-running node, run preflight from that same host:

```sh
python manage.py check_agent_runtime --role processor --engine diann --write-test
```

For acquisition-agent hosts:

```sh
python manage.py check_agent_runtime --role acquisition_agent --write-test
```

The preflight checks DNS, TCP connectivity, web liveness, bearer-token role, API ping, and storage permissions. A running agent also writes a heartbeat marker under `MSCONNECT_AGENT_HEALTH_DIR`; supervisors can call:

```sh
python manage.py agent_healthcheck --role processor
```

## Runner Images

- `processor`: default DIA-NN 2.7.0 + Nextflow 26.10.6 worker, pinned by `docker/processor/diann-nextflow.Dockerfile` and `nextflow/diann/versions.json`. See [DIA-NN node operations](diann-node-operations.md) for server and WSL2 setup.
- `processor-fragpipe`: FragPipe worker. Build one private-registry image per site-approved FragPipe version, with `FRAGPIPE_URL` pointing at the approved FragPipe archive.
- `processor-pwiz`: ProteoWizard conversion worker. This image derives from the ProteoWizard/Skyline vendor-license-acceptance container and exposes `msconvert`.
- `SkylineCmd`: can run as a Windows processor or a site-approved Wine/container runner. Build or point to a site-approved image and use the `skyline` adapter.
- Enterprise tools such as Proteome Discoverer and Spectronaut should run as external licensed Windows workers. Configure their pipelines with `adapter` set to `proteome-discoverer`, `spectronaut`, or `enterprise-handoff` plus a site-specific `command` array.

MSConnect does not redistribute vendor binaries or licenses. The recommended operating model is:

1. Obtain and approve vendor installers or archives according to site policy.
2. Build engine worker images locally or in CI.
3. Push approved images to a private registry with immutable version tags and, where possible, deploy by digest.
4. Register each engine profile in `PROCESSOR_SHARED_STORAGE_ROOT/config/processor-registry.json`.
5. Create pipelines that target a specific engine profile/version.

For the default DIA-NN image, build the `processor` service with Compose. A site
that needs a different approved DIA-NN release should create and validate a
separate immutable image tag rather than changing a live node in place:

```sh
docker compose build processor
docker compose run --rm --entrypoint diann processor --version
```

The public DIA-NN release assets are academic-use binaries under the DIA-NN license. In regulated or multi-user environments, mirror the approved ZIP into internal artifact storage and replace `DIANN_LINUX_URL` with that internal URL before building.

Example FragPipe image profile:

```sh
python manage.py processor_registry add-engine \
  --engine fragpipe \
  --version 23.0 \
  --install-type image \
  --image registry.example.org/msconnect/processor-fragpipe:23.0 \
  --executable fragpipe
```

Example Skyline 26.1 image build and lane registration:

```sh
docker build \
  -f docker/processor/skyline.Dockerfile \
  --build-arg SKYLINE_BASE_IMAGE=proteowizard/pwiz-skyline-i-agree-to-the-vendor-licenses:skyline_26.1.0.057-c07debd \
  -t registry.example.org/msconnect/processor-skyline:26.1 .

docker run --rm registry.example.org/msconnect/processor-skyline:26.1 SkylineCmd --help

docker push registry.example.org/msconnect/processor-skyline:26.1

python manage.py processor_registry add-engine \
  --engine skyline \
  --version 26.1.0 \
  --install-type image \
  --image registry.example.org/msconnect/processor-skyline:26.1 \
  --executable SkylineCmd \
  --version-command-json '["SkylineCmd", "--version"]' \
  --license-note "Site-approved ProteoWizard/Skyline vendor-license container"

python manage.py processor_registry add-reference \
  --kind skyline_document \
  --key prtc-15 \
  --path /data/shared/skyline/prtc-15.sky
```

Use `Skyline Targeted` as the scaffolded general Skyline lane and `Skyline PRTC` as the production QC lane. Start from the appropriate template:

```sh
python manage.py processor_registry add-settings \
  --engine skyline \
  --key targeted-assay \
  --json-file /data/shared/settings/skyline/targeted-assay.json

python manage.py processor_registry create-pipeline \
  --engine skyline \
  --version "Skyline Targeted 26.1" \
  --engine-version 26.1.0 \
  --settings-key targeted-assay \
  --name "Skyline Targeted"
```

`docs/skyline-targeted-settings.example.json` provides a starter template for the scaffolded lane. The PRTC lane keeps the lab-approved 15-peptide standard set and the dedicated postprocess block:

```json
{
  "document_ref": "prtc-15",
  "report_name": "PRTC Results",
  "report": "skyline-prtc-report.csv",
  "report_format": "csv",
  "report_invariant": true,
  "report_conflict_resolution": "overwrite",
  "postprocess": "skyline_prtc",
  "result_files": {
    "peptide_table": "skyline-prtc-peptides.csv",
    "stats_json": "skyline-prtc-stats.json"
  },
  "expected_peptides": [
    {"sequence": "PRTC01", "charge": 2},
    {"sequence": "PRTC02", "charge": 2}
  ]
}
```

Then create the PRTC pipeline and configure upload-time routing. Prefer the deployment-settings UI/API for the active PRTC lane; `MSCONNECT_PRTC_SKYLINE_PIPELINE_ID` remains a fallback for older deployments:

```sh
python manage.py processor_registry add-settings \
  --engine skyline \
  --key prtc-15 \
  --json-file /data/shared/settings/skyline/prtc-15.json

python manage.py processor_registry create-pipeline \
  --engine skyline \
  --version "Skyline PRTC 26.1" \
  --engine-version 26.1.0 \
  --settings-key prtc-15 \
  --name "Skyline PRTC"

MSCONNECT_PRTC_SKYLINE_PIPELINE_ID=<created pipeline id>
```

Example external enterprise profiles:

```sh
python manage.py processor_registry add-engine \
  --engine proteome-discoverer \
  --version 3.1 \
  --install-type external \
  --executable "C:\\Program Files\\Thermo\\Proteome Discoverer 3.1\\ProteomeDiscoverer.exe"

python manage.py processor_registry add-engine \
  --engine spectronaut \
  --version site-current \
  --install-type external \
  --executable "C:\\Program Files\\Biognosys\\Spectronaut\\Spectronaut.exe"
```

Register shared settings and create a version-pinned pipeline:

```sh
python manage.py processor_registry add-settings \
  --engine diann \
  --key plasma-standard \
  --json-file /data/shared/settings/diann/plasma-standard.json

python manage.py processor_registry create-pipeline \
  --engine diann \
  --version "DIA-NN plasma 2.7.0" \
  --engine-version 2.7.0 \
  --settings-key plasma-standard
```

Start workers with matching engine profile metadata:

```sh
MSCONNECT_PROCESSOR_ENGINE=diann \
MSCONNECT_PROCESSOR_ENGINE_VERSION=2.7.0 \
MSCONNECT_PROCESSOR_ENGINE_PROFILE=diann:2.7.0 \
MSCONNECT_IMAGE=registry.example.org/msconnect/processor-diann:2.7.0-nextflow \
python manage.py run_processor_agent --engine diann
```

For Compose deployments, use `compose.engines.example.yml` as a template for one service per engine version of interest.

On Windows machines, run the same Django management command from a Python environment that can reach the MSConnect API and shared storage:

```powershell
$env:MSCONNECT_API_BASE_URL = "https://msconnect.example.org/api"
$env:MSCONNECT_AGENT_TOKEN = "<processor token>"
$env:MSCONNECT_AGENT_NAME = "win-pd-01"
$env:RAW_FILE_STORAGE_ROOT = "Z:\msconnect\raw"
$env:RESULTS_ROOT = "Z:\msconnect\results"
$env:PROCESSOR_SHARED_STORAGE_ROOT = "Z:\msconnect\shared"
python manage.py run_processor_agent
```

Example builds:

```sh
docker compose build processor
docker compose --profile engines build processor-fragpipe
docker compose --profile engines build processor-skyline
docker compose --profile conversion build processor-pwiz
```

The default `processor` build is pinned to DIA-NN 2.7.0 and Nextflow 26.10.6.
Use these values when pinning a worker image in a private registry:

```sh
MSCONNECT_DIANN_IMAGE=registry.example.org/msconnect/processor-diann:2.7.0-nextflow
MSCONNECT_PROCESSOR_ENGINE_VERSION=2.7.0
MSCONNECT_PROCESSOR_ENGINE_PROFILE=diann:2.7.0
```

For a local Skyline 26.1 Compose build, set:

```sh
SKYLINE_BASE_IMAGE=proteowizard/pwiz-skyline-i-agree-to-the-vendor-licenses:skyline_26.1.0.057-c07debd
MSCONNECT_SKYLINE_IMAGE=msconnect-processor-skyline:26.1
SKYLINE_ENGINE_VERSION=26.1.0
SKYLINE_ENGINE_PROFILE=skyline:26.1.0
MSCONNECT_PRTC_SKYLINE_PIPELINE_ID=<created pipeline id>
```

Example runtime:

```sh
docker compose --profile engines --profile conversion up -d web acquisition-agent processor processor-skyline processor-fragpipe processor-pwiz nginx
```

## Pipeline Adapter Parameters

Legacy pipelines can continue using `parameters.command`. New pipelines should prefer `parameters.adapter`.

```json
{
  "adapter": "msconvert",
  "executable": "msconvert",
  "output_format": "mzML",
  "filters": ["peakPicking true 1-"]
}
```

```json
{
  "adapter": "fragpipe",
  "workflow": "/data/reference/workflows/fragpipe.workflow",
  "threads": 8,
  "ram_gb": 32,
  "data_type": "DDA"
}
```

```json
{
  "adapter": "diann",
  "executable": "diann",
  "software_version": "DIA-NN 1.9.2",
  "required_engine_version": "1.9",
  "library": "/data/reference/project.speclib",
  "fasta": "/data/reference/project.fasta",
  "tags": {
    "performance": {
      "temp": "/scratch/diann"
    },
    "experimental": {
      "q_value": 0.01,
      "matrices": true
    }
  }
}
```

For DIA-NN lanes, keep `tags.performance.temp` site-managed and use the processor node's `diann_threads` setting for local thread allocation. The node setting replaces any legacy thread value in a saved preset. Reserve `tags.experimental` for researcher-selected analysis options. Pin `required_engine_version` to the site-approved worker version so job claiming stays aligned with the container image. The admin dashboard can store the site temporary path in `deployment_settings.metadata.diann.performance_tags`.

```json
{
  "adapter": "skyline",
  "executable": "SkylineCmd",
  "software_version": "Skyline 24.1",
  "document": "Z:\\msconnect\\shared\\skyline\\project.sky",
  "report": "skyline-report.csv",
  "report_name": "Transition Results",
  "options": ["--save"]
}
```

```json
{
  "adapter": "spectronaut",
  "executable": "Spectronaut.exe",
  "software_version": "Spectronaut site-pinned version",
  "version_command": ["Spectronaut.exe", "--version"],
  "command": [
    "Spectronaut.exe",
    "-i",
    "{raw_file_path}",
    "-o",
    "{results_dir}"
  ],
  "handoff_manifest": "spectronaut-handoff.json",
  "artifact_files": [
    {
      "artifact_type": "enterprise_export",
      "path": "{results_dir}/spectronaut-output.tsv",
      "format": "tsv"
    }
  ]
}
```

```json
{
  "adapter": "proteome-discoverer",
  "executable": "ProteomeDiscoverer.exe",
  "software_version": "Proteome Discoverer site-pinned version",
  "command": [
    "ProteomeDiscoverer.exe",
    "/RunWorkflow",
    "Z:\\msconnect\\shared\\pd\\workflow.pdProcessingWF",
    "/Input",
    "{raw_file_path}",
    "/Output",
    "{results_dir}"
  ],
  "handoff_manifest": "proteome-discoverer-handoff.json"
}
```

Enterprise adapters deliberately require site-specific command arrays because vendor CLIs and license setups vary between versions and installations. The generated handoff manifest records the exact command and paths that were presented to the licensed tool.

## Local Smoke Test

Use the smoke command to verify the MSConnect adapter layer, logging, declared artifacts, runtime manifests, and input fingerprinting without requiring licensed vendor binaries:

```sh
python manage.py smoke_test_processors \
  --raw-file incoming/public-ms/1min.mzML \
  --results-root results/processor-smoke
```

This runs mock DIA-NN build and reuse cases, plus FragPipe, Skyline, Spectronaut, and Proteome Discoverer commands against one file. It is not a scientific validation of the vendor engines; it validates the processor wrapper contract. On machines with real engine binaries, create real queued jobs with site-pinned pipeline definitions and confirm each `runtime-manifest.json` captures the vendor version output, shared storage paths, and the resolved report or speclib outputs.

## Spectra Viewing

The web viewer reads spectrum index derivatives, not vendor RAW files directly. A conversion worker should create an mzML or mzMLb derivative and an index JSON derivative for the raw file.

Index JSON shape:

```json
{
  "spectra": [
    {
      "id": "scan=1",
      "index": 0,
      "scan_number": 1,
      "ms_level": 2,
      "retention_time_seconds": 42.5,
      "precursor_mz": 678.9,
      "base_peak_mz": 445.2,
      "base_peak_intensity": 12000,
      "tic": 45000,
      "peaks": [[445.2, 12000], [500.1, 3000]]
    }
  ],
  "chromatograms": {
    "tic": [[42.5, 45000]],
    "bpc": [[42.5, 12000]]
  }
}
```

Set `MSCONNECT_AUTO_QUEUE_SPECTRA_CONVERSION=1` only after a working conversion runner is available.
