from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from io import BytesIO
import stat

from fastapi.testclient import TestClient
from PIL import Image
import pytest
from sqlalchemy import text

from workbench.app import create_app
from workbench.db import open_database

HEADERS = {"Authorization": "Bearer test-secret"}
RECORDS = [
    {"sample_id": "1", "y_true": True, "y_pred": True, "score": .9,
     "native_score": .8, "weight": .5},
    {"sample_id": "2", "y_true": True, "y_pred": False, "score": .4, "native_score": 2.4},
    {"sample_id": "3", "y_true": False, "y_pred": True, "score": .6},
    {"sample_id": "4", "y_true": False, "y_pred": False, "score": .1},
]


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path, "test-secret"), headers=HEADERS) as connection:
        yield connection


def posted(client, path, body):
    response = client.post(path, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def current_task_version(client, task_id):
    response = client.get(f"/api/tasks/{task_id}")
    assert response.status_code == 200, response.text
    return response.json()["version"]


def project(client, name="Robustness"):
    return posted(client, "/api/projects", {"name": name})


def run(client, project_id, **fields):
    return posted(client, "/api/runs", {"project_id": project_id, "name": "Sample run", **fields})


def test_authentication(tmp_path):
    with TestClient(create_app(tmp_path, "test-secret")) as client:
        assert client.get("/api/health").json() == {"ok": True}
        assert client.get("/api/projects").status_code == 401
        assert client.get("/api/projects", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.post("/api/auth/login", json={"token": "wrong"}).status_code == 401
        login = client.post("/api/auth/login", json={"token": "test-secret"})
        assert login.status_code == 200
        cookie = login.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=strict" in cookie
        assert "test-secret" not in cookie
        identity = client.get("/api/auth/me").json()
        assert identity["ok"] and identity["is_admin"] and identity["username"] == "admin"
        assert client.post("/api/auth/logout").status_code == 200
        assert client.get("/api/auth/me").status_code == 401
        assert client.get("/api/auth/me", headers=HEADERS).status_code == 200


def test_persisted_token_and_data(tmp_path, monkeypatch):
    monkeypatch.delenv("WORKBENCH_TOKEN", raising=False)
    path = tmp_path / "access-token"
    with TestClient(create_app(tmp_path)) as client:
        token = path.read_text()
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert client.post("/api/auth/login", json={"token": token}).status_code == 200
        item = project(client)
    with TestClient(create_app(tmp_path)) as client:
        assert path.read_text() == token
        response = client.get(f"/api/projects/{item['id']}", headers={"Authorization": f"Bearer {token}"})
        assert response.json() == item


def test_tasks_claim_cross_project_and_failure(client):
    first = project(client)
    second = project(client, "Other")
    task = posted(client, "/api/tasks", {
        "project_id": first["id"], "title": "Evaluate", "status": "queued",
        "due_at": "2026-12-03T12:00:00+08:00", "budget_usd": 2,
    })
    claim = f"/api/tasks/{task['id']}/claim"
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: client.post(claim).status_code, range(2)))
    assert sorted(statuses) == [200, 409]
    assert task["due_at"] == "2026-12-03T04:00:00+00:00"
    mismatch = client.post("/api/runs", json={
        "project_id": second["id"], "task_id": task["id"], "name": "Cross project",
    })
    assert mismatch.status_code == 409
    item = run(client, first["id"], task_id=task["id"])
    response = client.patch(f"/api/runs/{item['id']}", json={"status": "failed", "error": "GPU offline"})
    assert response.status_code == 200
    failed = response.json()
    assert failed["error"] == "GPU offline" and failed["finished_at"]
    assert not failed["is_stale"]
    assert client.get(f"/api/tasks?project_id={first['id']}").json()[0]["status"] == "failed"
    result_url = f"/api/results/{item['result_id']}"
    result = client.get(result_url).json()
    assert result["status"] == "final" and result["source_config"]["run_status"] == "failed"
    earlier = client.get(result_url + "?revision=1").json()
    assert earlier["status"] == "provisional" and earlier["source_config"]["run_status"] == "running"
    assert client.post(f"/api/runs/{item['id']}/heartbeat", json={}).status_code == 409


