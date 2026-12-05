from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from workbench import db
from test_collaborator_tokens import workspace, posted, change_role, issue, bearer


def make_task(admin, project, **fields):
    return posted(admin, "/api/tasks", {"project_id": project, "title": "Trial", "status": "queued", **fields})


def test_assignee_eligibility_removed_disabled_and_cross_project(workspace):
    _, engine, admin, project, editors = workspace
    member, member_id = editors[0]
    second, second_id = editors[1]
    task = make_task(admin, project, assignee_user_id=member_id)
    assert task["assignee_name"] == "sample-first"
    eligible = admin.get(f"/api/projects/{project}/assignable-members").json()
    assert member_id in {row["id"] for row in eligible}
    change_role(admin, project, member_id, "viewer")
    assert admin.patch(f"/api/tasks/{task['id']}", json={"version": 1, "assignee_user_id": second_id}).status_code == 200
    assert admin.patch(f"/api/tasks/{task['id']}", json={"version": 2, "assignee_user_id": member_id}).status_code == 409
    assert admin.delete(f"/api/projects/{project}/members/{second_id}").status_code == 204
    assert admin.post("/api/tasks", json={"project_id": project, "title": "Removed", "assignee_user_id": second_id}).status_code == 409
    with engine.begin() as conn:
        conn.execute(db.users.update().where(db.users.c.id == member_id).values(disabled_at=db.now()))
    assert member_id not in {row["id"] for row in admin.get(f"/api/projects/{project}/assignable-members").json()}
    other = posted(admin, "/api/projects", {"name": "Other"})
    assert admin.post("/api/tasks", json={"project_id": other["id"], "title": "Foreign", "assignee_user_id": second_id}).status_code == 409


def test_version_required_noop_and_concurrent_edits(workspace):
    _, _, admin, project, _ = workspace
    task = make_task(admin, project)
    url = f"/api/tasks/{task['id']}"
    assert admin.patch(url, json={"title": "Missing version"}).status_code == 422
    assert admin.delete(url).status_code == 422
    assert admin.patch(url, json={"version": 1, "title": task["title"]}).json()["version"] == 1
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda title: admin.patch(url, json={"version": 1, "title": title}), ["First", "Second"]))
    assert sorted(response.status_code for response in responses) == [200, 409]
    winner = next(response.json() for response in responses if response.status_code == 200)
    assert admin.get(url).json() == winner
    assert admin.delete(url, params={"version": 1}).status_code == 409
    assert admin.delete(url, params={"version": 2}).status_code == 204
    assert admin.get(url).status_code == 404


def test_claim_race_release_transfer_and_runner_ownership(workspace):
    _, _, admin, project, editors = workspace
    first, first_id = editors[0]
    second, second_id = editors[1]
    change_role(admin, project, first_id, "runner")
    change_role(admin, project, second_id, "runner")
    task = make_task(admin, project)
    url = f"/api/tasks/{task['id']}"
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda client: client.post(url + "/claim"), [first, second]))
    assert sorted(response.status_code for response in responses) == [200, 409]
    claimed = next(response.json() for response in responses if response.status_code == 200)
    assert claimed["version"] == 2 and claimed["claimed_at"]
    owner, owner_id = editors[0] if claimed["claimed_by_user_id"] == first_id else editors[1]
    other, other_id = editors[1] if owner_id == first_id else editors[0]
    assert other.post(url + "/release", json={"version": 2}).status_code == 403
    transferred = posted(owner, url + "/transfer", {"version": 2, "assignee_user_id": other_id})
    assert transferred["status"] == "queued" and transferred["claimed_at"] is None
    assert transferred["assignee_user_id"] == other_id and transferred["version"] == 3
    assert owner.post(url + "/claim").status_code == 403
    claimed = posted(other, url + "/claim", {})
    assert claimed["claimed_by_user_id"] == other_id
    released = posted(admin, url + "/release", {"version": claimed["version"]})
    assert released["claimed_at"] is None and released["status"] == "queued"
    assert other.post(url + "/release", json={"version": released["version"]}).status_code == 403


def test_active_runs_block_release_transfer_status_reassignment_and_delete(workspace):
    _, _, admin, project, editors = workspace
    first, first_id = editors[0]
    _, second_id = editors[1]
    task = make_task(admin, project, assignee_user_id=first_id)
    url = f"/api/tasks/{task['id']}"
    claimed = posted(first, url + "/claim", {})
    run = posted(first, "/api/runs", {"project_id": project, "task_id": task["id"], "name": "Active"})
    active = admin.get(url).json()
    assert active["version"] > claimed["version"]
    assert admin.patch(url, json={"version": claimed["version"], "title": "Stale"}).status_code == 409
    assert first.post(url + "/release", json={"version": active["version"]}).status_code == 409
    assert first.post(url + "/transfer", json={"version": active["version"], "assignee_user_id": second_id}).status_code == 409
    assert admin.patch(url, json={"version": active["version"], "assignee_user_id": second_id}).status_code == 409
    assert admin.patch(url, json={"version": active["version"], "status": "done"}).status_code == 409
    assert admin.delete(url, params={"version": active["version"]}).status_code == 409
    assert first.patch(f"/api/runs/{run['id']}", json={"status": "completed"}).status_code == 200
    completed = admin.get(url).json()
    assert completed["status"] == "done" and completed["claimed_at"] is None
    assert completed["version"] > active["version"]


def test_token_claim_identity_exact_ownership_and_member_removal(workspace):
    app, _, admin, project, editors = workspace
    member, member_id = editors[0]
    other, other_id = editors[1]
    token = issue(member, project)
    another_token = issue(member, project)
    other_token = issue(other, project)
    task = make_task(admin, project, assignee_user_id=member_id)
    url = f"/api/tasks/{task['id']}"
    with bearer(app, token) as agent, bearer(app, another_token) as sibling, bearer(app, other_token) as foreign:
        assert foreign.post(url + "/claim").status_code == 403
        claimed = posted(agent, url + "/claim", {})
        assert claimed["claimed_by_token_id"] == token["id"] and claimed["claimed_by_user_id"] is None
        assert claimed["claimant_name"] == token["name"]
        assert claimed["claimed_by_member_user_id"] == member_id
        assert sibling.post(url + "/release", json={"version": claimed["version"]}).status_code == 403
        assert sibling.patch(url, json={"version": claimed["version"], "status": "queued"}).status_code == 403
        assert sibling.patch(url, json={"version": claimed["version"], "assignee_user_id": other_id}).status_code == 403
        assert admin.get(url).json()["claimed_by_token_id"] == token["id"]
        assert foreign.post("/api/runs", json={"project_id": project, "task_id": task["id"], "name": "Foreign"}).status_code == 403
        assert admin.delete(f"/api/projects/{project}/members/{member_id}").status_code == 204
        assert agent.post(url + "/release", json={"version": claimed["version"]}).status_code == 401
        released = posted(admin, url + "/release", {"version": claimed["version"]})
        assert released["claimed_at"] is None


def test_reassigning_claimed_task_requeues_and_clears_claim(workspace):
    _, _, admin, project, editors = workspace
    first, first_id = editors[0]
    _, second_id = editors[1]
    task = make_task(admin, project, assignee_user_id=first_id)
    url = f"/api/tasks/{task['id']}"
    claimed = posted(first, url + "/claim", {})
    updated = admin.patch(url, json={"version": claimed["version"], "assignee_user_id": second_id}).json()
    assert updated["assignee_user_id"] == second_id
    assert updated["status"] == "queued" and updated["claimed_by_user_id"] is None
    assert updated["claimed_at"] is None
