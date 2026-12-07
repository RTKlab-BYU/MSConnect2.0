import json
import time
from urllib import error, request


class AgentApiError(RuntimeError):
    pass


class AgentApiClient:
    def __init__(self, *, base_url: str, token: str, timeout: int = 30, retries: int = 5, retry_backoff: float = 1.0):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.retries = max(1, retries)
        self.retry_backoff = max(0.0, retry_backoff)

    def heartbeat(self, *, name: str, node_type: str, status: str, container_image: str, metadata=None, settings=None, release_version: str = ""):
        return self._request(
            "POST",
            "/agents/heartbeat/",
            {
                "name": name,
                "node_type": node_type,
                "status": status,
                "container_image": container_image,
                "release_version": release_version,
                "metadata": metadata or {},
                "settings": settings or {},
            },
        )

    def report_diann_inventory(self, *, name: str, installations: list[dict], metadata=None, settings=None):
        return self._request(
            "POST",
            "/agents/diann-inventory/",
            {
                "name": name,
                "installations": installations,
                "metadata": metadata or {},
                "settings": settings or {},
            },
        )

    def ping(self):
        return self._request("GET", "/agents/ping/")

    def get_config(self):
        return self._request("GET", "/agents/config/")

    def report_config_validation(self, validation: dict):
        return self._request("POST", "/agents/config/", {"validation": validation})

    def import_raw_file(self, payload: dict):
        return self._request("POST", "/agents/raw-files/import/", payload)

    def record_ingestion_failure(self, payload: dict):
        return self._request("POST", "/agents/ingestion-failures/", payload)

    def create_direct_upload(self, payload: dict):
        return self._request("POST", "/direct-uploads/", payload)

    def upload_direct_chunk(self, session_id: int, part_number: int, payload: bytes, content_type: str = "application/octet-stream"):
        return self._request_bytes(
            "PUT",
            f"/direct-uploads/{session_id}/chunks/{part_number}/",
            payload,
            content_type=content_type,
        )

    def complete_direct_upload(self, session_id: int, checksum_sha256: str):
        return self._request("POST", f"/direct-uploads/{session_id}/complete/", {"checksum_sha256": checksum_sha256})

    def claim_next_job(self, *, node_name: str):
        return self._request("POST", "/processing-jobs/claim-next/", {"node_name": node_name}, allow_empty=True)

    def start_job(self, job_id: int, *, node_name: str, lease_token: str = ""):
        return self._request("POST", f"/processing-jobs/{job_id}/start/", {"node_name": node_name, "lease_token": lease_token})

    def renew_job(self, job_id: int, *, node_name: str, lease_token: str):
        return self._request("POST", f"/processing-jobs/{job_id}/renew/", {"node_name": node_name, "lease_token": lease_token})

    def append_job_live_log(self, job_id: int, *, node_name: str, lease_token: str, sequence: int, content: str):
        return self._request(
            "POST",
            f"/agents/processing-jobs/{job_id}/live-log/",
            {
                "node_name": node_name,
                "lease_token": lease_token,
                "sequence": sequence,
                "content": content,
            },
        )

    def complete_job(self, job_id: int, payload: dict):
        body = {"node_name": payload.pop("node_name")}
        body["lease_token"] = payload.pop("lease_token", "")
        body.update(payload)
        return self._request("POST", f"/processing-jobs/{job_id}/complete/", body)

    def fail_job(self, job_id: int, payload: dict):
        body = {"node_name": payload.pop("node_name")}
        body["lease_token"] = payload.pop("lease_token", "")
        body.update(payload)
        return self._request("POST", f"/processing-jobs/{job_id}/fail/", body)

    def _request(self, method: str, path: str, payload: dict | None = None, *, allow_empty: bool = False):
        data = None
        headers = {"Authorization": f"Bearer {self.token}"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"

        last_error = None
        for attempt in range(1, self.retries + 1):
            http_request = request.Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)
            try:
                with request.urlopen(http_request, timeout=self.timeout) as response:
                    raw = response.read().decode("utf-8")
                    if not raw:
                        return None
                    return json.loads(raw)
            except error.HTTPError as exc:
                body = exc.read().decode("utf-8", errors="replace")
                if allow_empty and exc.code == 204:
                    return None
                last_error = AgentApiError(f"{method} {path} failed with HTTP {exc.code}: {body}")
                if exc.code < 500 or attempt == self.retries:
                    raise last_error from exc
            except error.URLError as exc:
                last_error = AgentApiError(f"{method} {path} failed: {exc.reason}")
                if attempt == self.retries:
                    raise last_error from exc

            time.sleep(self.retry_backoff * attempt)

        raise last_error or AgentApiError(f"{method} {path} failed.")

    def _request_bytes(self, method: str, path: str, payload: bytes, *, content_type: str):
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": content_type}
        last_error = None
        for attempt in range(1, self.retries + 1):
            http_request = request.Request(f"{self.base_url}{path}", data=payload, headers=headers, method=method)
            try:
                with request.urlopen(http_request, timeout=self.timeout) as response:
                    raw = response.read().decode("utf-8")
                    return json.loads(raw) if raw else None
            except error.HTTPError as exc:
                body = exc.read().decode("utf-8", errors="replace")
                last_error = AgentApiError(f"{method} {path} failed with HTTP {exc.code}: {body}")
                if exc.code < 500 or attempt == self.retries:
                    raise last_error from exc
            except error.URLError as exc:
                last_error = AgentApiError(f"{method} {path} failed: {exc.reason}")
                if attempt == self.retries:
                    raise last_error from exc
            time.sleep(self.retry_backoff * attempt)
        raise last_error or AgentApiError(f"{method} {path} failed.")
