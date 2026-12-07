# Windows DIA-NN processor

This package starts a native processor agent in WSL2 without Docker. The agent
polls MSConnect for jobs, launches the configured Nextflow workflow, writes
workflow artifacts under the shared results mount, and reports completion to
the server. The API imports the declared DIA-NN report and retains the report,
log, and workflow manifest as job artifacts.

## Runtime layout

- Windows hosts WSL2 and the installed DiaNN executables.
- WSL2 runs Python, the MSConnect agent, Java/Nextflow, and the workflow helper
  from the local `C:\MSConnect2` checkout (`/mnt/c/MSConnect2` in WSL).
- The raw, results, and shared-reference mounts must use the same paths the
  server uses. Inputs and references are read from those shared mounts; results
  are written beneath `RESULTS_ROOT/jobs/<job-id>` so the server can import
  them.
- Set `MSCONNECT_DIANN_RUNTIME=host`. Each heartbeat reports all detected
  Windows DiaNN versions and executable paths. Server job assignment accepts a
  requested version when the processor reports that version.
- Native DIA-NN jobs use the workflow and `diann_search.py` helper from that
  local checkout, even when the server pipeline contains Docker paths such as
  `/opt/msconnect/...`. The approved version catalog and raw, reference, and
  results files remain on the shared mounts.
- Keep `NXF_WORK_DIR` on the worker's local Windows drive, for example
  `/mnt/c/MSConnect2/.nextflow-work`. `stageInMode 'copy'` stages each RAW file
  there so Windows DIA-NN can read it and write its sidecar files. A task copy
  under the WSL Linux home can trigger a `ThermoRaw` metadata exception.
- Inventory scanning reads executable metadata; it does not launch additional
  DiaNN GUI processes. The scheduled processor task starts PowerShell hidden,
  so it does not leave a terminal window over the operator's desktop.
- The search includes uninstall registry entries, PATH, Program Files, and
  the current user's Programs folder. Add other install folders to
  `MSCONNECT_DIANN_SEARCH_ROOTS` as a semicolon-separated list of Windows paths.
- If no DiaNN command-line executable is found, the bootstrap downloads the
  official 2.7.0 Academia MSI, checks its pinned SHA-256, and installs it with
  Windows Installer. Windows may show a UAC approval prompt. The installer is
  silent after approval and does not launch the GUI.

## Setup

1. Provision a DIA-NN processor and per-node token in **Admin → Agent setup**.
2. Run the generated setup block from **Ubuntu/WSL**. It checks API and SMB
   reachability, mounts the shares, prepares the pinned Nextflow/Python
   runtime, clones or updates `C:\MSConnect2`, and creates the private WSL env
   file at `~/.config/msconnect/diann-worker.env`. The Samba shares use the
   hyphenated names `msconnect-raw`, `msconnect-results`, and `msconnect-shared`.
   Keep SMB credentials in `/etc/samba/msconnect-credentials` as a root-owned
   mode `0600` file; they do not belong in the worker env file.
3. The generated env file sets the API URL, per-node token/name, WSL Python,
   workflow path, shared catalog, and mount paths. Set
   `MSCONNECT_DIANN_SEARCH_ROOTS=C:\DIA-NN` if DIA-NN is installed under that
   directory, then run `discover` and `check` from the repo root.
   Confirm the Windows host has .NET SDK 8.0.407 or later with
   `powershell.exe -NoProfile -Command "dotnet --list-sdks"`; DIA-NN uses this
   SDK for Thermo RAW reading.
4. Add approved Windows executable entries to the shared
   `/mnt/msconnect/shared/nextflow/diann/versions.json`. Use the WSL path to
   each executable and set `conda_env` to `null`. The catalog remains the
   execution allowlist. Verify the selected version is listed in the node
   inventory and catalog before queuing a job.
5. Test in two stages: first run DIA-NN locally on maxquant with one known raw
   file and compatible local reference, then submit one MSConnect job to
   validate API, Samba input/output, and result import. See
   [native WSL2 setup lessons](../docs/native-wsl2-processor-setup-lessons.md).
6. Check then start the node from Windows PowerShell, using your real WSL
   env-file path:

   ```powershell
   .\processor\run.ps1 -ProjectDir C:\MSConnect2 -EnvFile '\\wsl.localhost\Ubuntu\home\rtklab\.config\msconnect\diann-worker.env' -WslProjectDir /mnt/c/MSConnect2 -Distro Ubuntu -Action check
   .\processor\run.ps1 -ProjectDir C:\MSConnect2 -EnvFile '\\wsl.localhost\Ubuntu\home\rtklab\.config\msconnect\diann-worker.env' -WslProjectDir /mnt/c/MSConnect2 -Distro Ubuntu -Action run
   ```

   Force an inventory refresh and report it to the server at any time with:

   ```powershell
   .\processor\run.ps1 -ProjectDir C:\MSConnect2 -EnvFile '\\wsl.localhost\Ubuntu\home\rtklab\.config\msconnect\diann-worker.env' -WslProjectDir /mnt/c/MSConnect2 -Distro Ubuntu -Action discover
   ```

   Register it to start at Windows logon with:

   ```powershell
   .\processor\install.ps1 -ProjectDir C:\MSConnect2 -EnvFile '\\wsl.localhost\Ubuntu\home\rtklab\.config\msconnect\diann-worker.env' -WslProjectDir /mnt/c/MSConnect2 -Distro Ubuntu
   ```

Check **Nodes & compute** for `diann_available_versions` and the per-version
installation paths. The processor also refreshes that inventory on its normal
heartbeat poll. To route jobs to this node, use the matching engine
version and `execution_backend: "local"`. Output paths must remain visible to
the server on the shared results mount; the agent does not stream large raw or
result files through the API.
