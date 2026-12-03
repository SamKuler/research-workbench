from concurrent.futures import ThreadPoolExecutor
import sqlite3

from fastapi.testclient import TestClient
import pytest

from workbench.app import create_app

HEADERS = {"Authorization": "Bearer test-secret"}


@pytest.fixture
def workspace(tmp_path):
    app = create_app(tmp_path, "test-secret")
    with TestClient(app, headers=HEADERS) as admin:
        project = posted(admin, "/api/projects", {"name": "Research", "budget_usd": 10})
        yield admin, app, project["id"]


def posted(client, path, payload):
    response = client.post(path, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def expense(client, project_id, **fields):
    return posted(client, "/api/expenses", {
        "project_id": project_id, "title": "GPU rental", "amount_usd": 3,
        "date": "2026-12-02", "category": "compute", **fields,
    })


def budget(client, project_id):
    response = client.get("/api/budget", params={"project_id": project_id})
    assert response.status_code == 200, response.text
    return response.json()


def test_totals_include_reruns_unassigned_runs_and_expenses(workspace, tmp_path):
    admin, _, project_id = workspace
    task = posted(admin, "/api/tasks", {"project_id": project_id, "title": "Task", "budget_usd": 12})
    free = posted(admin, "/api/tasks", {"project_id": project_id, "title": "Free", "budget_usd": 0})
    posted(admin, "/api/tasks", {"project_id": project_id, "title": "Unplanned"})
    first = posted(admin, "/api/runs", {"project_id": project_id, "task_id": task["id"], "name": "First"})
    assert first["cost_reported"] is False
    assert admin.patch(f"/api/runs/{first['id']}", json={"status": "failed", "cost_usd": 4}).json()["cost_reported"] is True
    rerun = posted(admin, "/api/runs", {"project_id": project_id, "parent_run_id": first["id"], "name": "Retry"})
    assert admin.post(f"/api/runs/{rerun['id']}/heartbeat", json={"cost_usd": 6}).status_code == 200
    zero = posted(admin, "/api/runs", {"project_id": project_id, "task_id": free["id"], "name": "Free"})
    assert admin.post(f"/api/runs/{zero['id']}/heartbeat", json={"cost_usd": 0}).json()["cost_reported"] is True
    unknown = posted(admin, "/api/runs", {"project_id": project_id, "name": "Unreported"})
    assert admin.patch(f"/api/runs/{unknown['id']}", json={"status": "completed"}).json()["cost_reported"] is False
    unattached = posted(admin, "/api/runs", {"project_id": project_id, "name": "Standalone"})
    admin.post(f"/api/runs/{unattached['id']}/heartbeat", json={"cost_usd": 2})
    expense(admin, project_id)
    hidden = posted(admin, "/api/projects", {"name": "Other"})
    expense(admin, hidden["id"], amount_usd=100)
    with sqlite3.connect(tmp_path / "workbench.sqlite3") as conn:
        conn.execute("UPDATE runs SET created_at = ?, finished_at = NULL WHERE project_id = ?",
                     ("2026-12-03T02:00:00+08:00", project_id))
        conn.execute("UPDATE runs SET finished_at = ? WHERE id = ?", ("2026-12-03T01:00:00+00:00", first["id"]))
    summary = budget(admin, project_id)
    assert {key: summary[key] for key in (
        "budget_usd", "allocated_usd", "unallocated_usd", "run_cost_usd", "expense_cost_usd",
        "spent_usd", "remaining_usd", "unreported_runs", "task_budgets_set", "task_count",
    )} == dict(budget_usd=10, allocated_usd=12, unallocated_usd=-2, run_cost_usd=12,
               expense_cost_usd=3, spent_usd=15, remaining_usd=-5, unreported_runs=1,
               task_budgets_set=2, task_count=3)
    entry = next(item for item in summary["tasks"] if item["task_id"] == task["id"])
    assert entry == dict(task_id=task["id"], title="Task", budget_usd=12, spent_usd=10, run_count=2, unreported_runs=0, native_costs={"USD": 10, "CNY": 0}, unconverted_items=0)
    assert summary["daily_spend"] == [
        dict(date="2026-12-02", run_cost_usd=8, expense_cost_usd=3, total_usd=11),
        dict(date="2026-12-03", run_cost_usd=4, expense_cost_usd=0, total_usd=4),
    ]
    assert admin.patch(f"/api/projects/{project_id}", json={"budget_usd": None}).status_code == 200
    cleared = budget(admin, project_id)
    assert cleared["remaining_usd"] is None and cleared["unallocated_usd"] is None
    assert cleared["spent_usd"] == 15


def test_empty_budget_and_project_validation(workspace):
    admin, _, project_id = workspace
    summary = budget(admin, project_id)
    assert summary["remaining_usd"] == summary["unallocated_usd"] == 10
    assert summary["tasks"] == summary["expenses"] == summary["daily_spend"] == []
    for value in [-1, "Infinity", "NaN"]:
        assert admin.patch(f"/api/projects/{project_id}", json={"budget_usd": value}).status_code == 422
        assert admin.post("/api/projects", json={"name": "Invalid", "budget_usd": value}).status_code == 422
    unset = posted(admin, "/api/projects", {"name": "Unset"})
    assert unset["budget_usd"] is None
    assert budget(admin, unset["id"])["remaining_usd"] is None


def test_expense_crud_version_conflict_and_persistence(workspace, tmp_path):
    admin, _, project_id = workspace
    item = expense(admin, project_id)
    path = f"/api/expenses/{item['id']}"
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda amount: admin.put(path, json={"version": 1, "amount_usd": amount}), [4, 5]))
    assert sorted(response.status_code for response in responses) == [200, 409]
    saved = next(response.json() for response in responses if response.status_code == 200)
    assert saved["version"] == 2 and saved["title"] == item["title"]
    assert saved["updated_at"] > saved["created_at"]
    assert admin.put(path, json={"amount_usd": 2}).status_code == 422
    assert admin.put(path, json={"version": 2, "project_id": project_id}).status_code == 422
    with TestClient(create_app(tmp_path, "test-secret"), headers=HEADERS) as restarted:
        assert restarted.get("/api/expenses", params={"project_id": project_id}).json() == [saved]
        assert budget(restarted, project_id)["spent_usd"] == saved["amount_usd"]
        assert restarted.delete(path, params={"version": saved["version"]}).status_code == 204
        assert budget(restarted, project_id)["spent_usd"] == 0
        assert restarted.delete(path, params={"version": saved["version"]}).status_code == 404


