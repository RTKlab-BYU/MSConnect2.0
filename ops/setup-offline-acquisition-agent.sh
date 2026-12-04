#!/usr/bin/env bash
# Copy an MSConnect checkout from removable storage and configure one Windows
# Acquisition agent. Run from WSL2 Bash or Git Bash; this script never uses Git or Winget.
set -Eeuo pipefail

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
prompt_value() {
  local label="$1" default_value="${2-}" answer
  if [[ -n "$default_value" ]]; then
    read -r -p "$label [$default_value]: " answer
    printf '%s' "${answer:-$default_value}"
  else
    read -r -p "$label: " answer
    printf '%s' "$answer"
  fi
}

to_shell_path() {
  local value="$1"
  if [[ "$value" == /* ]]; then
    printf '%s' "$value"
  elif command -v wslpath >/dev/null 2>&1; then
    wslpath -u "$value"
  elif command -v cygpath >/dev/null 2>&1; then
    cygpath -u "$value"
  else
    die "Run this from WSL2 Bash or Git Bash so Windows paths can be mapped."
  fi
}

to_windows_path() {
  local value="$1"
  if command -v wslpath >/dev/null 2>&1; then
    wslpath -w "$value"
  elif command -v cygpath >/dev/null 2>&1; then
    cygpath -w "$value"
  else
    die "Run this from WSL2 Bash or Git Bash so Windows paths can be mapped."
  fi
}

discover_python_312() {
  local candidate python_win local_app_data
  for candidate in py.exe py; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -3.12 -c 'import sys; raise SystemExit(0 if sys.platform == "win32" and sys.version_info[:2] == (3, 12) else 1)' >/dev/null 2>&1; then
      "$candidate" -3.12 -c 'import sys; print(sys.executable)' | tr -d '\r'
      return 0
    fi
  done
  for candidate in python.exe python; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; raise SystemExit(0 if sys.platform == "win32" and sys.version_info[:2] == (3, 12) else 1)' >/dev/null 2>&1; then
      "$candidate" -c 'import sys; print(sys.executable)' | tr -d '\r'
      return 0
    fi
  done
  local_app_data="$(powershell.exe -NoProfile -Command '[Environment]::GetFolderPath("LocalApplicationData")' | tr -d '\r')"
  if [[ -n "$local_app_data" ]]; then
    python_win="${local_app_data}\\Programs\\Python\\Python312\\python.exe"
    local candidate_shell
    candidate_shell="$(to_shell_path "$python_win")"
    if [[ -f "$candidate_shell" ]] && "$candidate_shell" -c 'import sys; raise SystemExit(0 if sys.platform == "win32" and sys.version_info[:2] == (3, 12) else 1)' >/dev/null 2>&1; then
      printf '%s' "$python_win"
      return 0
    fi
  fi
  return 1
}

ensure_python_312() {
  local python_win installer_url installer_path installer_win
  if python_win="$(discover_python_312)"; then
    printf 'Using Windows Python: %s\n' "$python_win" >&2
    printf '%s' "$(to_shell_path "$python_win")"
    return
  fi

  printf 'Windows Python 3.12 was not found. MSConnect CI currently targets Python 3.12.\n' >&2
  read -r -p 'Download the official Python 3.12.10 64-bit installer from python.org and open its interactive installer? [y/N] ' download_python
  case "$download_python" in
    y|Y|yes|YES) ;;
    *) die "Install Python 3.12 through your approved software process, then rerun this script." ;;
  esac

  installer_url='https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe'
  installer_path="$target_dir/python-3.12.10-amd64.exe"
  installer_win="$(to_windows_path "$installer_path")"
  command -v curl >/dev/null 2>&1 || die "curl is required to download Python from python.org. You can also download the installer through your approved browser and rerun after installing it."
  printf 'Downloading the signed Python 3.12.10 installer from python.org...\n' >&2
  curl --fail --location --proto '=https' --tlsv1.2 --output "$installer_path" "$installer_url"

  printf 'Checking the Windows Authenticode signature before opening the installer...\n' >&2
  powershell.exe -NoProfile -Command '$signature = Get-AuthenticodeSignature -LiteralPath $args[0]; if ($signature.Status -ne "Valid" -or $signature.SignerCertificate.Subject -notmatch "Python Software Foundation") { throw "Python installer signature is not valid or is not from the Python Software Foundation." }; Start-Process -FilePath $args[0] -Wait' "$installer_win"
  rm -f "$installer_path"

  if python_win="$(discover_python_312)"; then
    printf 'Python 3.12 is ready: %s\n' "$python_win" >&2
    printf '%s' "$(to_shell_path "$python_win")"
    return
  fi
  die "Python was not detected after the installer closed. Finish the interactive installation (use its default per-user location), then rerun this script. No policy bypass was attempted."
}

command -v tar >/dev/null 2>&1 || die "tar is required in the Bash environment."
command -v powershell.exe >/dev/null 2>&1 || die "powershell.exe was not found; use WSL2 Bash or Git Bash on the Windows computer."

default_source="E:\\MSConnect2"
source_input="$(prompt_value 'Path to MSConnect2 on the SSD' "$default_source")"
source_dir="$(to_shell_path "$source_input")"
[[ -d "$source_dir" ]] || die "Source folder does not exist: $source_input"
[[ -f "$source_dir/manage.py" && -f "$source_dir/requirements.txt" ]] || die "Select the MSConnect2 repository folder containing manage.py and requirements.txt."
source_dir="$(cd "$source_dir" && pwd -P)"

target_input="$(prompt_value 'Destination folder on this computer' 'C:\\MSConnect2')"
target_dir="$(to_shell_path "$target_input")"
mkdir -p "$target_dir"
target_dir="$(cd "$target_dir" && pwd -P)"
[[ "$source_dir" != "$target_dir" ]] || die "The destination must be different from the SSD source folder."
target_win="$(to_windows_path "$target_dir")"
python_exe="$(ensure_python_312)"

node_name="$(prompt_value 'Acquisition agent name (must exactly match Admin → Nodes & compute)')"
[[ "$node_name" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$ ]] || die "Use the provisioned name with letters, numbers, dots, underscores, or hyphens."

api_url="$(prompt_value 'MSConnect API URL, including /api')"
[[ "$api_url" =~ ^https?://[^[:space:]]+/api/?$ ]] || die "Enter the reachable server URL ending in /api, for example https://server.example.org/api."

read -r -s -p 'This acquisition agent one-time key: ' agent_token
printf '\n'
[[ -n "$agent_token" && "$agent_token" != *$'\n'* && "$agent_token" != *$'\r'* ]] || die "A non-empty one-line acquisition agent key is required."
[[ "$agent_token" =~ ^[A-Za-z0-9_-]+$ ]] || die "The acquisition agent key must use the URL-safe format generated by MSConnect Admin."

data_default="C:\\ProgramData\\MSConnect\\acquisition-agents\\${node_name}"
data_input="$(prompt_value 'Private local data folder (must be writable by the account running the acquisition agent)' "$data_default")"
data_dir="$(to_shell_path "$data_input")"
data_win="$(to_windows_path "$data_dir")"
spool_dir="$data_dir/spool"
state_dir="$data_dir/state"
health_dir="$data_dir/health"
log_dir="$data_dir/logs"
mkdir -p "$spool_dir" "$state_dir" "$health_dir" "$log_dir"

printf '\nCopying code from %s to %s (local secrets, Git metadata, virtualenvs, and runtime data are excluded)...\n' "$source_input" "$target_input"
tar \
  --exclude='./.git' --exclude='./.venv' --exclude='./node_modules' \
  --exclude='./.env' --exclude='./db.sqlite3' --exclude='./data' \
  --exclude='./media' --exclude='./raw-storage' --exclude='./results' \
  --exclude='./archives' --exclude='./backups' --exclude='./staticfiles' \
  -C "$source_dir" -cf - . | tar -C "$target_dir" -xf -

printf 'Creating a fresh Windows virtual environment...\n'
"$python_exe" -m venv "${target_win}\\.venv"
venv_python="$target_dir/.venv/Scripts/python.exe"
[[ -f "$venv_python" ]] || die "Virtual environment Python was not created at $venv_python"

requirements_win="$(to_windows_path "$target_dir/requirements.txt")"
wheelhouse_dir="$target_dir/wheelhouse"
if [[ -d "$wheelhouse_dir" ]]; then
  wheelhouse_win="$(to_windows_path "$wheelhouse_dir")"
  printf 'Installing dependencies from the SSD wheelhouse (offline)...\n'
  "$venv_python" -m pip install --no-index --find-links "$wheelhouse_win" -r "$requirements_win"
else
  read -r -p 'No wheelhouse was copied. May pip use the configured package index? [y/N] ' allow_pip
  case "$allow_pip" in
    y|Y|yes|YES)
      "$venv_python" -m pip install -r "$requirements_win"
      ;;
    *)
      die "No dependencies were installed. Prepare a Windows/Python 3.12 wheelhouse on an approved connected computer, copy it under MSConnect2/wheelhouse, then rerun."
      ;;
  esac
fi

secret_key="$("$venv_python" -c 'import secrets; print(secrets.token_urlsafe(48))')"
env_file="$target_dir/.env"
env_win="${target_win}\\.env"
state_db_win="${data_win}\\state\\upload-state.sqlite3"
spool_win="${data_win}\\spool"
health_win="${data_win}\\health"

if [[ -e "$env_file" ]]; then
  read -r -p 'A .env already exists at the destination. Replace its acquisition agent key and settings? [y/N] ' replace_env
  case "$replace_env" in
    y|Y|yes|YES) ;;
    *) die "Existing .env was left unchanged. Choose a different destination or rerun and confirm replacement." ;;
  esac
fi

cat > "$env_file" <<EOF
DJANGO_SECRET_KEY="$secret_key"
DJANGO_DEBUG=0
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
MSCONNECT_API_BASE_URL="$api_url"
MSCONNECT_AGENT_NAME="$node_name"
MSCONNECT_AGENT_TOKEN="$agent_token"
MSCONNECT_AGENT_STATE_DB="$state_db_win"
MSCONNECT_SPOOL_ROOT="$spool_win"
MSCONNECT_AGENT_HEALTH_DIR="$health_win"
ACQUISITION_AGENT_INTERVAL_SECONDS=60
MSCONNECT_UPLOAD_CHUNK_SIZE_BYTES=8388608
MSCONNECT_DELETE_SPOOL_AFTER_UPLOAD=true
EOF
unset agent_token secret_key

if ! command -v icacls.exe >/dev/null 2>&1; then
  die "icacls.exe is unavailable; the .env was written but its Windows ACL was not hardened. Ask IT to restrict access before running the acquisition agent."
fi
windows_user="$(powershell.exe -NoProfile -Command '[System.Security.Principal.WindowsIdentity]::GetCurrent().Name' | tr -d '\r')"
[[ -n "$windows_user" ]] || die "Could not identify the current Windows account to secure the local files."
icacls.exe "$env_win" /inheritance:r /grant:r "${windows_user}:(R)" '*S-1-5-18:(R)' '*S-1-5-32-544:(F)' >/dev/null
icacls.exe "$data_win" /inheritance:r /T /C /grant:r "${windows_user}:(OI)(CI)(M)" '*S-1-5-18:(OI)(CI)(M)' '*S-1-5-32-544:(OI)(CI)(F)' >/dev/null

printf '\nSetup complete for %s.\n' "$node_name"
printf 'Code:       %s\n' "$target_win"
printf 'Env file:   %s\n' "$env_win"
printf 'Local data: %s\n' "$data_win"
printf 'Mode:       staged worklist uploader (source folders are supplied by the server).\n'
printf 'The .env is restricted to this account, SYSTEM, and Administrators. The key was not printed.\n'

read -r -p 'Start the acquisition agent now? It will heartbeat and upload while this terminal stays open. [y/N] ' start_now
case "$start_now" in
  y|Y|yes|YES)
    printf 'Starting in the foreground. Keep this terminal open for continuous heartbeat and uploads; Ctrl+C stops the acquisition agent.\n'
    powershell.exe -NoProfile -File "${target_win}\\ops\\run-msconnect-acquisition-agent.ps1" \
      -ProjectDir "$target_win" \
      -EnvFile "$env_win" \
      -PythonExe "${target_win}\\.venv\\Scripts\\python.exe" \
      -LogDir "${data_win}\\logs" \
      -Mode staged-direct-upload
    ;;
  *)
    printf 'Not started. Run the approved acquisition agent launcher or have IT register the scheduled task using your site policy.\n'
    ;;
esac
