"""API-configured acquisition-PC uploader with a local, restart-safe spool."""

import hashlib
import json
import mimetypes
import shutil
import socket
import sqlite3
import time
import uuid
import zipfile
from pathlib import Path, PurePath

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.agents.client import AgentApiClient, AgentApiError
from core.agents.diagnostics import write_heartbeat_marker
from core.agents.discovery import resolve_api_base_url
from core.management.commands.run_acquisition_agent import _acquisition_fingerprint


class State:
    def __init__(self, filename):
        self.db = sqlite3.connect(str(filename))
        self.db.execute("CREATE TABLE IF NOT EXISTS uploads (route_id INTEGER, source_rel TEXT, fingerprint TEXT, status TEXT, staged_path TEXT, updated_at REAL, PRIMARY KEY(route_id, source_rel))")
        self.db.execute("CREATE TABLE IF NOT EXISTS observations (route_id INTEGER, source_rel TEXT, fingerprint TEXT, first_seen_at REAL, stable_count INTEGER, PRIMARY KEY(route_id, source_rel))")
        self.db.commit()

    def get(self, route_id, source_rel):
        return self.db.execute("SELECT fingerprint,status,staged_path FROM uploads WHERE route_id=? AND source_rel=?", (route_id, source_rel)).fetchone()

    def put(self, route_id, source_rel, fingerprint, status, staged_path):
        self.db.execute("INSERT OR REPLACE INTO uploads VALUES (?,?,?,?,?,?)", (route_id, source_rel, str(fingerprint), status, str(staged_path), time.time()))
        self.db.commit()

    def observe(self, route_id, source_rel, fingerprint):
        now = time.time()
        row = self.db.execute(
            "SELECT fingerprint, first_seen_at, stable_count FROM observations WHERE route_id=? AND source_rel=?",
            (route_id, source_rel),
        ).fetchone()
        if row and row[0] == str(fingerprint):
            first_seen_at, stable_count = row[1], row[2] + 1
        else:
            first_seen_at, stable_count = now, 1
        self.db.execute(
            "INSERT OR REPLACE INTO observations VALUES (?,?,?,?,?)",
            (route_id, source_rel, str(fingerprint), first_seen_at, stable_count),
        )
        self.db.commit()
        return stable_count, now - first_seen_at