def test_aggregation_idempotence_and_frozen_versions(client):
    item = run(client, project(client)["id"], total=4, config={"seed": 5})
    result_url = f"/api/results/{item['result_id']}"
    records_url = f"/api/runs/{item['id']}/records"
    provisional = client.get(result_url).json()
    assert provisional["metrics"]["f1"] is None and provisional["metrics"]["auroc"] is None
    assert client.get(result_url + "/chart.svg").is_success
    one = posted(client, records_url, {"records": RECORDS[:1]})
    assert one["completed"] == 1
    assert client.get(result_url).json()["metrics"]["auroc"] is None
    four = posted(client, records_url, {"records": RECORDS})
    assert four["completed"] == 4
    snapshot = client.get(result_url).json()
    values = snapshot["metrics"]
    assert [values[key] for key in ("tpr", "fpr", "f1", "balanced_accuracy", "auroc")] == [
        .5, .5, .5, .5, .75,
    ]
    assert values["weighted_fitness"] == .4
    assert values["mean_score"] == 1.6
    assert snapshot["counts"]["weighted_samples"] == 1
    assert snapshot["counts"]["scored_samples"] == 2
    fixed_chart = result_url + f"/chart.svg?revision={snapshot['revision']}"
    svg = client.get(fixed_chart)
    assert svg.headers["content-type"] == "image/svg+xml"
    posted(client, records_url, {"records": RECORDS})
    assert client.get(result_url).json() == snapshot
    posted(client, records_url, {"records": [{**RECORDS[1], "y_pred": True}]})
    latest = client.get(result_url).json()
    assert latest["revision"] == snapshot["revision"] + 1
    assert latest["metrics"]["tpr"] == 1.0
    assert client.get(result_url + f"?revision={snapshot['revision']}").json() == snapshot
    assert client.get(fixed_chart).content == svg.content
    assert client.get(result_url + "/chart.svg").content != svg.content
    invalid = client.post(records_url, json={"records": [
        {"sample_id": "new", "score": .75}, {"sample_id": "invalid", "score": 1.5},
    ]})
    assert invalid.status_code == 422
    assert len(client.get(records_url).json()) == 4


def test_heartbeat_metrics_and_staleness(client, tmp_path):
    item = run(client, project(client)["id"])
    run_url = f"/api/runs/{item['id']}"
    payload = {"completed": 8, "cost_usd": 1.5, "input_tokens": 20, "output_tokens": 7}
    posted(client, run_url + "/heartbeat", payload)
    retry = posted(client, run_url + "/heartbeat", payload)
    assert {key: retry[key] for key in payload} == payload
    assert posted(client, run_url + "/records", {"records": RECORDS})["completed"] == 8
    for value in (0.1, 0.2):
        posted(client, run_url + "/metrics", {"metrics": [{"name": "p", "step": 2, "value": value}]})
    assert client.get(run_url + "/metrics").json() == [{"name": "p", "step": 2, "value": .2}]
    engine = open_database(tmp_path)
    with engine.begin() as conn:
        conn.execute(text("UPDATE runs SET heartbeat_at = :timestamp WHERE id = :id"), {
            "timestamp": (datetime.now(timezone.utc) - timedelta(seconds=121)).isoformat(),
            "id": item["id"],
        })
    engine.dispose()
    stale = client.get(run_url).json()
    assert stale["is_stale"] is True and stale["status"] == "running"


def test_document_version_conflict(client):
    item = posted(client, "/api/documents", {
        "project_id": project(client)["id"], "title": "Draft", "kind": "doc",
    })
    assert item["content"]["type"] == "doc"
    url = f"/api/documents/{item['id']}"
    edited = client.put(url, json={"content": {"type": "doc", "content": []}, "version": item["version"]})
    assert edited.status_code == 200 and edited.json()["version"] == item["version"] + 1
    assert client.put(url, json={"content": {}, "version": item["version"]}).status_code == 409
    assert client.get(url).json() == edited.json()


