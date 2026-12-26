import sqlite3

from fastapi.testclient import TestClient
import pytest

from workbench.app import create_app

HEADERS = {"Authorization": "Bearer test-secret"}


@pytest.fixture
def workspace(tmp_path):
    app = create_app(tmp_path, "test-secret")
    with TestClient(app, headers=HEADERS) as admin:
        project = posted(admin, "/api/projects", {"name": "Generic Metering Study", "budget_usd": 200})
        yield admin, app, project["id"], tmp_path


def posted(client, path, payload):
    response = client.post(path, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def test_legacy_create_task_and_heartbeat_remain_backward_compatible(workspace):
    admin, _, project_id, _ = workspace
    task = posted(admin, "/api/tasks", {
        "project_id": project_id,
        "title": "Legacy task",
        "budget_usd": 25.0,
    })
    assert task["budget_usd"] == 25.0
    assert task["budget_breakdown"] is None
    assert task["agent_instructions"] == ""

    run = posted(admin, "/api/runs", {
        "project_id": project_id,
        "task_id": task["id"],
        "name": "Legacy run",
        "total": 10,
    })
    assert run["usage_breakdown"] is None
    assert run["reported_cost_usd"] == 0.0
    assert run["estimated_cost_usd"] == 0.0
    assert run["unpriced_usage_items"] == 0

    hb = posted(admin, f"/api/runs/{run['id']}/heartbeat", {
        "stage": "eval",
        "completed": 5,
        "cost_usd": 1.5,
        "input_tokens": 1000,
        "output_tokens": 200,
    })
    assert hb["cost_usd"] == 1.5
    assert hb["cost_reported"] is True
    assert hb["input_tokens"] == 1000
    assert hb["output_tokens"] == 200
    assert hb["usage_breakdown"] is None
    assert hb["reported_cost_usd"] == pytest.approx(1.5)
    assert hb["estimated_cost_usd"] == 0.0
    assert hb["unpriced_usage_items"] == 0


def test_task_budget_breakdown_freeform_limits_auto_sum_and_validation(workspace):
    admin, _, project_id, _ = workspace
    breakdown = [
        {
            "component": "execution",
            "resource": "deepseek-flash",
            "limits": {"input_tokens": 900_000_000, "output_tokens": 100_000_000},
            "budget_usd": 55.0,
        },
        {
            "component": "online_monitor",
            "resource": "typesafe/jev-latest",
            "limits": {"calls": 30_000},
            "budget_usd": 45.0,
        },
    ]
    # Omitted budget_usd auto-sums breakdown items
    t1 = posted(admin, "/api/tasks", {
        "project_id": project_id,
        "title": "Auto-summed task",
        "budget_breakdown": breakdown,
    })
    assert t1["budget_usd"] == pytest.approx(100.0)
    assert t1["budget_breakdown"][0]["limits"] == {"input_tokens": 900_000_000.0, "output_tokens": 100_000_000.0}

    # Explicit budget_usd=None on create still auto-sums
    t2 = posted(admin, "/api/tasks", {
        "project_id": project_id,
        "title": "Null-default task",
        "budget_usd": None,
        "budget_breakdown": breakdown,
    })
    assert t2["budget_usd"] == pytest.approx(100.0)

    # Explicit budget_usd override is preserved even when PATCHing breakdown without budget_usd
    t3 = posted(admin, "/api/tasks", {
        "project_id": project_id,
        "title": "Explicit override",
        "budget_usd": 120.0,
        "budget_breakdown": breakdown,
    })
    assert t3["budget_usd"] == pytest.approx(120.0)
    patched_override = admin.patch(f"/api/tasks/{t3['id']}", json={
        "version": t3["version"],
        "budget_breakdown": [
            {"component": "execution", "resource": "deepseek-flash", "limits": {"input_tokens": 500_000_000}, "budget_usd": 55.0},
            {"component": "online_monitor", "resource": "typesafe/jev-latest", "limits": {"calls": 30_000}, "budget_usd": 45.0},
        ],
    })
    assert patched_override.status_code == 200
    assert patched_override.json()["budget_usd"] == pytest.approx(120.0)

    # Breakdown without any budget_usd leaves task budget_usd as None
    t4 = posted(admin, "/api/tasks", {
        "project_id": project_id,
        "title": "GPU-only budget",
        "budget_breakdown": [
            {"component": "train", "resource": "a100-gpu", "limits": {"gpu_hour": 8.0}},
        ],
    })
    assert t4["budget_usd"] is None
    assert t4["budget_breakdown"][0]["limits"] == {"gpu_hour": 8.0}

    # PATCH budget_breakdown on auto-summed task updates budget_usd and due_at in place
    patched = admin.patch(f"/api/tasks/{t1['id']}", json={
        "version": t1["version"],
        "due_at": "2027-01-15T08:00:00Z",
        "budget_breakdown": [
            {"component": "execution", "resource": "deepseek-flash", "budget_usd": 30.0},
            {"component": "judge", "resource": "gpt-6-luna", "budget_usd": 15.5},
        ],
    })
    assert patched.status_code == 200, patched.text
    updated = patched.json()
    assert updated["budget_usd"] == pytest.approx(45.5)
    assert updated["due_at"].startswith("2027-01-15T08:00:00")

    # Validation errors
    for invalid in [
        [
            {"component": "exec", "resource": "m1", "budget_usd": 10},
            {"component": "exec", "resource": "m1", "budget_usd": 20},
        ],
        [{"component": "  ", "resource": "m1", "budget_usd": 10}],
        [{"component": "exec", "resource": "", "budget_usd": 10}],
        [{"component": "exec", "resource": "m1", "budget_usd": -1}],
        [{"component": "exec", "resource": "m1", "limits": {"gpu_hour": -0.5}}],
        [{"component": "exec", "resource": "m1", "limits": {"   ": 1.0}}],
    ]:
        resp = admin.post("/api/tasks", json={
            "project_id": project_id, "title": "Bad", "budget_breakdown": invalid,
        })
        assert resp.status_code == 422, (invalid, resp.text)


def test_pricing_replacement_checks_the_snapshot_including_an_empty_table(workspace):
    admin, _, project_id, _ = workspace
    path = f"/api/projects/{project_id}/pricing"
    first = {"resource": "gpu", "rates": [{"metric": "hours", "usd_per_unit": 2}]}
    second = {"resource": "storage", "rates": [{"metric": "gb", "usd_per_unit": 1}]}
    created = admin.put(path, json={"items": [first], "expected_items": []})
    assert created.status_code == 200, created.text
    assert admin.put(path, json={"items": [second], "expected_items": []}).status_code == 409
    updated = admin.put(path, json={"items": [first, second], "expected_items": created.json()})
    assert updated.status_code == 200, updated.text
    assert admin.put(path, json={"items": [], "expected_items": created.json()}).status_code == 409
    assert admin.get(path).json() == updated.json()


def test_project_pricing_freeform_rates_permissions_and_isolation(workspace):
    admin, app, project_id, _ = workspace
    other = posted(admin, "/api/projects", {"name": "Other Project"})
    assert admin.get(f"/api/projects/{project_id}/pricing").json() == []

    items = [
        {
            "resource": "gpt-6-luna",
            "rates": [
                {"metric": "uncached_input_tokens", "unit_size": 1_000_000, "usd_per_unit": 0.10},
                {"metric": "cached_input_tokens", "unit_size": 1_000_000, "usd_per_unit": 0.01},
                {"metric": "output_tokens", "unit_size": 1_000_000, "usd_per_unit": 0.50},
            ],
        },
        {
            "resource": "a100-gpu",
            "rates": [{"metric": "gpu_hour", "unit_size": 1, "usd_per_unit": 2.40}],
        },
        {
            "resource": "local-free-model",
            "rates": [{"metric": "tokens", "unit_size": 1_000_000, "usd_per_unit": 0.0}],
        },
    ]
    put_resp = admin.put(f"/api/projects/{project_id}/pricing", json={"items": items})
    assert put_resp.status_code == 200, put_resp.text
    saved = put_resp.json()
    assert [row["resource"] for row in saved] == ["a100-gpu", "gpt-6-luna", "local-free-model"]

    # Round-trip GET -> PUT bare list works cleanly
    fetched = admin.get(f"/api/projects/{project_id}/pricing").json()
    assert fetched == saved
    bare_put = admin.put(f"/api/projects/{project_id}/pricing", json=fetched)
    assert bare_put.status_code == 200 and bare_put.json() == saved

    # Validation errors
    for bad in [
        {"items": [{"resource": "m1", "rates": []}]},
        {"items": [{"resource": "m1", "rates": [{"metric": "x", "usd_per_unit": 1}, {"metric": "x", "usd_per_unit": 2}]}]},
        {"items": [{"resource": "m1", "rates": [{"metric": "x", "unit_size": 0, "usd_per_unit": 1}]}]},
        {"items": [{"resource": "m1", "rates": [{"metric": "x", "unit_size": 1, "usd_per_unit": -0.1}]}]},
        {"items": [
            {"resource": "m1", "rates": [{"metric": "x", "usd_per_unit": 1}]},
            {"resource": "m1", "rates": [{"metric": "y", "usd_per_unit": 1}]},
        ]},
    ]:
        assert admin.put(f"/api/projects/{project_id}/pricing", json=bad).status_code == 422

    # Member role permissions
    for role in ("editor", "runner", "viewer"):
        invite = posted(admin, f"/api/projects/{project_id}/invites", {"role": role})
        with TestClient(app) as member:
            posted(member, "/api/auth/accept-invite", {
                "invite_token": invite["invite_token"],
                "username": f"pricing-{role}",
                "display_name": role,
                "password": "pricing-test-password",
            })
            assert member.get(f"/api/projects/{project_id}/pricing").status_code == 200
            expected = 200 if role == "editor" else 403
            assert member.put(f"/api/projects/{project_id}/pricing", json={"items": fetched}).status_code == expected
            assert member.get(f"/api/projects/{other['id']}/pricing").status_code == 404
            assert member.put(f"/api/projects/{other['id']}/pricing", json={"items": []}).status_code == 404

    # Token permissions & cross-project isolation
    for perms in (["read"], ["read", "tasks:write"], ["tasks:write"], ["read", "runs:write"]):
        tok = posted(admin, f"/api/projects/{project_id}/tokens", {"name": f"tok-{perms}", "permissions": perms})
        with TestClient(app, headers={"Authorization": f"Bearer {tok['token']}"}) as tc:
            assert tc.get(f"/api/projects/{project_id}/pricing").status_code == (200 if "read" in perms else 403)
            assert tc.put(f"/api/projects/{project_id}/pricing", json={"items": fetched}).status_code == (
                200 if "tasks:write" in perms else 403
            )
            assert tc.get(f"/api/projects/{other['id']}/pricing").status_code == 404


def test_run_usage_breakdown_merge_dynamic_pricing_and_monotonicity(workspace):
    admin, _, project_id, _ = workspace
    run = posted(admin, "/api/runs", {"project_id": project_id, "name": "Multi-stage Freeform"})

    # 1. Report breakdown item with cost_usd=None and arbitrary freeform metrics
    hb1 = posted(admin, f"/api/runs/{run['id']}/heartbeat", {
        "usage_breakdown": [
            {
                "component": "judge",
                "resource": "gpt-6-luna",
                "metrics": {
                    "calls": 596,
                    "uncached_input_tokens": 8_000_000,
                    "cached_input_tokens": 4_000_000,
                    "output_tokens": 1_100_000,
                },
                "cost_usd": None,
                "cost_source": "reported",
            },
        ],
    })
    assert hb1["cost_usd"] == 0.0
    assert hb1["cost_reported"] is False
    assert hb1["reported_cost_usd"] == 0.0
    assert hb1["estimated_cost_usd"] == 0.0
    assert hb1["unpriced_usage_items"] == 1
    judge_item = hb1["usage_breakdown"][0]
    assert judge_item["cost_usd"] is None
    assert judge_item["estimated_cost_usd"] is None
    assert judge_item["resolved_cost_source"] == "unpriced"

    # 2. Configure project pricing -> dynamically estimates without overwriting null
    assert admin.put(f"/api/projects/{project_id}/pricing", json={"items": [
        {
            "resource": "gpt-6-luna",
            "rates": [
                {"metric": "uncached_input_tokens", "unit_size": 1_000_000, "usd_per_unit": 0.10},
                {"metric": "cached_input_tokens", "unit_size": 1_000_000, "usd_per_unit": 0.01},
                {"metric": "output_tokens", "unit_size": 1_000_000, "usd_per_unit": 0.50},
            ],
        },
        {
            "resource": "a100-gpu",
            "rates": [{"metric": "gpu_hour", "unit_size": 1, "usd_per_unit": 2.40}],
        },
    ]}).status_code == 200

    # Expected: 8*0.10 + 4*0.01 + 1.1*0.50 = 1.39 (calls is telemetry, billed_metrics lists the 3 matched metrics)
    r_est = admin.get(f"/api/runs/{run['id']}").json()
    assert r_est["estimated_cost_usd"] == pytest.approx(1.39)
    assert r_est["unpriced_usage_items"] == 0
    assert r_est["usage_breakdown"][0]["cost_usd"] is None
    assert r_est["usage_breakdown"][0]["resolved_cost_source"] == "estimated"
    assert r_est["usage_breakdown"][0]["billed_metrics"] == [
        "cached_input_tokens", "output_tokens", "uncached_input_tokens",
    ]

    # 3. Updating pricing immediately recalculates existing run
    assert admin.put(f"/api/projects/{project_id}/pricing", json={"items": [
        {
            "resource": "gpt-6-luna",
            "rates": [
                {"metric": "uncached_input_tokens", "unit_size": 1_000_000, "usd_per_unit": 0.20},
                {"metric": "cached_input_tokens", "unit_size": 1_000_000, "usd_per_unit": 0.02},
                {"metric": "output_tokens", "unit_size": 1_000_000, "usd_per_unit": 1.00},
            ],
        },
        {
            "resource": "a100-gpu",
            "rates": [{"metric": "gpu_hour", "unit_size": 1, "usd_per_unit": 2.40}],
        },
    ]}).status_code == 200
    assert admin.get(f"/api/runs/{run['id']}").json()["estimated_cost_usd"] == pytest.approx(2.78)

    # Restore rates
    assert admin.put(f"/api/projects/{project_id}/pricing", json={"items": [
        {
            "resource": "gpt-6-luna",
            "rates": [
                {"metric": "uncached_input_tokens", "unit_size": 1_000_000, "usd_per_unit": 0.10},
                {"metric": "cached_input_tokens", "unit_size": 1_000_000, "usd_per_unit": 0.01},
                {"metric": "output_tokens", "unit_size": 1_000_000, "usd_per_unit": 0.50},
            ],
        },
        {
            "resource": "a100-gpu",
            "rates": [{"metric": "gpu_hour", "unit_size": 1, "usd_per_unit": 2.40}],
        },
    ]}).status_code == 200

    # 4. Mixed CNY + reported USD + estimated USD + GPU + unpriced metric mismatch
    hb2 = posted(admin, f"/api/runs/{run['id']}/heartbeat", {
        "cost_cny": 70.0,
        "cny_usd_rate": 0.14,
        "usage_breakdown": [
            {
                "component": "execution",
                "resource": "deepseek-flash",
                "metrics": {"calls": 200, "tokens": 11_000_000},
                "cost_usd": 10.0,
            },
            {
                "component": "train",
                "resource": "a100-gpu",
                "metrics": {"gpu_hour": 2.5},
                "cost_usd": None,
            },
            {
                "component": "train_wrong_metric",
                "resource": "a100-gpu",
                "metrics": {"gpu_min": 150},
                "cost_usd": None,
            },
        ],
    })
    assert hb2["cost_usd"] == pytest.approx(10.0)
    assert hb2["reported_cost_usd"] == pytest.approx(10.0)
    assert hb2["estimated_cost_usd"] == pytest.approx(1.39 + 6.0)
    assert hb2["unpriced_usage_items"] == 1
    by_comp = {item["component"]: item for item in hb2["usage_breakdown"]}
    assert by_comp["train"]["estimated_cost_usd"] == pytest.approx(6.0)
    assert by_comp["train_wrong_metric"]["resolved_cost_source"] == "unpriced"

    # 5. Out-of-order stale retry does NOT regress metric counts or reported cost
    hb_stale = posted(admin, f"/api/runs/{run['id']}/heartbeat", {
        "usage_breakdown": [
            {
                "component": "execution",
                "resource": "deepseek-flash",
                "metrics": {"calls": 50, "tokens": 1_000_000},
                "cost_usd": None,
            },
        ],
    })
    exec_item = next(i for i in hb_stale["usage_breakdown"] if i["component"] == "execution")
    assert exec_item["metrics"]["calls"] == 200.0
    assert exec_item["metrics"]["tokens"] == 11_000_000.0
    assert exec_item["cost_usd"] == pytest.approx(10.0)
    assert exec_item["resolved_cost_source"] == "reported"

    # 6. Budget & overview reflect CNY (9.80) + reported USD (10.0) + estimated (7.39) = 27.19
    budget = admin.get("/api/budget", params={"project_id": project_id}).json()
    overview = admin.get(f"/api/projects/{project_id}/overview").json()["budget"]
    for view in (budget, overview):
        assert view["reported_run_cost_usd"] == pytest.approx(19.80)
        assert view["estimated_cost_usd"] == pytest.approx(7.39)
        assert view["spent_usd"] == pytest.approx(27.19)
        assert view["unpriced_usage_items"] == 1
        comps = {row["component"]: row for row in view["component_breakdown"]}
        assert comps["train"]["metrics"] == {"gpu_hour": 2.5}
        assert comps["judge"]["metrics"]["calls"] == 596.0
        resources = {row["resource"]: row for row in view["resource_breakdown"]}
        assert resources["gpt-6-luna"]["has_pricing"] is True
        assert resources["deepseek-flash"]["has_pricing"] is False
    assert sum(row["total_usd"] for row in budget["daily_spend"]) == pytest.approx(budget["spent_usd"])


def test_old_database_migration_adds_breakdown_and_pricing_tables(workspace):
    admin, _, project_id, tmp_path = workspace
    task = posted(admin, "/api/tasks", {"project_id": project_id, "title": "Old task", "budget_usd": 10})
    run = posted(admin, "/api/runs", {"project_id": project_id, "task_id": task["id"], "name": "Old run"})
    posted(admin, f"/api/runs/{run['id']}/heartbeat", {"cost_usd": 2.0, "input_tokens": 500})

    with sqlite3.connect(tmp_path / "workbench.sqlite3") as conn:
        conn.execute("ALTER TABLE tasks DROP COLUMN budget_breakdown")
        conn.execute("ALTER TABLE tasks DROP COLUMN agent_instructions")
        conn.execute("ALTER TABLE runs DROP COLUMN usage_breakdown")
        conn.execute("DROP TABLE project_pricing")

    for _ in range(2):
        with TestClient(create_app(tmp_path, "test-secret"), headers=HEADERS) as restarted:
            t = restarted.get(f"/api/tasks/{task['id']}").json()
            assert t["budget_usd"] == 10 and t["budget_breakdown"] is None and t["agent_instructions"] == ""
            r = restarted.get(f"/api/runs/{run['id']}").json()
            assert r["cost_usd"] == 2.0 and r["usage_breakdown"] is None
            assert restarted.get(f"/api/projects/{project_id}/pricing").json() == []


def test_task_agent_instructions_create_update_search_and_validation(workspace):
    admin, _, project_id, _ = workspace
    instructions = "## 运行命令\npython run_eval.py --seed 42\n## 交付要求\n上报 metrics 和混淆矩阵图。"
    created = posted(admin, "/api/tasks", {
        "project_id": project_id,
        "title": "评测对比实验",
        "description": "面向研究团队的背景说明",
        "agent_instructions": instructions,
    })
    assert created["agent_instructions"] == instructions
    assert admin.patch(f"/api/tasks/{created['id']}", json={
        "version": created["version"],
        "agent_instructions": None,
    }).status_code == 422

    new_instructions = "## 运行命令\npython run_eval.py --seed 99 --judge gpt-6-luna"
    patched = admin.patch(f"/api/tasks/{created['id']}", json={
        "version": created["version"],
        "agent_instructions": new_instructions,
    })
    assert patched.status_code == 200
    assert patched.json()["agent_instructions"] == new_instructions
    assert patched.json()["description"] == "面向研究团队的背景说明"

    found = admin.get("/api/search", params={"project_id": project_id, "q": "gpt-6-luna", "kind": "task"}).json()
    assert [item["id"] for item in found["items"]] == [created["id"]]


def test_overflow_bounds_duplicate_metrics_heartbeat_caps_and_reconciliation(workspace):
    from workbench.costs import estimate_usage_item

    admin, _, project_id, _ = workspace

    # 1. Extreme numbers rejected by schema (preventing float overflow 500s)
    assert admin.put(f"/api/projects/{project_id}/pricing", json={"items": [
        {"resource": "huge", "rates": [{"metric": "x", "unit_size": 1e-20, "usd_per_unit": 1.0}]},
    ]}).status_code == 422
    assert admin.put(f"/api/projects/{project_id}/pricing", json={"items": [
        {"resource": "huge", "rates": [{"metric": "x", "unit_size": 1.0, "usd_per_unit": 1e300}]},
    ]}).status_code == 422

    # Direct defensive check in estimate_usage_item against corrupt DB values
    est, billed = estimate_usage_item(
        {"metrics": {"x": 1e300}},
        {"rates": [{"metric": "x", "unit_size": 1e-20, "usd_per_unit": 1.0}]},
    )
    assert est is None and billed == []
    est2, billed2 = estimate_usage_item(
        {"metrics": {"x": 10.0}},
        {"rates": [{"metric": "x", "unit_size": 0.0, "usd_per_unit": 1.0}]},
    )
    assert est2 is None and billed2 == []

    # 2. Duplicate whitespace-trimmed metric keys rejected
    run_dup = posted(admin, "/api/runs", {"project_id": project_id, "name": "Dup metric run"})
    assert admin.post(f"/api/runs/{run_dup['id']}/heartbeat", json={
        "usage_breakdown": [
            {"component": "c", "resource": "r", "metrics": {" tokens": 10, "tokens ": 20}},
        ],
    }).status_code == 422

    # 3. Cumulative heartbeat cap: >30 distinct metrics on one item and >200 distinct items across heartbeats
    run_cap = posted(admin, "/api/runs", {"project_id": project_id, "name": "Cap run"})
    assert admin.post(f"/api/runs/{run_cap['id']}/heartbeat", json={
        "usage_breakdown": [
            {"component": "c", "resource": "r", "metrics": {f"m{i}": 1 for i in range(25)}},
        ],
    }).status_code == 200
    assert admin.post(f"/api/runs/{run_cap['id']}/heartbeat", json={
        "usage_breakdown": [
            {"component": "c", "resource": "r", "metrics": {f"m{i}": 1 for i in range(25, 35)}},
        ],
    }).status_code == 422
    assert admin.post(f"/api/runs/{run_cap['id']}/heartbeat", json={
        "usage_breakdown": [
            {"component": f"c{i}", "resource": "r", "metrics": {"calls": 1}} for i in range(150)
        ],
    }).status_code == 200
    assert admin.post(f"/api/runs/{run_cap['id']}/heartbeat", json={
        "usage_breakdown": [
            {"component": f"d{i}", "resource": "r", "metrics": {"calls": 1}} for i in range(60)
        ],
    }).status_code == 422

    # 4. Free resource ($0/unit) resolves as estimated=$0.00 (not unpriced), and top-level cost_usd override
    # stays reconciled between summary and component/resource breakdowns
    p2 = posted(admin, "/api/projects", {"name": "Reconcile Study"})["id"]
    assert admin.put(f"/api/projects/{p2}/pricing", json={"items": [
        {"resource": "free-model", "rates": [{"metric": "calls", "unit_size": 1, "usd_per_unit": 0.0}]},
        {"resource": "a100-gpu", "rates": [{"metric": "gpu_hour", "unit_size": 1, "usd_per_unit": 2.4}]},
    ]}).status_code == 200
    r_free = posted(admin, "/api/runs", {"project_id": p2, "name": "Free + GPU running"})
    hb_free = posted(admin, f"/api/runs/{r_free['id']}/heartbeat", {
        "usage_breakdown": [
            {"component": "local", "resource": "free-model", "metrics": {"calls": 100}, "cost_usd": None},
            {"component": "train", "resource": "a100-gpu", "metrics": {"gpu_hour": 2.0}, "cost_usd": None},
        ],
    })
    assert hb_free["estimated_cost_usd"] == pytest.approx(4.8)
    assert hb_free["unpriced_usage_items"] == 0
    free_item = next(i for i in hb_free["usage_breakdown"] if i["resource"] == "free-model")
    assert free_item["resolved_cost_source"] == "estimated"
    assert free_item["estimated_cost_usd"] == 0.0

    # Overview running_runs includes breakdown summary for breakdown runs without bloating payload
    ov = admin.get(f"/api/projects/{p2}/overview").json()
    live_run = next(r for r in ov["running_runs"] if r["id"] == r_free["id"])
    assert live_run["estimated_cost_usd"] == pytest.approx(4.8)
    assert live_run["unpriced_usage_items"] == 0

    # Top-level cost_usd covering entire run reconciles with component/resource breakdown
    p3 = posted(admin, "/api/projects", {"name": "Top-level Override Study"})["id"]
    assert admin.put(f"/api/projects/{p3}/pricing", json={"items": [
        {"resource": "a100-gpu", "rates": [{"metric": "gpu_hour", "unit_size": 1, "usd_per_unit": 2.4}]},
    ]}).status_code == 200
    r_ov = posted(admin, "/api/runs", {"project_id": p3, "name": "Covered run"})
    posted(admin, f"/api/runs/{r_ov['id']}/heartbeat", {
        "cost_usd": 15.0,
        "usage_breakdown": [
            {"component": "train", "resource": "a100-gpu", "metrics": {"gpu_hour": 2.0}, "cost_usd": None},
        ],
    })
    b3 = admin.get("/api/budget", params={"project_id": p3}).json()
    assert b3["reported_run_cost_usd"] == pytest.approx(15.0)
    assert b3["estimated_cost_usd"] == 0.0
    assert b3["unpriced_usage_items"] == 0
    assert b3["component_breakdown"][0]["estimated_cost_usd"] == 0.0
    assert b3["component_breakdown"][0]["unpriced_items"] == 0

    # 5. Clearing budget_breakdown resets auto-summed budget_usd to None, but preserves explicit override
    t_auto = posted(admin, "/api/tasks", {
        "project_id": p3,
        "title": "Auto sum clear",
        "budget_breakdown": [{"component": "a", "resource": "b", "budget_usd": 40.0}],
    })
    assert t_auto["budget_usd"] == pytest.approx(40.0)
    t_cleared = admin.patch(f"/api/tasks/{t_auto['id']}", json={
        "version": t_auto["version"],
        "budget_breakdown": [],
    }).json()
    assert t_cleared["budget_usd"] is None

    t_explicit = posted(admin, "/api/tasks", {
        "project_id": p3,
        "title": "Explicit override clear",
        "budget_usd": 99.0,
        "budget_breakdown": [{"component": "a", "resource": "b", "budget_usd": 40.0}],
    })
    t_kept = admin.patch(f"/api/tasks/{t_explicit['id']}", json={
        "version": t_explicit["version"],
        "budget_breakdown": [],
    }).json()
    assert t_kept["budget_usd"] == pytest.approx(99.0)