@pytest.mark.parametrize("fields", [
    {"title": " "}, {"category": "unknown"}, {"amount_usd": -1}, {"amount_usd": "NaN"},
    {"date": "2026-02-30"}, {"date": "2026-1-1"}, {"date": 0}, {"note": None},
])
def test_invalid_expense_preserves_data(workspace, fields):
    admin, _, project_id = workspace
    item = expense(admin, project_id)
    payload = dict(project_id=project_id, title="New", amount_usd=1, date="2026-12-01") | fields
    assert admin.post("/api/expenses", json=payload).status_code == 422
    assert admin.put(f"/api/expenses/{item['id']}", json={"version": 1, **fields}).status_code == 422
    assert admin.get("/api/expenses").json() == [item]


@pytest.mark.parametrize("permissions", [["read"], ["read", "tasks:write"], ["tasks:write"], ["read", "runs:write"]])
def test_token_permissions_and_cross_project_isolation(workspace, permissions):
    admin, app, project_id = workspace
    item = expense(admin, project_id)
    second = posted(admin, "/api/projects", {"name": "Hidden"})
    hidden = expense(admin, second["id"])
    token = posted(admin, f"/api/projects/{project_id}/tokens", {"name": "Budget", "permissions": permissions})
    with TestClient(app, headers={"Authorization": f"Bearer {token['token']}"}) as client:
        readable, writable = "read" in permissions, "tasks:write" in permissions
        assert client.get("/api/budget", params={"project_id": project_id}).status_code == (200 if readable else 403)
        listing = client.get("/api/expenses")
        assert listing.status_code == (200 if readable else 403)
        if readable:
            assert listing.json() == [item]
        assert client.get("/api/budget", params={"project_id": second["id"]}).status_code == 404
        assert client.get("/api/expenses", params={"project_id": second["id"]}).status_code == 404
        assert client.put(f"/api/expenses/{hidden['id']}", json={"version": 1, "amount_usd": 99}).status_code == 404
        assert client.delete(f"/api/expenses/{hidden['id']}", params={"version": 1}).status_code == 404
        assert client.post("/api/expenses", json={"project_id": second["id"], "title": "Leak", "amount_usd": 0, "date": "2026-12-01"}).status_code == 404
        payload = dict(project_id=project_id, title="New", amount_usd=0, date="2026-12-01")
        assert client.post("/api/expenses", json=payload).status_code == (200 if writable else 403)
        assert client.put(f"/api/expenses/{item['id']}", json={"version": 1, "amount_usd": 2}).status_code == (200 if writable else 403)
        assert client.delete(f"/api/expenses/{item['id']}", params={"version": 2}).status_code == (204 if writable else 403)
        assert client.patch(f"/api/projects/{project_id}", json={"budget_usd": 0}).status_code == 403
    assert admin.get("/api/expenses", params={"project_id": second["id"]}).json() == [hidden]