def test_upload_validation_and_download(client):
    project_id = project(client)["id"]
    output = BytesIO()
    Image.new("RGB", (2, 2), "purple").save(output, "PNG")
    image = output.getvalue()
    fields = {"project_id": project_id}
    response = client.post("/api/artifacts", data=fields, files={"file": ("../chart.png", image, "image/png")})
    assert response.status_code == 200, response.text
    item = response.json()
    assert item["name"] == "chart.png" and item["size"] == len(image)
    download = client.get(item["url"])
    assert download.status_code == 200 and download.content == image
    assert download.headers["content-type"] == "image/png"
    fake = client.post("/api/artifacts", data=fields, files={"file": ("fake.png", b"<svg />", "image/png")})
    assert fake.status_code == 422
    assert client.get("/api/artifacts", params=fields).json() == [item]


def test_nonfinite_input_is_rejected_before_write(client):
    project_id = project(client)["id"]
    headers = {"Content-Type": "application/json"}
    quantities = '{"project_id":"%s","title":"Overflow","budget_usd":1e999}' % project_id
    response = client.post("/api/tasks", content=quantities, headers=headers)
    assert response.status_code == 422 and response.json()["detail"]
    config = '{"project_id":"%s","name":"Overflow","config":{"score":1e999}}' % project_id
    response = client.post("/api/runs", content=config, headers=headers)
    assert response.status_code == 422 and response.json()["detail"]
    assert client.get("/api/runs").json() == []


