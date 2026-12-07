from datetime import datetime, timedelta, timezone
from io import BytesIO
import sqlite3

from fastapi.testclient import TestClient

from workbench import db
from test_workbench import acceptance, client, collaboration, invite, posted, project, run


def test_documents_list_can_omit_content_and_paginate(client):
    pid = project(client)["id"]
    huge = {"slides": [{"elements": [{"type": "image", "src": "data:image/png;base64," + ("A" * 80_000)}]}]}
    first = posted(client, "/api/documents", {"project_id": pid, "kind": "doc", "title": "First", "content": huge})
    second = posted(client, "/api/documents", {"project_id": pid, "kind": "deck", "title": "Second", "content": huge})
    third = posted(client, "/api/documents", {"project_id": pid, "kind": "doc", "title": "Third", "content": huge})

    full = client.get("/api/documents", params={"project_id": pid}).json()
    assert [row["id"] for row in full] == [third["id"], second["id"], first["id"]]
    assert full[0]["content"] == huge

    slim_response = client.get("/api/documents", params={"project_id": pid, "include_content": False})
    assert slim_response.status_code == 200
    slim = slim_response.json()
    assert [row["id"] for row in slim] == [third["id"], second["id"], first["id"]]
    assert all("content" not in row for row in slim)
    assert len(slim_response.content) < 2000

    paged = client.get("/api/documents", params={
        "project_id": pid, "include_content": False, "limit": 1, "offset": 1,
    }).json()
    assert [row["id"] for row in paged] == [second["id"]]
    assert "content" not in paged[0]
    assert client.get("/api/documents", params={"project_id": pid, "limit": 0}).status_code == 422
    assert client.get("/api/documents", params={"project_id": pid, "offset": -1}).status_code == 422


