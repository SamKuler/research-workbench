"""HTTP client and run lifecycle."""

from __future__ import annotations

import json
import mimetypes
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx


class WorkbenchError(RuntimeError):
    """An HTTP error returned by Research Workbench."""

    def __init__(self, status_code: int, detail: Any) -> None:
        self.status_code = status_code
        self.detail = detail
        message = detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)
        prefix = "Workbench permission denied" if status_code == 403 else "Workbench request failed"
        super().__init__(f"{prefix} (HTTP {status_code}): {message}")


def _id(value: str) -> str:
    return quote(value, safe="")


class Client:
    """Connect to a Workbench installation using a bearer token."""

    def __init__(
        self,
        base_url: str,
        token: str,
        timeout: float = 30,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        url = base_url.rstrip("/")
        api_url = url if url.endswith("/api") else f"{url}/api"
        self._token = token
        self._http = httpx.Client(
            base_url=api_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
            transport=transport,
        )

    @classmethod
    def from_env(cls, timeout: float = 30) -> Client:
        url = os.environ.get("WORKBENCH_URL")
        token = os.environ.get("WORKBENCH_TOKEN")
        if not url or not token:
            raise ValueError("Set WORKBENCH_URL and WORKBENCH_TOKEN before using Client.from_env().")
        return cls(url, token, timeout)

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def _redact(self, value: Any) -> Any:
        if isinstance(value, str):
            return value.replace(self._token, "[redacted]") if self._token else value
        if isinstance(value, list):
            return [self._redact(item) for item in value]
        if isinstance(value, dict):
            return {self._redact(key): self._redact(item) for key, item in value.items()}
        return value

    def _request(self, method: str, path: str, *, retry: bool = False, **kwargs: Any) -> Any:
        attempts = 3 if retry else 1
        for attempt in range(attempts):
            try:
                response = self._http.request(method, path, **kwargs)
            except httpx.TransportError:
                if attempt == attempts - 1:
                    raise
            else:
                if response.status_code not in {502, 503, 504} or attempt == attempts - 1:
                    break
            time.sleep(0.25 * (2**attempt))

        if not response.is_success:
            try:
                payload = response.json()
            except ValueError:
                payload = response.text or response.reason_phrase
            detail = payload.get("detail", payload) if isinstance(payload, dict) else payload
            raise WorkbenchError(response.status_code, self._redact(detail))
        return None if response.status_code == 204 else response.json()

    def projects(self) -> list[dict[str, Any]]:
        return self._request("GET", "projects")

    def milestones(self, project_id: str) -> list[dict[str, Any]]:
        """Read the project roadmap with task-derived progress."""
        return self._request("GET", "milestones", params={"project_id": project_id})

    def get_milestone(self, milestone_id: str) -> dict[str, Any]:
        """Read a milestone with its tasks, runs and latest result revisions."""
        return self._request("GET", f"milestones/{_id(milestone_id)}")

    def create_milestone(
        self,
        project_id: str,
        title: str,
        *,
        description: str = "",
        deliverable: str = "",
        start_date: str | None = None,
        due_date: str | None = None,
    ) -> dict[str, Any]:
        return self._request("POST", "milestones", json={
            "project_id": project_id, "title": title, "description": description,
            "deliverable": deliverable, "start_date": start_date, "due_date": due_date,
        })

    def update_milestone(
        self, milestone_id: str, *, version: int, **fields: Any,
    ) -> dict[str, Any]:
        """Patch supplied fields; None clears a date and version detects concurrent edits."""
        return self._request("PATCH", f"milestones/{_id(milestone_id)}",
                             json={"version": version, **fields})

    def tasks(self, project_id: str) -> list[dict[str, Any]]:
        return self._request("GET", "tasks", params={"project_id": project_id})

    def create_task(
        self,
        project_id: str,
        title: str,
        *,
        description: str = "",
        status: str = "todo",
        priority: str = "p1",
        due_at: str | None = None,
        budget_usd: float | None = None,
        milestone_id: str | None = None,
        assignee_user_id: str | None = None,
    ) -> dict[str, Any]:
        payload = {
            "project_id": project_id, "title": title, "description": description,
            "status": status, "priority": priority, "due_at": due_at,
            "budget_usd": budget_usd,
        }
        if milestone_id is not None:
            payload["milestone_id"] = milestone_id
        if assignee_user_id is not None:
            payload["assignee_user_id"] = assignee_user_id
        return self._request("POST", "tasks", json=payload)

    def claim_task(self, task_id: str) -> dict[str, Any]:
        return self._request("POST", f"tasks/{_id(task_id)}/claim")

    def get_task(self, task_id: str) -> dict[str, Any]:
        return self._request("GET", f"tasks/{_id(task_id)}")

    def update_task(self, task_id: str, *, version: int, **fields: Any) -> dict[str, Any]:
        """Update a task using its observed version; conflicts retain the caller's fields."""
        return self._request("PATCH", f"tasks/{_id(task_id)}", json={"version": version, **fields})

    def release_task(self, task_id: str, *, version: int) -> dict[str, Any]:
        return self._request("POST", f"tasks/{_id(task_id)}/release", json={"version": version})

    def transfer_task(self, task_id: str, assignee_user_id: str, *, version: int) -> dict[str, Any]:
        return self._request("POST", f"tasks/{_id(task_id)}/transfer",
                             json={"version": version, "assignee_user_id": assignee_user_id})

    def delete_task(self, task_id: str, *, version: int) -> None:
        self._request("DELETE", f"tasks/{_id(task_id)}", params={"version": version})

    def runs(self, project_id: str) -> list[dict[str, Any]]:
        return self._request("GET", "runs", params={"project_id": project_id})

    def results(self, project_id: str) -> list[dict[str, Any]]:
        return self._request("GET", "results", params={"project_id": project_id})

    def list_results(
        self,
        project_id: str | None = None,
        *,
        run_id: str | None = None,
        kind: str | None = None,
        search: str | None = None,
        limit: int = 200,
        offset: int = 0,
        include_payload: bool = False,
    ) -> list[dict[str, Any]]:
        """Read a page of latest revisions; payloads are optional for lists."""
        params = {"project_id": project_id, "run_id": run_id, "kind": kind,
                  "search": search, "limit": limit, "offset": offset,
                  "include_payload": include_payload}
        return self._request("GET", "results", params={
            key: value for key, value in params.items() if value is not None
        })

    def revisions(
        self, result_id: str, *, limit: int = 100, offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Read a page of version metadata for a result."""
        return self._request("GET", f"results/{_id(result_id)}/versions",
                             params={"limit": limit, "offset": offset})

    def get_result(self, result_id: str, revision: int | None = None) -> dict[str, Any]:
        params = {} if revision is None else {"revision": revision}
        return self._request("GET", f"results/{_id(result_id)}", params=params)

    def run(
        self,
        project_id: str,
        name: str,
        total: int | None = 0,
        config: dict[str, Any] | None = None,
        task_id: str | None = None,
        parent_run_id: str | None = None,
    ) -> Run:
        return Run(self, project_id, name, total, config, task_id, parent_run_id)


class Run:
    """Report cumulative progress and finish a run when its context exits."""

    def __init__(
        self,
        client: Client,
        project_id: str,
        name: str,
        total: int | None,
        config: dict[str, Any] | None,
        task_id: str | None,
        parent_run_id: str | None = None,
    ) -> None:
        self._client = client
        self._create = {
            "project_id": project_id,
            "name": name,
            "total": total,
            "config": {} if config is None else config,
            "task_id": task_id,
        }
        if parent_run_id is not None:
            self._create["parent_run_id"] = parent_run_id
            if task_id is None:
                self._create.pop("task_id")
        self.id: str | None = None
        self._enter_attempted = False
        self._finalize_attempted = False

    def __enter__(self) -> Run:
        if self._enter_attempted:
            raise RuntimeError("A run context can be entered only once.")
        self._enter_attempted = True
        self.id = self._client._request("POST", "runs", json=self._create)["id"]
        return self

    def __exit__(self, exc_type: Any, exc: BaseException | None, traceback: Any) -> None:
        if self._finalize_attempted:
            return
        if exc is None:
            self.finish()
        else:
            try:
                self.fail(f"{type(exc).__name__}: {exc}")
            except Exception as reporting_error:
                if hasattr(exc, "add_note"):
                    exc.add_note(f"Could not report the run failure: {reporting_error}")

    def _path(self, *, allow_finalized: bool = False) -> str:
        if self.id is None:
            raise RuntimeError("Enter the run context before sending updates.")
        if self._finalize_attempted and not allow_finalized:
            raise RuntimeError("The run has already been finalized or its finalization was attempted.")
        return f"runs/{_id(self.id)}"

    def heartbeat(
        self,
        *,
        stage: str | None = None,
        completed: int | None = None,
        total: int | None = None,
        cost_usd: float | None = None,
        cost_cny: float | None = None,
        cny_usd_rate: float | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> dict[str, Any]:
        fields = {
            "stage": stage,
            "completed": completed,
            "total": total,
            "cost_usd": cost_usd,
            "cost_cny": cost_cny,
            "cny_usd_rate": cny_usd_rate,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        }
        return self._client._request(
            "POST",
            f"{self._path()}/heartbeat",
            retry=True,
            json={key: value for key, value in fields.items() if value is not None},
        )

    def log_records(self, records: list[dict[str, Any]]) -> dict[str, Any]:
        return self._client._request(
            "POST", f"{self._path()}/records", retry=True, json={"records": records}
        )

    def log_metrics(self, values: dict[str, float], step: int) -> dict[str, Any]:
        metrics = [{"name": name, "step": step, "value": value} for name, value in values.items()]
        return self._client._request(
            "POST", f"{self._path()}/metrics", retry=True, json={"metrics": metrics}
        )

    def publish_result(
        self, key: str, title: str, kind: str, payload: dict[str, Any], *,
        metadata: dict[str, Any] | None = None,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """Publish a stable run key, including after completion.

        Without a revision precondition, identical content preserves its revision.
        An expected revision of zero requires creation; another value checks
        the current revision before comparing content. A lost CAS response may
        surface as WorkbenchError(409) on retry; read back to resolve it.
        """
        body = {"key": key, "title": title, "kind": kind, "payload": payload}
        if metadata is not None:
            body["metadata"] = metadata
        if expected_revision is not None:
            body["expected_revision"] = expected_revision
        content = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return self._client._request(
            "POST", f"{self._path(allow_finalized=True)}/results", retry=True,
            content=content, headers={"Content-Type": "application/json"},
        )

    def log_result_metrics(
        self, key: str, title: str, values: dict[str, float | None], *,
        units: dict[str, str] | None = None,
        directions: dict[str, str] | None = None,
        metadata: dict[str, Any] | None = None,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        payload = {"values": values}
        if units is not None:
            payload["units"] = units
        if directions is not None:
            payload["directions"] = directions
        return self.publish_result(key, title, "metrics", payload,
                                   metadata=metadata, expected_revision=expected_revision)

    def log_table(
        self, key: str, title: str, rows: list[dict[str, Any]], *,
        columns: list[dict[str, str]],
        metadata: dict[str, Any] | None = None,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """Publish typed rows; use import_table for CSV/JSON type inference."""
        return self.publish_result(key, title, "table", {"columns": columns, "rows": rows},
                                   metadata=metadata, expected_revision=expected_revision)

    def log_chart(
        self, key: str, title: str, series: list[dict[str, Any]], *,
        chart_type: str = "line", x_label: str | None = None,
        y_label: str | None = None, metadata: dict[str, Any] | None = None,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        payload = {"chart_type": chart_type, "series": series}
        if x_label is not None:
            payload["x_label"] = x_label
        if y_label is not None:
            payload["y_label"] = y_label
        return self.publish_result(key, title, "chart", payload,
                                   metadata=metadata, expected_revision=expected_revision)

    def log_text(
        self, key: str, title: str, text: str, *, format: str = "plain",
        metadata: dict[str, Any] | None = None,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        return self.publish_result(key, title, "text", {"text": text, "format": format},
                                   metadata=metadata, expected_revision=expected_revision)

    def upload_file(self, path: str | Path) -> dict[str, Any]:
        """Upload one immutable artifact; transport errors are not retried."""
        self._path(allow_finalized=True)
        artifact = Path(path)
        media_type, _ = mimetypes.guess_type(artifact.name)
        with artifact.open("rb") as stream:
            return self._client._request(
                "POST", "artifacts",
                data={"project_id": self._create["project_id"], "run_id": self.id},
                files={"file": (artifact.name, stream, media_type or "application/octet-stream")},
            )

    def upload_image(self, path: str | Path) -> dict[str, Any]:
        """Upload PNG/JPEG through the legacy image API."""
        self._path()
        return self.upload_file(path)

    def _log_artifact(
        self, key: str, title: str, path: str | Path, kind: str, *,
        caption: str | None, metadata: dict[str, Any] | None,
        expected_revision: int | None,
    ) -> dict[str, Any]:
        artifact = self.upload_file(path)
        payload = {"artifact_id": artifact["id"]}
        if caption is not None:
            payload["caption"] = caption
        return self.publish_result(key, title, kind, payload,
                                   metadata=metadata, expected_revision=expected_revision)

    def log_image(
        self, key: str, title: str, path: str | Path, *, caption: str | None = None,
        metadata: dict[str, Any] | None = None,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """Upload PNG/JPEG once, then publish its immutable artifact ID."""
        return self._log_artifact(key, title, path, "image", caption=caption,
                                  metadata=metadata, expected_revision=expected_revision)

    def log_file(
        self, key: str, title: str, path: str | Path, *, caption: str | None = None,
        metadata: dict[str, Any] | None = None,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        return self._log_artifact(key, title, path, "file", caption=caption,
                                  metadata=metadata, expected_revision=expected_revision)

    def import_table(
        self, key: str, title: str, path: str | Path, *,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """Import CSV/JSON using server-side parsing and type inference."""
        endpoint = f"{self._path(allow_finalized=True)}/results/import"
        artifact = Path(path)
        media_type, _ = mimetypes.guess_type(artifact.name)
        data = {"key": key, "title": title}
        if expected_revision is not None:
            data["expected_revision"] = str(expected_revision)
        with artifact.open("rb") as stream:
            return self._client._request(
                "POST", endpoint, data=data,
                files={"file": (artifact.name, stream, media_type or "application/octet-stream")},
            )

    def aggregate_result(
        self, source_id: str, *, revision: int, key: str, title: str,
        group_by: list[str], aggregations: list[dict[str, str]],
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """Publish a server aggregation derived from one fixed source revision."""
        self._path(allow_finalized=True)
        body = {"revision": revision, "key": key, "title": title,
                "group_by": group_by, "aggregations": aggregations}
        if expected_revision is not None:
            body["expected_revision"] = expected_revision
        return self._client._request("POST", f"results/{_id(source_id)}/aggregate", json=body)

    def _finalize(self, fields: dict[str, Any]) -> dict[str, Any] | None:
        if self._finalize_attempted:
            return None
        path = self._path()
        self._finalize_attempted = True
        return self._client._request("PATCH", path, json=fields)

    def finish(self) -> dict[str, Any] | None:
        return self._finalize({"status": "completed"})

    def fail(self, error: str) -> dict[str, Any] | None:
        return self._finalize({"status": "failed", "error": self._client._redact(error)[:100_000]})