def test_static_mounts_keep_missing_api_routes_out_of_spa(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in ("web", "slide-editor"):
        static_dir = tmp_path / name / "dist"
        static_dir.mkdir(parents=True)
        (static_dir / "index.html").write_text(f"<title>{name}</title>")
        (static_dir / "style.css").write_text("body { margin: 0 }")
    with TestClient(create_app(tmp_path / "data", "test-secret")) as client:
        deep_link = client.get("/projects/example")
        assert deep_link.content == b"<title>web</title>"
        assert deep_link.headers["cache-control"] == "no-cache"
        assert client.get("/assets/previous-release.js").status_code == 404
        assert client.get("/slide-editor/").content == b"<title>slide-editor</title>"
        assert client.get("/slide-editor/style.css").content == b"body { margin: 0 }"
        assert client.get("/api/missing").status_code == 404
        assert client.post("/api/missing").status_code == 404


@pytest.fixture
def collaboration(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_ADMIN_PASSWORD", "admin-password-for-test")
    application = create_app(tmp_path, "test-secret")
    with TestClient(application, headers=HEADERS) as admin:
        yield admin, application


def invite(admin, project_id, role):
    return posted(admin, f"/api/projects/{project_id}/invites", {"role": role})


def acceptance(invitation, username, password="accounts-test-password"):
    return {
        "invite_token": invitation["invite_token"], "username": username,
        "display_name": username.title(), "password": password,
    }


def test_collaborator_isolation_and_membership_removal(collaboration):
    admin, application = collaboration
    first = project(admin)
    second = project(admin)
    hidden_run = run(admin, second["id"])
    hidden_document = posted(admin, "/api/documents", {
        "project_id": second["id"], "title": "Private draft", "kind": "doc",
    })
    hidden_task = posted(admin, "/api/tasks", {
        "project_id": second["id"], "title": "Private task", "status": "queued",
    })
    visible_document = posted(admin, "/api/documents", {
        "project_id": first["id"], "title": "Open draft", "kind": "doc",
    })
    with TestClient(application) as viewer:
        invitation = invite(admin, first["id"], "viewer")
        response = posted(viewer, "/api/auth/accept-invite", acceptance(invitation, "viewer"))
        assert response["project_id"] == first["id"]
        identity = viewer.get("/api/auth/me").json()
        assert not identity["is_admin"] and identity["id"] == response["id"]
        visible_projects = viewer.get("/api/projects").json()
        assert [item["id"] for item in visible_projects] == [first["id"]]
        assert visible_projects[0]["role"] == "viewer"
        assert viewer.get(f"/api/projects/{first['id']}/members").is_success
        assert viewer.get(f"/api/projects/{first['id']}/invites").status_code == 403
        for path in (
            f"/api/runs/{hidden_run['id']}",
            f"/api/runs/{hidden_run['id']}/records",
            f"/api/runs/{hidden_run['id']}/metrics",
            f"/api/results/{hidden_run['result_id']}",
            f"/api/results/{hidden_run['result_id']}/chart.svg",
            f"/api/documents/{hidden_document['id']}",
            f"/api/tasks?project_id={second['id']}",
        ):
            assert viewer.get(path).status_code == 404, path
        assert viewer.post(f"/api/tasks/{hidden_task['id']}/claim").status_code == 404
        assert viewer.get("/api/runs").json() == []
        assert viewer.get("/api/results").json() == []
        assert viewer.get(f"/api/documents/{visible_document['id']}").is_success
        assert viewer.put(f"/api/documents/{visible_document['id']}",
                          json={"content": {}, "version": 1}).status_code == 403
        assert viewer.post("/api/tasks", json={"project_id": first["id"], "title": "x"}).status_code == 403
        member = f"/api/projects/{first['id']}/members/{identity['id']}"
        assert admin.delete(member).status_code == 204
        assert viewer.get("/api/auth/me").is_success
        assert viewer.get("/api/projects").json() == []
        assert viewer.get(f"/api/documents/{visible_document['id']}").status_code == 404


def test_runner_can_only_write_owned_runs(collaboration):
    admin, application = collaboration
    item = project(admin)
    project_id = item["id"]
    queued = posted(admin, "/api/tasks", {
        "project_id": project_id, "title": "Ready", "status": "queued",
    })
    primary = run(admin, project_id)
    with TestClient(application) as runner:
        posted(runner, "/api/auth/accept-invite", acceptance(invite(admin, project_id, "runner"), "runner"))
        assert runner.post(f"/api/tasks/{queued['id']}/claim").is_success
        assert runner.patch(f"/api/tasks/{queued['id']}", json={"version": current_task_version(runner, queued['id']), "title": "Renamed"}).status_code == 403
        assert runner.get(f"/api/runs/{primary['id']}").is_success
        assert runner.post(f"/api/runs/{primary['id']}/heartbeat", json={}).status_code == 403
        assert runner.post(f"/api/runs/{primary['id']}/records", json={"records": RECORDS}).status_code == 403
        owned = run(runner, project_id, task_id=queued["id"])
        assert runner.post(f"/api/runs/{owned['id']}/heartbeat", json={"completed": 4}).is_success
        assert admin.patch(f"/api/runs/{owned['id']}", json={"status": "completed"}).is_success
        assert runner.get("/api/tasks").json()[0]["status"] == "done"


def test_project_token_permissions_ownership_expiration_and_revocation(collaboration, tmp_path):
    admin, application = collaboration
    project_id = project(admin)["id"]
    hidden_id = project(admin)["id"]
    api = f"/api/projects/{project_id}/tokens"

    def token(permissions, **options):
        return posted(admin, api, {"name": "Experiment SDK", "permissions": permissions, **options})

    initial_run = run(admin, project_id)
    scoped = token(["read", "runs:write", "artifacts:write"])
    with TestClient(application, headers={"Authorization": f"Bearer {scoped['token']}"}) as credential:
        assert credential.get("/api/auth/me").json() == {
            "ok": True, "limited": True, "permissions": scoped["permissions"],
        }
        assert [item["role"] for item in credential.get("/api/projects").json()] == ["token"]
        assert credential.get(f"/api/projects/{hidden_id}").status_code == 404
        assert credential.post("/api/projects", json={"name": "Blocked"}).status_code == 403
        assert credential.get(api).status_code == 403
        assert credential.post("/api/auth/login", json={"token": scoped["token"]}).status_code == 401
        assert not credential.cookies
        assert credential.post(f"/api/runs/{initial_run['id']}/heartbeat", json={}).status_code == 403
        own = run(credential, project_id)
        assert credential.post(f"/api/runs/{own['id']}/records", json={"records": RECORDS}).is_success
        output = BytesIO()
        Image.new("RGB", (2, 2), "purple").save(output, "PNG")
        image = output.getvalue()
        for run_id, status_code in ((initial_run["id"], 403), (own["id"], 200)):
            response = credential.post("/api/artifacts", data={"project_id": project_id, "run_id": run_id},
                                       files={"file": ("my-chart.png", image, "image/png")})
            assert response.status_code == status_code
        metadata = admin.get(api).json()[0]
        assert metadata["last_used_at"] and "token" not in metadata and "secret_hash" not in metadata
        assert admin.delete(f"{api}/{scoped['id']}").status_code == 204
        assert credential.get("/api/projects").status_code == 401
    expiry = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    expires = token(["read"], expires_at=expiry)
    engine = open_database(tmp_path)
    with engine.begin() as conn:
        conn.execute(text("UPDATE api_tokens SET expires_at = :timestamp WHERE id = :id"), {
            "timestamp": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),
            "id": expires["id"],
        })
    engine.dispose()
    with TestClient(application, headers={"Authorization": f"Bearer {expires['token']}"}) as credential:
        assert credential.get("/api/projects").status_code == 401
    writes_only = token(["runs:write"])
    with TestClient(application, headers={"Authorization": f"Bearer {writes_only['token']}"}) as credential:
        assert credential.get("/api/projects").status_code == 403
        assert run(credential, project_id)["status"] == "running"


def test_invite_once_expired_and_existing_account_password(collaboration, tmp_path):
    admin, application = collaboration
    first, second = project(admin), project(admin)
    first_invite = invite(admin, first["id"], "editor")
    path = "/api/auth/accept-invite"
    with TestClient(application) as first_session, TestClient(application) as competing:
        payload = acceptance(first_invite, "editor")
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(lambda client: client.post(path, json=payload).status_code,
                                     (first_session, competing)))
        assert sorted(statuses) == [200, 404]
        second_invite = invite(admin, second["id"], "viewer")
        assert competing.post(path, json=acceptance(second_invite, "editor", "incorrect-password")).status_code == 401
        accepted = posted(competing, path, acceptance(second_invite, "editor"))
        assert accepted["project_id"] == second["id"]
        assert len(competing.get("/api/projects").json()) == 2
    expired = invite(admin, second["id"], "runner")
    engine = open_database(tmp_path)
    with engine.begin() as conn:
        conn.execute(text("UPDATE invites SET expires_at = :timestamp WHERE id = :id"), {
            "timestamp": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),
            "id": expired["id"],
        })
    engine.dispose()
    with TestClient(application) as client:
        assert client.post(path, json=acceptance(expired, "expired")).status_code == 404
        assert client.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 401
        assert client.post("/api/auth/login", json={
            "username": "admin", "password": "admin-password-for-test",
        }).is_success
        assert client.get("/api/auth/me").json()["is_admin"] is True