def test_project_overview_aggregates_bounded_summaries_without_large_payloads(tmp_path):
    from workbench.app import create_app

    app = create_app(tmp_path, "test-secret")
    with TestClient(app, headers={"Authorization": "Bearer test-secret"}) as admin:
        pid = project(admin, "Main Project")["id"]
        other = project(admin, "Other Project")["id"]
        assert admin.patch(f"/api/projects/{pid}", json={
            "description": "Primary goal",
            "budget_usd": 50,
            "external_links": [{"label": "Repo", "url": "https://example.com/repo"}],
        }).status_code == 200

        huge = {"slides": [{"elements": [{"type": "image", "src": "data:image/png;base64," + ("B" * 60_000)}]}]}
        docs = [posted(admin, "/api/documents", {
            "project_id": pid, "kind": "deck" if i % 2 else "doc", "title": f"Doc {i}", "content": huge,
        }) for i in range(7)]
        assert admin.patch(f"/api/documents/{docs[6]['id']}/archive", json={"archived": True, "version": 1}).status_code == 200
        assert admin.delete(f"/api/documents/{docs[5]['id']}", params={"version": 1}).status_code == 204
        posted(admin, "/api/documents", {"project_id": other, "kind": "doc", "title": "Foreign Doc", "content": huge})

        long_text = "x" * 20_000
        refs = [posted(admin, "/api/references", {
            "project_id": pid, "title": f"Paper {i}", "authors": f"Author {i}", "year": 2020 + i, "notes": long_text,
        }) for i in range(5)]
        assert admin.delete(f"/api/references/{refs[4]['id']}", params={"version": 1}).status_code == 204
        posted(admin, "/api/references", {"project_id": other, "title": "Foreign Paper", "notes": long_text})

        done_task = posted(admin, "/api/tasks", {
            "project_id": pid, "title": "Done task", "status": "done", "budget_usd": 10, "description": long_text,
        })
        deleted_task = posted(admin, "/api/tasks", {
            "project_id": pid, "title": "Deleted task", "status": "todo", "budget_usd": 99,
        })
        assert admin.delete(f"/api/tasks/{deleted_task['id']}", params={"version": deleted_task["version"]}).status_code == 204
        due_late = posted(admin, "/api/tasks", {
            "project_id": pid, "title": "Due late", "status": "todo", "due_at": "2026-12-20T00:00:00Z", "description": long_text,
        })
        due_early = posted(admin, "/api/tasks", {
            "project_id": pid, "title": "Due early", "status": "queued", "due_at": "2026-12-10T00:00:00Z", "budget_usd": 5, "description": long_text,
        })
        undated = [posted(admin, "/api/tasks", {
            "project_id": pid, "title": f"Undated {i}", "status": "todo", "description": long_text,
        }) for i in range(6)]
        posted(admin, "/api/tasks", {"project_id": other, "title": "Foreign Task"})

        active_fresh = run(admin, pid, name="Fresh Run", config={"blob": long_text})
        assert admin.post(f"/api/runs/{active_fresh['id']}/heartbeat", json={
            "stage": "eval", "completed": 3, "cost_usd": 4, "cost_cny": 14, "cny_usd_rate": 0.5,
        }).status_code == 200
        active_stale = run(admin, pid, name="Stale Run", config={"blob": long_text})
        finished = run(admin, pid, name="Finished Run", config={"blob": long_text})
        assert admin.patch(f"/api/runs/{finished['id']}", json={
            "status": "failed", "error": long_text, "cost_cny": 10,
        }).status_code == 200
        run(admin, other, name="Foreign Run")

        posted(admin, "/api/expenses", {
            "project_id": pid, "title": "Compute", "amount": 2, "currency": "USD", "date": "2026-12-01", "note": long_text,
        })
        posted(admin, "/api/expenses", {
            "project_id": other, "title": "Foreign", "amount": 100, "currency": "USD", "date": "2026-12-01",
        })

        stale_ts = (datetime.now(timezone.utc) - timedelta(seconds=300)).isoformat(timespec="microseconds")
        with sqlite3.connect(tmp_path / "workbench.sqlite3") as conn:
            conn.execute("UPDATE runs SET heartbeat_at = ? WHERE id = ?", (stale_ts, active_stale["id"]))

        overview_response = admin.get(f"/api/projects/{pid}/overview")
        assert overview_response.status_code == 200
        assert len(overview_response.content) < 8_000
        data = overview_response.json()

        assert data["project"]["id"] == pid
        assert data["project"]["name"] == "Main Project"
        assert data["project"]["description"] == "Primary goal"
        assert data["project"]["role"] == "owner"
        assert data["project"]["external_links"] == [{"label": "Repo", "url": "https://example.com/repo"}]

        assert [item["id"] for item in data["documents"]] == [docs[i]["id"] for i in (4, 3, 2, 1, 0)]
        assert all("content" not in item for item in data["documents"])

        assert data["task_counts"] == {"total": 9, "done": 1}
        assert [item["id"] for item in data["upcoming_tasks"]] == [
            due_early["id"], due_late["id"], undated[5]["id"], undated[4]["id"], undated[3]["id"], undated[2]["id"],
        ]
        assert all(set(item) == {"id", "title", "status", "due_at"} for item in data["upcoming_tasks"])
        assert done_task["id"] not in [item["id"] for item in data["upcoming_tasks"]]

        assert [item["id"] for item in data["references"]] == [refs[3]["id"], refs[2]["id"], refs[1]["id"]]
        assert all(set(item) == {"id", "title", "authors", "year"} for item in data["references"])

        full_budget = admin.get("/api/budget", params={"project_id": pid}).json()
        for field in (
            "budget_usd", "allocated_usd", "unallocated_usd", "run_cost_usd", "expense_cost_usd",
            "spent_usd", "remaining_usd", "unreported_runs", "unconverted_items", "native_costs",
            "task_budgets_set", "task_count",
        ):
            assert data["budget"][field] == full_budget[field], field
        assert "tasks" not in data["budget"]
        assert "expenses" not in data["budget"]
        assert "daily_spend" not in data["budget"]

        assert [item["id"] for item in data["running_runs"]] == [active_stale["id"], active_fresh["id"]]
        by_id = {item["id"]: item for item in data["running_runs"]}
        assert by_id[active_fresh["id"]]["is_stale"] is False
        assert by_id[active_stale["id"]]["is_stale"] is True
        assert all(set(item) == {
            "id", "name", "status", "stage", "total", "completed",
            "cost_usd", "cost_reported", "cost_cny", "heartbeat_at", "is_stale",
        } for item in data["running_runs"])


