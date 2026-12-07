import json

import httpx
import pytest

from research_workbench import Client, WorkbenchError


def test_run_reports_progress_and_finishes_once(tmp_path):
    calls = []

    def respond(request):
        assert request.headers["Authorization"] == "Bearer test-token"
        path = request.url.path
        if path == "/api/artifacts":
            assert request.headers["Content-Type"].startswith("multipart/form-data;")
            assert b'name="project_id"\r\n\r\nproject' in request.content
            assert b'name="run_id"\r\n\r\nrun' in request.content
            assert b'filename="plot.png"' in request.content
            assert b"image contents" in request.content
            body = None
        else:
            body = json.loads(request.content) if request.content else None
        calls.append((request.method, path, body))
        return httpx.Response(200, json={"id": "run"})

    image = tmp_path / "plot.png"
    image.write_bytes(b"image contents")
    records = [{"sample_id": "s", "y_true": True, "y_pred": False, "score": 0.4}]
    with Client("http://workbench.test", "test-token", transport=httpx.MockTransport(respond)) as client:
        with client.run("project", "Example", 2, {"demo": True}, "task") as run:
            run.heartbeat(stage="working", completed=0, cost_usd=0.0, input_tokens=10)
            run.log_records(records)
            run.log_metrics({"accuracy": 0.5}, 1)
            run.upload_image(image)
            run.finish()
            run.fail("already finished")
        with pytest.raises(RuntimeError, match="already been finalized"):
            run.heartbeat()
    assert calls == [
        ("POST", "/api/runs", {"project_id": "project", "task_id": "task", "name": "Example",
                               "total": 2, "config": {"demo": True}}),
        ("POST", "/api/runs/run/heartbeat",
         {"stage": "working", "completed": 0, "cost_usd": 0.0, "input_tokens": 10}),
        ("POST", "/api/runs/run/records", {"records": records}),
        ("POST", "/api/runs/run/metrics", {"metrics": [{"name": "accuracy", "step": 1, "value": 0.5}]}),
        ("POST", "/api/artifacts", None),
        ("PATCH", "/api/runs/run", {"status": "completed"}),
    ]


@pytest.mark.parametrize("status_code", [200, 503])
def test_failure_preserves_exception_and_redacts_token(status_code):
    sent = []

    def respond(request):
        if request.method == "POST":
            return httpx.Response(200, json={"id": "run"})
        sent.append(json.loads(request.content))
        return httpx.Response(status_code, json={"detail": "test-token, service unavailable"})

    original = LookupError("failed with test-token")
    with Client("http://workbench.test", "test-token", transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(LookupError) as caught:
            with client.run("project", "Example"):
                raise original
    assert caught.value is original
    assert sent == [{"status": "failed", "error": "LookupError: failed with [redacted]"}]
    assert "test-token" not in str(getattr(original, "__notes__", []))


def test_temporary_reporting_failure_retries_but_creation_does_not(monkeypatch):
    monkeypatch.setattr("research_workbench.client.time.sleep", lambda _: None)
    calls = []
    resets = 0

    def respond(request):
        nonlocal resets
        calls.append((request.method, request.url.path))
        if request.url.path.endswith("/heartbeat"):
            resets += 1
            if resets < 3:
                raise httpx.ReadTimeout("lost reply", request=request)
            return httpx.Response(200, json={"completed": 1})
        if len(calls) <= 2:
            return httpx.Response(503, json={"detail": "service unavailable"})
        return httpx.Response(200, json={"id": "run"})

    with Client("http://workbench.test/api/", "test-token", transport=httpx.MockTransport(respond)) as client:
        run = client.run("project", "Failed create")
        with pytest.raises(WorkbenchError) as unavailable:
            with run:
                pytest.fail("body must not be entered after failed creation")
        assert unavailable.value.status_code == 503
        assert calls == [("POST", "/api/runs")]
        with pytest.raises(RuntimeError, match="only once"):
            with run:
                pytest.fail("a failed creation cannot be retried by re-entering")
        with pytest.raises(WorkbenchError):
            with client.run("project", "Another failed create"):
                pytest.fail("body must not be entered after failed creation")
        with client.run("project", "Successful") as successful:
            assert successful.heartbeat(completed=1) == {"completed": 1}
    assert calls == [
        ("POST", "/api/runs"),
        ("POST", "/api/runs"),
        ("POST", "/api/runs"),
        ("POST", "/api/runs/run/heartbeat"),
        ("POST", "/api/runs/run/heartbeat"),
        ("POST", "/api/runs/run/heartbeat"),
        ("PATCH", "/api/runs/run"),
    ]


def test_project_task_and_frozen_result_wire_format():
    calls = []

    def respond(request):
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, dict(request.url.params), body))
        if request.url.path.endswith("/claim"):
            return httpx.Response(403, json={"detail": "test-token cannot claim task"})
        return httpx.Response(200, json={})

    with Client("http://workbench.test", "test-token", transport=httpx.MockTransport(respond)) as client:
        client.projects()
        client.tasks("project")
        client.create_task("project", "Test", status="queued")
        with pytest.raises(WorkbenchError, match="permission denied") as forbidden:
            client.claim_task("task")
        assert forbidden.value.detail == "[redacted] cannot claim task"
        assert forbidden.value.status_code == 403
        assert "test-token" not in str(forbidden.value)
        client.results("project")
        client.get_result("result", revision=4)
    assert calls == [
        ("GET", "/api/projects", {}, None),
        ("GET", "/api/tasks", {"project_id": "project"}, None),
        ("POST", "/api/tasks", {}, {"project_id": "project", "title": "Test", "description": "",
                                     "status": "queued", "priority": "p1", "due_at": None, "budget_usd": None}),
        ("POST", "/api/tasks/task/claim", {}, None),
        ("GET", "/api/results", {"project_id": "project"}, None),
        ("GET", "/api/results/result", {"revision": "4"}, None),
    ]