def test_concurrent_membership_changes_preserve_a_project_owner(collaboration):
    admin, application = collaboration
    project_id = project(admin)["id"]
    members = f"/api/projects/{project_id}/members"
    admin_id = admin.get("/api/auth/me").json()["id"]
    with TestClient(application) as second:
        identity = posted(second, "/api/auth/accept-invite",
                          acceptance(invite(admin, project_id, "editor"), "second"))
        other = identity["id"]
        assert admin.patch(f"{members}/{other}", json={"role": "owner"}).is_success
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(lambda pair: pair[0].delete(f"{members}/{pair[1]}").status_code,
                                     ((admin, admin_id), (second, other))))
        assert sorted(statuses) == [204, 409]
        survivor = (admin, second)[statuses.index(409)]
        removed = (admin, second)[statuses.index(204)]
        assert sum(member["role"] == "owner" for member in survivor.get(members).json()) == 1
        assert removed.get(members).status_code == 404


def test_charts_render_cjk_run_names_without_missing_glyph_warnings(client, recwarn):
    project_id = project(client)["id"]
    item = posted(client, "/api/runs", {"project_id": project_id, "name": "分类结果"})
    assert item["name"] == "分类结果"
    assert client.get(f"/api/results/{item['result_id']}/chart.svg").is_success
    assert not [warning for warning in recwarn if "missing from font" in str(warning.message)]


