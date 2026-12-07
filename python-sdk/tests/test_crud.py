import json

import httpx
import pytest

from research_workbench import Client


def test_project_overview_search_milestone_delete_and_skill_version():
    calls = []

    def respond(request):
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, dict(request.url.params), body))
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(200, json={"id": "m1", "version": 5})

    with Client("https://wb.test", "tok", transport=httpx.MockTransport(respond)) as client:
        client.get_project("p1")
        client.update_project("p1", name="Renamed", budget_usd=500.0)
        client.overview("p1")
        client.assignable_members("p1")
        client.search("p1", "gpt-6", kind="task", limit=10, offset=2)
        client.skill_version()
        client.delete_milestone("m1")
        client.delete_milestone("m1", version=6)
        client.update_milestone("m1", title="Phase 2")

    assert calls == [
        ("GET", "/api/projects/p1", {}, None),
        ("PATCH", "/api/projects/p1", {}, {"name": "Renamed", "budget_usd": 500.0}),
        ("GET", "/api/projects/p1/overview", {}, None),
        ("GET", "/api/projects/p1/assignable-members", {}, None),
        ("GET", "/api/search", {"project_id": "p1", "q": "gpt-6", "kind": "task", "limit": "10", "offset": "2"}, None),
        ("GET", "/api/skill/version", {}, None),
        ("GET", "/api/milestones/m1", {}, None),
        ("DELETE", "/api/milestones/m1", {"version": "5"}, None),
        ("DELETE", "/api/milestones/m1", {"version": "6"}, None),
        ("GET", "/api/milestones/m1", {}, None),
        ("PATCH", "/api/milestones/m1", {}, {"version": 5, "title": "Phase 2"}),
    ]


def test_budget_expenses_and_run_inspection_crud():
    calls = []

    def respond(request):
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, dict(request.url.params), body))
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(200, json={"id": "x1", "version": 2})

    with Client("https://wb.test", "tok", transport=httpx.MockTransport(respond)) as client:
        client.budget("p1")
        client.expenses("p1")
        client.create_expense("p1", "A100", 120.5, "2026-12-07", category="compute", note="batch")
        client.update_expense("e1", version=2, amount=130.0, note="adjusted")
        client.delete_expense("e1", version=3)
        client.runs("p1", task_id="t1", status="completed", search="eval", limit=20, offset=5)
        client.get_run("r1")
        client.related_runs("r1", limit=10, offset=0)
        client.run_records("r1")
        client.run_metrics("r1")
        client.update_run_rate("r1", 0.14)

    assert calls == [
        ("GET", "/api/budget", {"project_id": "p1"}, None),
        ("GET", "/api/expenses", {"project_id": "p1"}, None),
        ("POST", "/api/expenses", {}, {
            "project_id": "p1", "title": "A100", "amount": 120.5, "date": "2026-12-07",
            "category": "compute", "currency": "USD", "note": "batch",
        }),
        ("PUT", "/api/expenses/e1", {}, {"version": 2, "amount": 130.0, "note": "adjusted"}),
        ("DELETE", "/api/expenses/e1", {"version": "3"}, None),
        ("GET", "/api/runs", {"project_id": "p1", "task_id": "t1", "status": "completed", "search": "eval", "limit": "20", "offset": "5"}, None),
        ("GET", "/api/runs/r1", {}, None),
        ("GET", "/api/runs/r1/related", {"limit": "10", "offset": "0"}, None),
        ("GET", "/api/runs/r1/records", {}, None),
        ("GET", "/api/runs/r1/metrics", {}, None),
        ("PATCH", "/api/runs/r1", {}, {"cny_usd_rate": 0.14}),
    ]


def test_documents_comments_references_trash_pins_and_artifacts_crud():
    calls = []

    def respond(request):
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, dict(request.url.params), body))
        if request.method == "DELETE" or (request.url.path.startswith("/api/trash/") and request.url.path.endswith("/restore")):
            return httpx.Response(204)
        if request.url.path == "/api/references/export":
            return httpx.Response(200, text="@article{k2026, title={T}}")
        if request.url.path == "/api/artifacts/a1/content":
            return httpx.Response(200, content=b"\x89PNG\r\n")
        return httpx.Response(200, json={"id": "d1", "version": 4})

    with Client("https://wb.test", "tok", transport=httpx.MockTransport(respond)) as client:
        client.documents("p1", kind="doc", include_archived=True, include_content=False, limit=10)
        client.get_document("d1")
        client.create_document("p1", "Plan", kind="doc", content={"type": "doc", "content": []})
        client.update_document("d1", {"type": "doc", "content": []}, title="Plan v2")
        client.rename_document("d1", "Plan v3", version=5)
        client.archive_document("d1", True, version=6)
        client.document_versions("d1")
        restored = client.restore_document("d1", 1, version=7)
        assert restored == {"id": "d1", "version": 4}
        from uuid import UUID
        client.get_document(UUID("11111111-1111-1111-1111-111111111111"))
        client.delete_document("d1")
        client.document_comments("d1", include_resolved=False)
        client.create_comment("d1", "Looks good")
        client.update_comment("d1", "c1", version=1, resolved=True)
        client.delete_comment("d1", "c1", version=2)

        client.references("p1")
        client.get_reference("ref1")
        client.create_reference("p1", "Paper", authors="A", year=2026, doi="10.1000/x")
        client.update_reference("ref1", notes="Important", reading_status="read")
        client.delete_reference("ref1", version=4)
        bib = client.export_references("p1", "bibtex", ids=["ref1"])
        assert bib == "@article{k2026, title={T}}"

        client.trash("p1")
        client.restore_trash("task", "t1", deleted_at="2026-12-07T00:00:00Z")
        client.purge_trash("task", "t1", deleted_at="2026-12-07T00:00:00Z")
        client.pins("p1", include_details=True)
        client.artifacts("p1", run_id="r1")
        raw = client.download_artifact("a1")
        assert raw == b"\x89PNG\r\n"

    assert ("PATCH", "/api/documents/d1", {}, {"version": 5, "title": "Plan v3"}) in calls
    assert ("PATCH", "/api/documents/d1/archive", {}, {"version": 6, "archived": True}) in calls
    assert ("POST", "/api/documents/d1/restore", {}, {"version": 7, "source_version": 1}) in calls
    assert ("DELETE", "/api/documents/d1", {"version": "4"}, None) in calls
    assert ("POST", "/api/documents/d1/comments", {}, {"body": "Looks good", "document_version": 4}) in calls
    assert ("PATCH", "/api/documents/d1/comments/c1", {}, {"version": 1, "resolved": True}) in calls
    assert ("PUT", "/api/references/ref1", {}, {"version": 4, "notes": "Important", "reading_status": "read"}) in calls
    assert ("POST", "/api/trash/task/t1/restore", {}, {"deleted_at": "2026-12-07T00:00:00Z"}) in calls
    assert ("DELETE", "/api/trash/task/t1", {"deleted_at": "2026-12-07T00:00:00Z"}, None) in calls
    assert ("GET", "/api/pins", {"project_id": "p1", "include_details": "true"}, None) in calls
    assert ("GET", "/api/artifacts", {"project_id": "p1", "run_id": "r1"}, None) in calls