class Command(BaseCommand):
    help = "Poll server-managed acquisition routes, stage stable files, and upload verified spool copies."

    def add_arguments(self, parser):
        parser.add_argument("--interval", type=int, default=settings.ACQUISITION_AGENT_INTERVAL_SECONDS)
        parser.add_argument("--once", action="store_true")
        parser.add_argument("--stability-checks", type=int, default=settings.ACQUISITION_AGENT_STABILITY_CHECKS)
        parser.add_argument("--chunk-size", type=int, default=settings.MSCONNECT_UPLOAD_CHUNK_SIZE_BYTES)

    def handle(self, *args, **options):
        if not settings.MSCONNECT_AGENT_TOKEN:
            raise CommandError("MSCONNECT_AGENT_TOKEN must be set for the staged upload agent.")
        agent_name = settings.MSCONNECT_AGENT_NAME or socket.gethostname()
        base_url = resolve_api_base_url(role="acquisition_agent", token=settings.MSCONNECT_AGENT_TOKEN, configured_base_url=settings.MSCONNECT_API_BASE_URL)
        if not base_url:
            raise CommandError("Unable to locate the Django API. Set MSCONNECT_API_BASE_URL.")
        client = AgentApiClient(base_url=base_url, token=settings.MSCONNECT_AGENT_TOKEN)
        state_path = Path(settings.MSCONNECT_AGENT_STATE_DB)
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state = State(state_path)
        while True:
            try:
                config = client.get_config()
                root = Path(config["source_root"]) if config.get("source_root") else None
                if root is None and not config.get("routes"):
                    self.stdout.write("No acquisition source is configured yet; waiting for server configuration.")
                candidates = 0
                uploads_completed = 0
                latest_candidate = None
                latest_route = None
                latest_activity = "scanning"
                for route in config.get("routes", []):
                    if route.get("status") == "paused":
                        continue
                    if route.get("source_path"):
                        source_base = Path(route["source_path"])
                    elif root is not None:
                        source_base = self._safe_join(root, route.get("source_prefix", ""))
                    else:
                        self.stderr.write(self.style.ERROR(f"route {route.get('name', route.get('id'))} has no worklist output folder"))
                        continue
                    if not source_base.is_dir():
                        self.stderr.write(self.style.ERROR(f"worklist acquisition folder is unavailable or unreadable: {source_base}"))
                        continue
                    spool_base = self._safe_join(Path(settings.MSCONNECT_SPOOL_ROOT), route["spool_folder"])
                    spool_base.mkdir(parents=True, exist_ok=True)
                    expected_files = {
                        PurePath(str(item.get("expected_filename") or "")).name.casefold(): item
                        for item in route.get("expected_files", [])
                        if item.get("expected_filename")
                    }
                    allowed_extensions = tuple(config.get("allowed_acquisition_extensions") or (".raw", ".mzml", ".mzxml", ".wiff", ".scan", ".d"))
                    expected_by_stem = {}
                    ambiguous_stems = set()
                    for expected_name, item in expected_files.items():
                        stem = Path(expected_name).stem.casefold()
                        if stem in expected_by_stem and expected_by_stem[stem] != item:
                            ambiguous_stems.add(stem)
                        else:
                            expected_by_stem[stem] = item
                    for stem in ambiguous_stems:
                        expected_by_stem.pop(stem, None)
                    for path in self._discover(source_base, allowed_extensions=allowed_extensions):
                        expected = expected_files.get(path.name.casefold())
                        if not expected and path.suffix.lower() in {str(ext).lower() for ext in allowed_extensions}:
                            expected = expected_by_stem.get(path.stem.casefold())
                        if route["mode"] == "worklist" and not expected:
                            continue
                        candidates += 1
                        latest_candidate = path.name
                        latest_route = route.get("name") or str(route.get("id", ""))
                        rel = path.relative_to(source_base).as_posix()
                        fingerprint = _acquisition_fingerprint(path)
                        if fingerprint is None:
                            continue
                        count, stable_seconds = state.observe(route["id"], rel, fingerprint)
                        receipt = state.get(route["id"], rel)
                        if receipt and receipt[0] == str(fingerprint) and receipt[1] == "complete":
                            continue
                        if count < max(1, int(options["stability_checks"])):
                            continue
                        if stable_seconds < max(0, int(route.get("quiet_period_seconds", 0))):
                            continue
                        upload_route = {**route, **(expected or {})}
                        staged = None
                        try:
                            staged = self._stage(path, spool_base, rel, fingerprint)
                            state.put(route["id"], rel, fingerprint, "staged", staged)
                            self._upload(client, staged, path.name, upload_route, rel, fingerprint, int(options["chunk_size"]))
                            state.put(route["id"], rel, fingerprint, "complete", staged)
                            uploads_completed += 1
                            latest_activity = "uploaded"
                            if route.get("delete_spool_after_upload", settings.MSCONNECT_DELETE_SPOOL_AFTER_UPLOAD):
                                self._remove(staged)
                            self.stdout.write(f"uploaded {path} via {route['name']}")
                        except Exception as exc:
                            latest_activity = "upload_failed"
                            state.put(route["id"], rel, fingerprint, "failed", staged or "")
                            self.stderr.write(self.style.ERROR(f"failed {path}: {exc}"))
                            try:
                                client.record_ingestion_failure({"source_path": str(path), "failure_reason": str(exc), "metadata": {"importer": "staged_upload_agent", "route_id": route["id"]}})
                            except AgentApiError:
                                pass
                self._heartbeat(
                    client,
                    agent_name,
                    candidates,
                    config,
                    root,
                    uploads_completed=uploads_completed,
                    latest_candidate=latest_candidate,
                    latest_route=latest_route,
                    latest_activity=latest_activity,
                )
            except Exception as exc:
                self.stderr.write(self.style.ERROR(f"configuration/scan failure: {exc}"))
            if options["once"]:
                return
            time.sleep(max(1, int(options["interval"])))

    @staticmethod
    def _safe_join(base, relative):
        candidate = PurePath(str(relative or "").replace("\\", "/"))
        if candidate.is_absolute() or ".." in candidate.parts:
            raise CommandError(f"Unsafe relative acquisition path: {relative}")
        return Path(base).joinpath(*candidate.parts)

    @staticmethod
    def _discover(source, allowed_extensions=(".raw", ".mzml", ".mzxml", ".wiff", ".scan", ".d")):
        suffixes = {str(suffix).lower() if str(suffix).startswith(".") else f".{str(suffix).lower()}" for suffix in allowed_extensions}
        if source.is_file() or source.suffix.lower() == ".d":
            return [source] if source.suffix.lower() in suffixes else []
        return [p for p in sorted(source.rglob("*")) if (p.is_file() and p.suffix.lower() in suffixes) or (p.is_dir() and p.suffix.lower() == ".d" and ".d" in suffixes)]

    @staticmethod
    def _stage(source, spool_base, rel, fingerprint):
        destination = spool_base / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists() and _acquisition_fingerprint(destination) == fingerprint:
            return destination
        temp = destination.parent / f".{destination.name}.copying-{uuid.uuid4().hex}"
        try:
            if source.is_dir():
                shutil.copytree(source, temp)
            else:
                shutil.copy2(source, temp)
            if _acquisition_fingerprint(source) != fingerprint:
                raise CommandError(f"Source changed while staging: {source}")
            if destination.exists():
                Command._remove(destination)
            temp.replace(destination)
        except Exception:
            Command._remove(temp)
            raise
        return destination

    def _upload(self, client, staged, original_name, route, relative, fingerprint, chunk_size):
        upload_path = staged
        metadata = {
            "importer": "staged_upload_agent",
            "agent_name": settings.MSCONNECT_AGENT_NAME or socket.gethostname(),
            "route_id": route["id"],
            "route_name": route["name"],
            "source_relative_path": relative,
            "source_fingerprint": json.dumps(fingerprint, separators=(",", ":")),
            "mode": route["mode"],
            "experiment_id": route.get("experiment_id"),
            "processing_pipeline_id": route.get("processing_pipeline_id"),
            "worklist_id": route.get("worklist_id"),
            "run_id": route.get("run_id"),
            "expected_filename": route.get("expected_filename") or original_name,
        }
        if staged.is_dir():
            upload_path = self._bundle_directory(staged)
            metadata["directory_bundle"] = True
        size = upload_path.stat().st_size
        content_type = mimetypes.guess_type(upload_path.name)[0] or "application/octet-stream"
        session = client.create_direct_upload(
            {
                "project": route["project_id"],
                "run": route.get("run_id"),
                "filename": original_name,
                "expected_filename": route.get("expected_filename") or original_name,
                "size_bytes": size,
                "chunk_size_bytes": chunk_size,
                "content_type": content_type,
                "delivery_mode": "direct",
                "metadata": metadata,
            }
        )
        digest = hashlib.sha256()
        last_heartbeat = 0.0
        with upload_path.open("rb") as handle:
            for part in session["upload_urls"]:
                length = int(part["end"]) - int(part["start"])
                payload = handle.read(length)
                if len(payload) != length:
                    raise CommandError(f"Unexpected end of staged file: {upload_path}")
                digest.update(payload)
                client.upload_direct_chunk(session["id"], part["part_number"], payload, content_type)
                if time.monotonic() - last_heartbeat >= max(5, int(settings.MSCONNECT_AGENT_HEARTBEAT_SECONDS)):
                    client.heartbeat(
                        name=settings.MSCONNECT_AGENT_NAME or socket.gethostname(),
                        node_type="acquisition_agent",
                        status="busy",
                        container_image=settings.MSCONNECT_IMAGE,
                        metadata={
                            "mode": "staged-direct-upload",
                            "latest_activity": "uploading",
                            "latest_candidate": original_name,
                            "latest_route": route.get("name"),
                            "upload_part": part["part_number"],
                            "upload_part_count": len(session["upload_urls"]),
                        },
                        settings={"source_root": settings.MSCONNECT_ACQUISITION_SOURCE_ROOT, "spool_root": settings.MSCONNECT_SPOOL_ROOT},
                        release_version=settings.MSCONNECT_RELEASE_VERSION,
                    )
                    last_heartbeat = time.monotonic()
        client.complete_direct_upload(session["id"], digest.hexdigest())
        if upload_path != staged:
            upload_path.unlink(missing_ok=True)

    @staticmethod
    def _bundle_directory(path):
        bundle = path.parent / f".{path.name}.msconnect-upload.zip"
        with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_STORED) as archive:
            for child in sorted(path.rglob("*")):
                if child.is_file():
                    archive.write(child, Path(path.name) / child.relative_to(path))
        return bundle

    @staticmethod
    def _remove(path):
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)

    @staticmethod
    def _heartbeat(client, agent_name, candidates, config, root, *, uploads_completed=0, latest_candidate=None, latest_route=None, latest_activity="idle"):
        if root is not None:
            validation = {
                "ok": _directory_is_readable(root),
                "path": str(root),
                "config_version": config.get("config_version"),
                "checked_at": time.time(),
            }
        else:
            route_checks = []
            active_routes = [route for route in config.get("routes", []) if route.get("status") != "paused"]
            for route in active_routes:
                source_path = route.get("source_path")
                route_check = {
                    "route_id": route.get("id"),
                    "route_name": route.get("name"),
                    "path": str(source_path or ""),
                    "ok": bool(source_path) and _directory_is_readable(Path(source_path)),
                }
                if not source_path:
                    route_check["error"] = "worklist acquisition output folder is not configured"
                elif not route_check["ok"]:
                    route_check["error"] = "folder does not exist or is not readable"
                route_checks.append(route_check)
            validation = {
                "ok": bool(route_checks) and all(route["ok"] for route in route_checks),
                "path": None,
                "routes": route_checks,
                "config_version": config.get("config_version"),
                "checked_at": time.time(),
            }
        try:
            client.report_config_validation(validation)
            client.heartbeat(
                name=agent_name,
                node_type="acquisition_agent",
                status="idle",
                container_image=settings.MSCONNECT_IMAGE,
                metadata={
                    "mode": "staged-direct-upload",
                    "candidate_count": candidates,
                    "uploads_completed_this_scan": uploads_completed,
                    "latest_candidate": latest_candidate,
                    "latest_route": latest_route,
                    "latest_activity": latest_activity,
                    "last_scan_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "config_version": config.get("config_version"),
                    "source_root_validation": validation,
                },
                settings={"source_root": str(root) if root is not None else None, "spool_root": settings.MSCONNECT_SPOOL_ROOT},
                release_version=settings.MSCONNECT_RELEASE_VERSION,
            )
        finally:
            write_heartbeat_marker(agent_name=agent_name, role="acquisition_agent", status="idle", node_type="acquisition_agent")


def _directory_is_readable(path: Path) -> bool:
    try:
        path = Path(path)
        if not path.is_dir():
            return False
        next(path.iterdir(), None)
        return True
    except OSError:
        return False
