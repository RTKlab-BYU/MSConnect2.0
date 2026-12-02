"""Discover DIA-NN installations on Windows processor hosts."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import time
from pathlib import Path

_CACHE_TTL_SECONDS = 900
_cached_at = 0.0
_cached_inventory: list[dict[str, str]] = []
_cache_path = Path.home() / ".cache" / "msconnect" / "diann-inventory.json"


def discover_windows_diann_installations(*, force: bool = False) -> list[dict[str, str]]:
    """Return installed Windows DIA-NN versions and paths, including from WSL."""
    global _cached_at, _cached_inventory
    now = time.monotonic()
    if not force and now - _cached_at < _CACHE_TTL_SECONDS:
        return list(_cached_inventory)

    if not force:
        try:
            cached = json.loads(_cache_path.read_text(encoding="utf-8"))
            if time.time() - float(cached.get("scanned_at", 0)) < _CACHE_TTL_SECONDS:
                rows = cached.get("installations")
                if isinstance(rows, list):
                    _cached_inventory = [row for row in rows if isinstance(row, dict)]
                    _cached_at = now
                    return list(_cached_inventory)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            pass

    system = platform.system().lower()
    is_wsl = system == "linux" and (
        bool(os.environ.get("WSL_DISTRO_NAME"))
        or "microsoft" in platform.release().lower()
    )
    if system != "windows" and not is_wsl:
        return []

    powershell = shutil.which("powershell.exe" if is_wsl else "powershell") or shutil.which(
        "pwsh.exe" if is_wsl else "pwsh"
    )
    script = Path(__file__).resolve().parents[2] / "ops" / "discover-windows-diann.ps1"
    if not powershell or not script.is_file():
        return []

    script_arg = str(script)
    if is_wsl:
        wslpath = shutil.which("wslpath")
        if not wslpath:
            return []
        try:
            converted = subprocess.run(
                [wslpath, "-w", script_arg], capture_output=True, text=True, timeout=5, check=True
            )
            script_arg = converted.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return []

    try:
        command = [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script_arg]
        search_roots = os.environ.get("MSCONNECT_DIANN_SEARCH_ROOTS", "").strip()
        if search_roots:
            command.extend(["-SearchRoots", search_roots])
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        payload = json.loads(completed.stdout.strip() or "null")
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        payload = None

    rows = payload if isinstance(payload, list) else ([payload] if isinstance(payload, dict) else [])
    installations = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        version = str(row.get("version") or "").strip()
        executable = str(row.get("executable") or "").strip()
        if not version or not executable:
            continue
        item = {"version": version, "windows_executable": executable}
        if is_wsl:
            wslpath = shutil.which("wslpath")
            if wslpath:
                try:
                    converted = subprocess.run(
                        [wslpath, "-u", executable], capture_output=True, text=True, timeout=5, check=True
                    )
                    item["wsl_executable"] = converted.stdout.strip()
                except (OSError, subprocess.SubprocessError):
                    pass
        installations.append(item)

    _cached_inventory = sorted(installations, key=lambda item: (item["version"], item["windows_executable"]))
    _cached_at = now
    try:
        _cache_path.parent.mkdir(parents=True, exist_ok=True)
        _cache_path.write_text(
            json.dumps({"scanned_at": time.time(), "installations": _cached_inventory}, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass
    return list(_cached_inventory)