def test_invite_password_minimum_applies_only_to_new_accounts(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_ADMIN_PASSWORD", "short")
    application = create_app(tmp_path, "test-secret")
    with TestClient(application, headers=HEADERS) as admin, TestClient(application) as owner:
        initial = project(admin)
        first_invite = invite(admin, initial["id"], "editor")
        path = "/api/auth/accept-invite"
        assert owner.post(path, json=acceptance(first_invite, "owner", "short")).status_code == 422
        posted(owner, path, acceptance(first_invite, "owner"))
        other = project(owner)
        admin_invite = invite(owner, other["id"], "viewer")
        with TestClient(application) as joining:
            joined = posted(joining, path, acceptance(admin_invite, "admin", "short"))
            assert joined["project_id"] == other["id"] and joined["is_admin"]


def test_password_concurrency_rejects_without_queueing(collaboration, monkeypatch):
    from threading import Barrier, Event

    from workbench import auth

    admin, _ = collaboration
    started = Barrier(3, timeout=4)
    release = Event()

    def controlled_verification(*_):
        started.wait()
        if not release.wait(timeout=4):
            raise RuntimeError("Password operation was not released")
        return False

    monkeypatch.setattr(auth.passwords, "verify", controlled_verification)

    def login():
        return admin.post("/api/auth/login", json={"username": "admin", "password": "bad"})

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(login) for _ in range(2)]
        try:
            started.wait()
            excess = login()
            assert excess.status_code == 429 and excess.headers["Retry-After"] == "1"
            assert admin.get("/api/projects").is_success
        finally:
            release.set()
        assert [future.result().status_code for future in pending] == [401, 401]


def test_login_rate_limit_is_per_client(collaboration):
    _, application = collaboration
    with TestClient(application, client=("192.0.2.10", 50000)) as limited:
        for _ in range(10):
            assert limited.post("/api/auth/login", json={"token": "bad"}).status_code == 401
        excess = limited.post("/api/auth/login", json={"token": "bad"})
        assert excess.status_code == 429 and int(excess.headers["Retry-After"]) > 0
    with TestClient(application, client=("192.0.2.11", 50000)) as distinct:
        assert distinct.post("/api/auth/login", json={"token": "test-secret"}).is_success


def test_logout_revokes_copied_cookie_without_revoking_other_sessions(collaboration, tmp_path):
    from workbench.auth import COOKIE

    _, application = collaboration
    with TestClient(application) as first, TestClient(application) as second:
        for session in (first, second):
            assert session.post("/api/auth/login", json={"token": "test-secret"}).is_success
        captured = first.cookies.get(COOKIE)
        retained = second.cookies.get(COOKIE)
        assert captured and retained and captured != retained
        assert first.post("/api/auth/logout").is_success
    with TestClient(create_app(tmp_path, "test-secret")) as replay:
        stale = replay.get("/api/auth/me", headers={"Cookie": f"{COOKIE}={captured}"})
        active = replay.get("/api/auth/me", headers={"Cookie": f"{COOKIE}={retained}"})
        assert stale.status_code == 401
        assert active.json()["username"] == "admin"


def test_unauthorized_upload_is_rejected_before_decoding(collaboration, monkeypatch):
    from workbench import artifacts

    admin, application = collaboration
    project_id = project(admin)["id"]
    other_run = run(admin, project_id)

    def unexpected_decode(_):
        pytest.fail("Unauthorized media reached image decoding")

    monkeypatch.setattr(artifacts, "image_mime", unexpected_decode)
    with TestClient(application) as viewer, TestClient(application) as runner:
        posted(viewer, "/api/auth/accept-invite",
               acceptance(invite(admin, project_id, "viewer"), "viewer"))
        posted(runner, "/api/auth/accept-invite",
               acceptance(invite(admin, project_id, "runner"), "runner"))
        for client in (viewer, runner):
            response = client.post(
                "/api/artifacts",
                data={"project_id": project_id, "run_id": other_run["id"]},
                files={"file": ("invalid.png", b"bad")},
            )
            assert response.status_code == 403