@pytest.mark.parametrize("role", ["owner", "editor", "runner", "viewer"])
def test_member_budget_and_expense_permissions(workspace, role):
    admin, app, project_id = workspace
    item = expense(admin, project_id)
    invite = posted(admin, f"/api/projects/{project_id}/invites", {"role": "editor" if role == "owner" else role})
    with TestClient(app) as member:
        identity = posted(member, "/api/auth/accept-invite", {
            "invite_token": invite["invite_token"], "username": role, "display_name": role,
            "password": "budget-test-password",
        })
        if role == "owner":
            assert admin.patch(f"/api/projects/{project_id}/members/{identity['id']}", json={"role": role}).status_code == 200
        assert budget(member, project_id)["spent_usd"] == 3
        assert member.patch(f"/api/projects/{project_id}", json={"budget_usd": 8}).status_code == (200 if role == "owner" else 403)
        expected = 200 if role in {"owner", "editor"} else 403
        assert member.put(f"/api/expenses/{item['id']}", json={"version": 1, "amount_usd": 1}).status_code == expected
        assert member.delete(f"/api/expenses/{item['id']}", params={"version": 2}).status_code == (204 if expected == 200 else 403)


def test_old_database_migration_recognizes_only_positive_reported_costs(workspace, tmp_path):
    admin, _, project_id = workspace
    positive = posted(admin, "/api/runs", {"project_id": project_id, "name": "Paid"})
    unknown = posted(admin, "/api/runs", {"project_id": project_id, "name": "Unknown"})
    admin.post(f"/api/runs/{positive['id']}/heartbeat", json={"cost_usd": 5})
    with sqlite3.connect(tmp_path / "workbench.sqlite3") as conn:
        conn.execute("ALTER TABLE runs DROP COLUMN cost_reported")
        conn.execute("ALTER TABLE projects DROP COLUMN budget_usd")
        conn.execute("DROP TABLE expenses")
    for _ in range(2):
        with TestClient(create_app(tmp_path, "test-secret"), headers=HEADERS) as restarted:
            assert restarted.get(f"/api/runs/{positive['id']}").json()["cost_reported"] is True
            assert restarted.get(f"/api/runs/{unknown['id']}").json()["cost_reported"] is False
            summary = budget(restarted, project_id)
            assert summary["budget_usd"] is None
            assert summary["spent_usd"] == 5 and summary["unreported_runs"] == 1
            assert summary["expenses"] == []


