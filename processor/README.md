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
2. Install WSL2, Python, Java, Nextflow, and the MSConnect Python requirements.
   Mount the server raw, results, and shared-reference shares at stable WSL
   paths. Keep SMB credentials in a protected WSL credentials file, not in the
   processor env file.
3. The generated Admin setup clones the repository to `C:\MSConnect2` and
   writes a private WSL env file under `~/.config/msconnect/`. It sets the API
   URL, per-node token/name, Python path, local workflow path, shared catalog,
   and actual mount paths. Keep the SMB password in the root-only CIFS
   credentials file, not the processor env file.
4. Add approved Windows executable entries to the shared `versions.json`. Use
   the WSL path to each executable and set `conda_env` to `null`. Configure a
   DIA-NN Nextflow pipeline with that catalog, the `local` profile, and the
   selected version. The catalog remains the execution allowlist.
5. Check then start the node from PowerShell:

   ```powershell
   .\processor\run.ps1 -ProjectDir C:\MSConnect -EnvFile C:\MSConnect\.env -WslProjectDir /mnt/c/MSConnect -Distro Ubuntu -Action check
   .\processor\run.ps1 -ProjectDir C:\MSConnect -EnvFile C:\MSConnect\.env -WslProjectDir /mnt/c/MSConnect -Distro Ubuntu -Action run
   ```

   Force an inventory refresh and report it to the server at any time with:

   ```powershell
   .\processor\run.ps1 -ProjectDir C:\MSConnect -EnvFile C:\MSConnect\.env -WslProjectDir /mnt/c/MSConnect -Distro Ubuntu -Action discover
   ```

   Register it to start at Windows logon with:

   ```powershell
   .\processor\install.ps1 -ProjectDir C:\MSConnect -EnvFile C:\MSConnect\.env -WslProjectDir /mnt/c/MSConnect -Distro Ubuntu
   ```

Check **Nodes & compute** for `diann_available_versions` and the per-version
installation paths. The processor also refreshes that inventory on its normal
heartbeat poll. To route jobs to this node, use the matching engine
version and `execution_backend: "local"`. Output paths must remain visible to
the server on the shared results mount; the agent does not stream large raw or
result files through the API.