@pytest.mark.parametrize("task_id", [None, "task"])
def test_rerun_creates_independent_run_and_preserves_parent_reference(task_id):
    calls = []

    def respond(request):
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body))
        return httpx.Response(200, json={"id": "new-run"})

    with Client("http://workbench.test", "test-token", transport=httpx.MockTransport(respond)) as client:
        with client.run("project", "Rerun", 2, {"seed": 42}, task_id,
                        parent_run_id="parent-run") as run:
            assert run.id == "new-run"
            run.log_records([{"sample_id": "sample", "native_score": 0.75}])
    create_payload = {"project_id": "project", "name": "Rerun", "total": 2,
                      "config": {"seed": 42}, "parent_run_id": "parent-run"}
    if task_id is not None:
        create_payload["task_id"] = task_id
    assert calls == [
        ("POST", "/api/runs", create_payload),
        ("POST", "/api/runs/new-run/records",
         {"records": [{"sample_id": "sample", "native_score": 0.75}]}),
        ("PATCH", "/api/runs/new-run", {"status": "completed"}),
    ]


def test_run_reports_cumulative_native_currency_costs_and_recorded_rate():
    calls = []

    def respond(request):
        calls.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"id": "run"})

    with Client("http://workbench.test", "test-token", transport=httpx.MockTransport(respond)) as client:
        with client.run("project", "Bilingual billing") as run:
            run.heartbeat(cost_usd=0, cost_cny=35)
            run.heartbeat(cost_usd=1, cost_cny=70, cny_usd_rate=0.14, completed=2)
    assert calls[1:3] == [
        ("POST", "/api/runs/run/heartbeat", {"cost_usd": 0, "cost_cny": 35}),
        ("POST", "/api/runs/run/heartbeat",
         {"cost_usd": 1, "cost_cny": 70, "cny_usd_rate": 0.14, "completed": 2}),
    ]


def test_run_heartbeat_supports_freeform_usage_breakdown():
    calls = []

    def respond(request):
        calls.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"id": "run"})

    usage = [{
        "component": "train",
        "resource": "a100-gpu",
        "metrics": {"gpu_hour": 2.5, "checkpoints": 4},
        "cost_usd": None,
        "cost_source": "reported",
    }]
    with Client("http://workbench.test", "test-token", transport=httpx.MockTransport(respond)) as client:
        with client.run("project", "Breakdown run") as run:
            run.heartbeat(usage_breakdown=usage)

    assert calls[1] == (
        "POST",
        "/api/runs/run/heartbeat",
        {"usage_breakdown": usage},
    )