def test_zero_cost_reporting_publishes_immutable_result_revision(workspace):
    admin, _, project_id = workspace
    run = posted(admin, "/api/runs", {"project_id": project_id, "name": "Zero cost"})
    result_path = f"/api/results/{run['result_id']}"
    initial = admin.get(result_path).json()
    assert initial["source_config"]["cost_reported"] is False
    response = admin.post(f"/api/runs/{run['id']}/heartbeat", json={"cost_usd": 0})
    assert response.status_code == 200 and response.json()["cost_reported"] is True
    latest = admin.get(result_path).json()
    assert latest["revision"] == initial["revision"] + 1
    assert latest["source_config"]["cost_reported"] is True
    assert latest["metrics"]["cost_usd"] == initial["metrics"]["cost_usd"] == 0
    assert admin.get(result_path, params={"revision": initial["revision"]}).json() == initial
    admin.post(f"/api/runs/{run['id']}/heartbeat", json={"cost_usd": 0})
    assert admin.get(result_path).json() == latest



def test_mixed_native_costs_missing_rates_and_partial_totals(workspace):
    admin, _, project_id = workspace
    task = posted(admin, "/api/tasks", {"project_id": project_id, "title": "Mixed"})
    run = posted(admin, "/api/runs", {"project_id": project_id, "task_id": task["id"], "name": "Mixed"})
    path = f"/api/runs/{run['id']}/heartbeat"
    response = admin.post(path, json={"cost_usd": 2, "cost_cny": 20})
    assert response.status_code == 200 and response.json()["cost_reported"] is True
    assert response.json()["cny_usd_rate"] is None
    yuan = posted(admin, "/api/expenses", {"project_id": project_id, "title": "CNY", "amount": 30,
                                         "currency": "CNY", "date": "2026-12-03"})
    assert yuan["amount_usd"] is None
    dollar = posted(admin, "/api/expenses", {"project_id": project_id, "title": "USD", "amount": 3,
                                           "currency": "USD", "date": "2026-12-03"})
    assert dollar["amount_usd"] == 3 and dollar["usd_rate"] == 1
    summary = budget(admin, project_id)
    assert summary["native_costs"] == {"USD": 5, "CNY": 50}
    assert summary["run_cost_usd"] == 2 and summary["expense_cost_usd"] == 3
    assert summary["spent_usd"] == 5 and summary["unconverted_items"] == 2
    assert summary["remaining_usd"] is None
    assert summary["tasks"][0]["native_costs"] == {"USD": 2, "CNY": 20}
    assert summary["tasks"][0]["unconverted_items"] == 1
    assert summary["tasks"][0]["spent_usd"] == 2
    result_path = f"/api/results/{run['result_id']}"
    before = admin.get(result_path).json()
    assert before["metrics"]["cost_usd"] == 2 and before["metrics"]["total_cost_usd"] is None
    assert admin.post(path, json={"cny_usd_rate": 0.15}).status_code == 200
    after = admin.get(result_path).json()
    assert after["metrics"]["total_cost_usd"] == 5
    assert after["source_config"]["cost_cny"] == 20 and after["source_config"]["cny_usd_rate"] == 0.15
    assert after["revision"] == before["revision"] + 1
    assert admin.get(result_path, params={"revision": before["revision"]}).json() == before
    changed = admin.put(f"/api/expenses/{yuan['id']}", json={"version": 1, "usd_rate": 0.15})
    assert changed.status_code == 200 and changed.json()["amount_usd"] == 4.5
    summary = budget(admin, project_id)
    assert summary["native_costs"] == {"USD": 5, "CNY": 50}
    assert summary["spent_usd"] == 12.5 and summary["remaining_usd"] == -2.5
    assert summary["unconverted_items"] == 0
    assert sum(row["total_usd"] for row in summary["daily_spend"]) == 12.5
    assert admin.post(path, json={"cost_cny": 1, "cost_usd": 1}).json()["cost_cny"] == 20
    assert admin.get(result_path).json() == after
    assert admin.post(path, json={"cny_usd_rate": None}).status_code == 200
    assert admin.get(result_path).json()["metrics"]["total_cost_usd"] is None
    assert budget(admin, project_id)["remaining_usd"] is None