def test_project_overview_enforces_membership_and_token_permissions(collaboration):
    admin, application = collaboration
    own = project(admin, "Admin Project")
    with TestClient(application) as owner:
        posted(owner, "/api/auth/accept-invite", acceptance(invite(admin, own["id"], "viewer"), "owner-member"))
        private = project(owner, "Private Project")
        pid = private["id"]
        # Site admin without membership cannot read private project overview
        assert admin.get(f"/api/projects/{pid}/overview").status_code == 404

        with TestClient(application) as viewer:
            posted(viewer, "/api/auth/accept-invite", acceptance(invite(owner, pid, "viewer"), "viewer-member"))
            response = viewer.get(f"/api/projects/{pid}/overview")
            assert response.status_code == 200
            assert response.json()["project"]["role"] == "viewer"

        write_only = posted(owner, f"/api/projects/{pid}/tokens", {
            "name": "Write only", "permissions": ["runs:write"],
        })
        with TestClient(application, headers={"Authorization": f"Bearer {write_only['token']}"}) as agent:
            assert agent.get(f"/api/projects/{pid}/overview").status_code == 403

        read_token = posted(owner, f"/api/projects/{pid}/tokens", {
            "name": "Read token", "permissions": ["read"],
        })
        with TestClient(application, headers={"Authorization": f"Bearer {read_token['token']}"}) as agent:
            response = agent.get(f"/api/projects/{pid}/overview")
            assert response.status_code == 200
            assert response.json()["project"]["role"] == "token"


def test_gzip_compresses_large_json_but_skips_binary_artifacts(client):
    pid = project(client)["id"]
    big_doc = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "research " * 500}]}]}
    created = posted(client, "/api/documents", {"project_id": pid, "kind": "doc", "title": "Long", "content": big_doc})

    compressed = client.get(f"/api/documents/{created['id']}", headers={"Accept-Encoding": "gzip"})
    assert compressed.status_code == 200
    assert compressed.headers.get("content-encoding") == "gzip"
    assert compressed.json()["id"] == created["id"]

    from PIL import Image

    buffer = BytesIO()
    Image.effect_noise((64, 64), 50).save(buffer, format="PNG")
    png_bytes = buffer.getvalue()
    assert len(png_bytes) > 1000
    upload = client.post(
        "/api/artifacts", data={"project_id": pid}, files={"file": ("plot.png", BytesIO(png_bytes), "image/png")},
    )
    assert upload.status_code == 200, upload.text
    artifact = upload.json()
    raw = client.get(f"/api/artifacts/{artifact['id']}/content", headers={"Accept-Encoding": "gzip"})
    assert raw.status_code == 200
    assert raw.headers.get("content-encoding") is None
    assert raw.content == png_bytes

    blob_bytes = b"binary-checkpoint-data-" * 200
    blob_upload = client.post(
        "/api/artifacts", data={"project_id": pid},
        files={"file": ("weights.bin", BytesIO(blob_bytes), "application/octet-stream")},
    )
    assert blob_upload.status_code == 200, blob_upload.text
    blob_raw = client.get(f"/api/artifacts/{blob_upload.json()['id']}/content", headers={"Accept-Encoding": "gzip"})
    assert blob_raw.status_code == 200
    assert blob_raw.headers.get("content-encoding") is None
    assert blob_raw.content == blob_bytes


def test_overview_indexes_exist_and_avoid_temp_sort(tmp_path):
    engine = db.open_database(tmp_path)
    try:
        with engine.connect() as conn:
            assert conn.exec_driver_sql("PRAGMA synchronous").scalar() == 1
            indexes = {row[0] for row in conn.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )}
            assert {
                "ix_documents_project_updated",
                "ix_runs_project_status_created",
                "ix_references_project_updated",
            } <= indexes
            doc_plan = [row[3] for row in conn.exec_driver_sql(
                "EXPLAIN QUERY PLAN SELECT id, title FROM documents "
                "WHERE project_id = 'p' AND deleted_at IS NULL AND archived_at IS NULL "
                "ORDER BY updated_at DESC, id DESC LIMIT 5"
            )]
            assert all("USE TEMP B-TREE FOR ORDER BY" not in step for step in doc_plan), doc_plan
            run_plan = [row[3] for row in conn.exec_driver_sql(
                "EXPLAIN QUERY PLAN SELECT id, name FROM runs "
                "WHERE project_id = 'p' AND status = 'running' "
                "ORDER BY created_at DESC, id DESC"
            )]
            assert all("USE TEMP B-TREE FOR ORDER BY" not in step for step in run_plan), run_plan
            ref_plan = [row[3] for row in conn.exec_driver_sql(
                'EXPLAIN QUERY PLAN SELECT id, title FROM "references" '
                "WHERE project_id = 'p' AND deleted_at IS NULL "
                "ORDER BY updated_at DESC, id ASC LIMIT 3"
            )]
            assert all("USE TEMP B-TREE FOR ORDER BY" not in step for step in ref_plan), ref_plan
    finally:
        engine.dispose()
