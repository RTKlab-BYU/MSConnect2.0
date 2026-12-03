# Native WSL2 processor setup notes

This runbook captures the setup issues encountered while bringing the
`maxquant` Windows computer online as a native WSL2 DIA-NN processor. The
processor uses Windows DIA-NN executables from WSL, while Python, Java, and
Nextflow run in Ubuntu.

## Network and Samba

- Use the server's Ethernet address `10.55.69.67`; the previous Tailscale
  address is not reachable on this network. The processor's Windows Ethernet
  address was `10.55.69.83` during setup. If DHCP changes either address,
  update the Samba `hosts allow` entries, UFW rules, and processor API URL.
- The API health check uses TCP `8083`. Samba uses TCP `445`. Port `8081` is
  unrelated to this processor setup. A successful ping does not prove that
  TCP 445 is open.
- Samba share names are hyphenated: `msconnect-raw`, `msconnect-results`,
  and `msconnect-shared`. Underscore names fail to mount.
- On the Samba server, allow TCP 445 from the processor's Ethernet IP in both
  the share `hosts allow` entries and UFW. Remove obsolete Tailscale-only
  rules after confirming the Ethernet rule works. Reload `smbd` after editing
  `smb.conf`.
- On Windows, test with PowerShell `Test-NetConnection 10.55.69.67 -Port 445`.
  Run Samba service, `ss`, and UFW checks on the Linux Samba server, not in
  PowerShell or WSL on the processor.
- WSL mount points can exist as empty directories while a stale CIFS mount
  still points at a former Tailscale IP. Check `findmnt -t cifs` and verify
  each `SOURCE`. Unmount stale mounts, correct `/etc/fstab`, then run
  `sudo mount -a`. Verify raw/shared are readable and results is writable by
  creating and removing a temporary file.
- Keep SMB credentials in `/etc/samba/msconnect-credentials` as `root:root`
  mode `0600`; do not put the SMB password in the processor env file.

## WSL runtime and setup script

- Run the generated setup block inside Ubuntu/WSL, not Windows PowerShell.
  `mkdir: Already exists` can be harmless for an existing directory, but the
  mount still needs to be verified with `findmnt`.
- WSL Python, Windows Python, and DIA-NN are separate runtimes. The processor
  uses its explicit WSL virtualenv Python (`~/.venvs/msconnect/bin/python`),
  not whichever `python` happens to be on Windows PATH. Python 3.14 worked
  for installing the current requirements in this setup, but the complete
  processor workflow still needs end-to-end validation on that runtime.
- Nextflow must be invoked as an installer (`bash install-nextflow`), not as
  `nextflow` with no command. Reuse the already installed pinned release when
  possible. The site-tested version is `26.10.6`.
- Inline Python imports from the repo require `cd /mnt/c/MSConnect2` first;
  otherwise `from core...` fails with `ModuleNotFoundError: core`.
- Quote the WSL env-file path correctly when passing it from PowerShell. Use
  the actual `\\wsl.localhost\Ubuntu\home\rtklab\.config\msconnect\diann-worker.env`
  path, not a placeholder such as `<Env file path>`.
- If inventory is empty, inspect discovery roots before installing DIA-NN.
  Installed versions were found under `C:\DIA-NN`; set
  `MSCONNECT_DIANN_SEARCH_ROOTS=C:\DIA-NN` and refresh inventory. Check for
  version `2.7.0` specifically; discovering older versions does not mean the
  requested version is available.
- If Windows cancels the DIA-NN MSI elevation prompt, do not treat that as a
  successful install. Since DIA-NN 2.7.0 Academia was already installed,
  adding its directory to discovery roots and rerunning `discover` was the
  correct fix.
- The shared `versions.json` is an execution allowlist. DIA-NN 2.7.0 must
  have an entry with the WSL-visible executable path
  `/mnt/c/DIA-NN/2.7.0/diann.exe`; Windows inventory alone does not add it.
  Keep `tested: false` until a real 2.7.0 run completes and the output is
  checked.
- Never paste a processor key into chat or a shell command that will be
  stored in history. Enter it only at the hidden prompt and keep the env file
  mode `0600`. If the key was exposed, revoke it and provision a new one.
- PowerShell execution policy can block `.ps1` files. Run the approved
  per-process bypass command shown by setup rather than changing the machine
  policy globally.
- The scheduled task registration initially failed because it requested an
  elevated principal from a standard account. The installer now uses the
  interactive user's limited principal and treats task registration/start
  errors as fatal. Confirm the task exists before relying on background
  operation. Foreground `processor/run.ps1 -Action run` is useful for the
  first supervised job.

## Validate in two stages

1. **Local engine check on maxquant.** Choose one representative raw file that
   is present on maxquant's local disk, plus a compatible local FASTA or
   spectral library. Run DIA-NN 2.7.0 directly with six threads and write the
   report/log to a temporary local directory. Confirm DIA-NN exits normally
   and creates its report. This separates Windows DIA-NN/input compatibility
   from MSConnect networking. Record the exact input and reference paths; do
   not use a path that only exists on another computer.
2. **MSConnect end-to-end job.** Confirm TCP 445 and API 8083 from maxquant,
   verify the three WSL mounts and permissions, run `discover` and `check`,
   then queue exactly one job requiring DIA-NN `2.7.0`. Confirm the job uses
   six threads, the worker claims it, the report/log/manifest appear under the
   shared results mount, and the server imports the expected outputs. Keep
   other queued 2.7.0 jobs in mind because a running worker claims eligible
   jobs automatically.

The site-controlled **Admin → Global settings → DIA-NN threads** value is
global to the MSConnect instance, not scoped to one job. Set it to `6` only
with that scope understood. A pipeline/job snapshot created before the change
may retain its earlier thread count; inspect the resolved preflight or job
parameters before running. Restore the previous site default after a
one-job trial if six threads should not become the new global default.

## Current maxquant checkpoint

At the last verified checkpoint, maxquant's node inventory had been reported
to `http://10.55.69.67:8083/api`, DIA-NN 2.7.0 was discoverable, the shared
catalog contained its allowlist entry, and the processor preflight passed.
The Windows scheduled-task attempt had failed before the installer was
corrected; deploy the corrected installer before relying on task startup.
These checks do not yet prove a real DIA-NN job or result import succeeded.