def test_cny_zero_is_known_without_rate_and_rate_alone_is_unreported(workspace):
    admin, _, project_id = workspace
    run = posted(admin, "/api/runs", {"project_id": project_id, "name": "Free"})
    path = f"/api/runs/{run['id']}/heartbeat"
    assert admin.post(path, json={"cny_usd_rate": 0.14}).json()["cost_reported"] is False
    assert admin.post(path, json={"cost_cny": 0, "cny_usd_rate": None}).json()["cost_reported"] is True
    item = posted(admin, "/api/expenses", {"project_id": project_id, "title": "Free", "amount": 0,
                                         "currency": "CNY", "date": "2026-12-03"})
    assert item["amount_usd"] == 0 and item["usd_rate"] is None
    summary = budget(admin, project_id)
    assert summary["unconverted_items"] == summary["unreported_runs"] == 0
    assert summary["remaining_usd"] == 10


def test_currency_input_rules_and_currency_switch(workspace):
    admin, _, project_id = workspace
    base = dict(project_id=project_id, title="Cost", date="2026-12-03", amount=5)
    for fields in [dict(amount_usd=5), dict(currency="EUR"), dict(currency="USD", usd_rate=0.1),
                   dict(currency="CNY", usd_rate=0), dict(currency="CNY", usd_rate=-1),
                   dict(currency="CNY", usd_rate="NaN"), dict(amount=None)]:
        assert admin.post("/api/expenses", json=base | fields).status_code == 422
    assert admin.post("/api/expenses", json={"project_id": project_id, "title": "Missing", "date": "2026-12-03"}).status_code == 422
    item = posted(admin, "/api/expenses", base)
    path = f"/api/expenses/{item['id']}"
    changed = admin.put(path, json={"version": 1, "currency": "CNY"}).json()
    assert changed["amount"] == 5 and changed["amount_usd"] is None and changed["usd_rate"] is None
    assert admin.put(path, json={"version": 2, "amount_usd": 3}).status_code == 422
    assert admin.put(path, json={"version": 2, "amount": 3, "amount_usd": 3}).status_code == 422
    assert admin.put(path, json={"version": 2, "usd_rate": 0}).status_code == 422
    restored = admin.put(path, json={"version": 2, "currency": "USD", "amount_usd": 3}).json()
    assert restored["amount"] == restored["amount_usd"] == 3 and restored["usd_rate"] == 1
    run = posted(admin, "/api/runs", {"project_id": project_id, "name": "Invalid"})
    for fields in [dict(cost_cny=-1), dict(cost_cny=None), dict(cny_usd_rate=0), dict(cny_usd_rate="Infinity")]:
        assert admin.post(f"/api/runs/{run['id']}/heartbeat", json=fields).status_code == 422


def test_delete_requires_current_version(workspace):
    admin, _, project_id = workspace
    item = expense(admin, project_id)
    path = f"/api/expenses/{item['id']}"
    assert admin.delete(path).status_code == 422
    assert admin.delete(path, params={"version": 0}).status_code == 422
    saved = admin.put(path, json={"version": 1, "amount_usd": 9}).json()
    assert admin.delete(path, params={"version": 1}).status_code == 409
    assert budget(admin, project_id)["expenses"] == [saved]
    assert admin.delete(path, params={"version": 2}).status_code == 204


def test_old_usd_expenses_and_runs_migrate_without_changing_values(workspace, tmp_path):
    admin, _, project_id = workspace
    item = expense(admin, project_id, amount_usd=7.5)
    run = posted(admin, "/api/runs", {"project_id": project_id, "name": "Legacy USD"})
    admin.post(f"/api/runs/{run['id']}/heartbeat", json={"cost_usd": 2})
    with sqlite3.connect(tmp_path / "workbench.sqlite3") as conn:
        conn.execute("ALTER TABLE runs DROP COLUMN cost_cny")
        conn.execute("ALTER TABLE runs DROP COLUMN cny_usd_rate")
        for column in ("amount", "currency", "usd_rate"):
            conn.execute(f"ALTER TABLE expenses DROP COLUMN {column}")
    for _ in range(2):
        with TestClient(create_app(tmp_path, "test-secret"), headers=HEADERS) as restarted:
            listed = restarted.get("/api/expenses").json()
            assert len(listed) == 1 and listed[0]["id"] == item["id"]
            assert listed[0]["amount"] == listed[0]["amount_usd"] == 7.5
            assert listed[0]["currency"] == "USD" and listed[0]["usd_rate"] == 1
            legacy_run = restarted.get(f"/api/runs/{run['id']}").json()
            assert legacy_run["cost_cny"] == 0 and legacy_run["cny_usd_rate"] is None
            summary = budget(restarted, project_id)
            assert summary["native_costs"] == {"USD": 9.5, "CNY": 0}
            assert summary["spent_usd"] == 9.5 and summary["remaining_usd"] == 0.5



def test_terminal_run_rate_corrections_preserve_costs_times_and_history(workspace):
    admin, app, project_id = workspace
    token = posted(admin, f"/api/projects/{project_id}/tokens", {"name": "Creator", "permissions": ["read", "runs:write"]})
    other = posted(admin, f"/api/projects/{project_id}/tokens", {"name": "Other", "permissions": ["read", "runs:write"]})
    with TestClient(app, headers={"Authorization": f"Bearer {token['token']}"}) as creator:
        run = posted(creator, "/api/runs", {"project_id": project_id, "name": "Final CNY"})
        path = f"/api/runs/{run['id']}"
        ended = creator.patch(path, json={"status": "completed", "cost_usd": 2, "cost_cny": 10}).json()
        result_path = f"/api/results/{run['result_id']}"
        original = creator.get(result_path).json()
        assert original["metrics"]["total_cost_usd"] is None
        corrected = creator.patch(path, json={"cny_usd_rate": 0.15})
        assert corrected.status_code == 200
        assert corrected.json() == ended | {"cny_usd_rate": 0.15}
        current = creator.get(result_path).json()
        assert current["status"] == "final" and current["metrics"]["total_cost_usd"] == 3.5
        assert creator.get(result_path, params={"revision": original["revision"]}).json() == original
        assert creator.patch(path, json={"cny_usd_rate": 0.15}).status_code == 200
        assert creator.get(result_path).json() == current
        assert creator.post(path + "/heartbeat", json={"cny_usd_rate": 0.2}).status_code == 409
        for changes in [{"cost_usd": 3}, {"cost_cny": 11}, {"cny_usd_rate": 0.2, "status": "completed"}, {}]:
            assert creator.patch(path, json=changes).status_code == 409
        for rate in (0, -1, "NaN", "Infinity"):
            assert creator.patch(path, json={"cny_usd_rate": rate}).status_code == 422
        with TestClient(app, headers={"Authorization": f"Bearer {other['token']}"}) as stranger:
            assert stranger.patch(path, json={"cny_usd_rate": 0.2}).status_code == 403
        cleared = creator.patch(path, json={"cny_usd_rate": None})
        assert cleared.status_code == 200 and cleared.json() == ended
        assert creator.get(result_path).json()["metrics"]["total_cost_usd"] is None
        assert creator.get(result_path, params={"revision": current["revision"]}).json() == current
        assert budget(creator, project_id)["unconverted_items"] == 1
