from io import BytesIO
from urllib.parse import unquote

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from workbench import artifacts
from test_workbench import acceptance, client, collaboration, invite, posted, project, run


def upload(client, project_id, name, content, mime="application/octet-stream", run_id=None):
    fields = {"project_id": project_id}
    if run_id is not None:
        fields["run_id"] = run_id
    return client.post("/api/artifacts", data=fields, files={"file": (name, content, mime)})


@pytest.mark.parametrize("name,mime,content", [
    ("results.csv", "text/csv", b'group,value\na,1\n'),
    ("data.json", "application/json", b'{"value": null}'),
    ("report.pdf", "application/pdf", b'%PDF-1.4\nraw report'),
    ("payload.bin", "application/octet-stream", bytes(range(256))),
    ("empty.txt", "text/plain", b""),
    ("page.html", "text/html", b'<script>alert(document.cookie)</script>'),
    ("diagram.svg", "image/svg+xml", b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>'),
    ("script.js", "application/javascript", b'alert(document.cookie)'),
    ("recording.mp4", "video/mp4", b'not verified video'),
])
def test_files_roundtrip_only_as_downloads(client, name, mime, content):
    project_id = project(client)["id"]
    response = upload(client, project_id, name, content, mime)
    assert response.status_code == 200, response.text
    artifact = response.json()
    assert artifact["mime"] == "application/octet-stream"
    assert artifact["name"] == name and artifact["size"] == len(content)
    for url in (artifact["url"], artifact["download_url"]):
        result = client.get(url)
        assert result.status_code == 200 and result.content == content
        assert result.headers["content-type"] == "application/octet-stream"
        assert result.headers["content-disposition"].startswith("attachment;")
        assert result.headers["x-content-type-options"] == "nosniff"
        assert result.headers["cache-control"] == "private, no-store"
    assert client.get("/api/artifacts", params={"project_id": project_id}).json() == [artifact]


@pytest.mark.parametrize("format,name,mime", [
    ("PNG", "chart.png", "image/png"), ("JPEG", "photo.jpg", "image/jpeg"),
    ("PNG", "raw", "application/octet-stream"),
])
def test_valid_images_keep_inline_and_offer_download(client, format, name, mime):
    output = BytesIO()
    Image.new("RGB", (2, 2), "purple").save(output, format)
    response = upload(client, project(client)["id"], name, output.getvalue(), mime)
    assert response.status_code == 200, response.text
    artifact = response.json()
    inline = client.get(artifact["url"])
    assert inline.content == output.getvalue()
    assert inline.headers["content-type"] == artifacts.MIME_TYPES[format]
    assert inline.headers["content-disposition"].startswith("inline;")
    downloaded = client.get(artifact["download_url"])
    assert downloaded.content == output.getvalue()
    assert downloaded.headers["content-disposition"].startswith("attachment;")


@pytest.mark.parametrize("name,mime,content", [
    ("fake.PNG", "application/octet-stream", b"<html />"),
    ("fake.jpg", "text/plain", b"<svg />"),
    ("raw", "image/png", b"<svg />"),
    ("broken.bin", "application/octet-stream", b"\x89PNG\r\n\x1a\ntruncated"),
])
def test_image_claims_and_image_signatures_require_validation(client, tmp_path, name, mime, content):
    project_id = project(client)["id"]
    assert upload(client, project_id, name, content, mime).status_code == 422
    assert client.get("/api/artifacts", params={"project_id": project_id}).json() == []
    assert list((tmp_path / "artifacts").iterdir()) == []


def test_download_filename_is_encoded_and_path_is_removed(client):
    response = upload(client, project(client)["id"], '../目录/实验 "结果".csv', b"value\n1")
    assert response.status_code == 200, response.text
    artifact = response.json()
    assert artifact["name"] == '实验 %22结果%22.csv'
    download = client.get(artifact["download_url"])
    header = download.headers["content-disposition"]
    assert header.startswith("attachment; filename*=utf-8''")
    assert unquote(header.split("''", 1)[1]) == artifact["name"]
    assert "\r" not in header and "\n" not in header


def test_file_uploads_are_immutable(client):
    project_id = project(client)["id"]
    first = upload(client, project_id, "data.csv", b"old").json()
    second = upload(client, project_id, "data.csv", b"new").json()
    assert first["id"] != second["id"]
    assert client.get(first["url"]).content == b"old"
    assert client.get(second["url"]).content == b"new"


def test_file_and_image_size_limits(client, tmp_path, monkeypatch):
    project_id = project(client)["id"]
    monkeypatch.setattr(artifacts, "MAX_BYTES", 32)
    monkeypatch.setattr(artifacts, "MAX_FILE_BYTES", 128)
    assert upload(client, project_id, "data.bin", b"x" * 128).status_code == 200
    assert upload(client, project_id, "data.bin", b"x" * 129).status_code == 413
    output = BytesIO()
    Image.new("RGB", (2, 2), "red").save(output, "PNG")
    assert upload(client, project_id, "image.png", output.getvalue()).status_code == 413
    assert upload(client, project_id, "raw", output.getvalue()).status_code == 413
    assert len(list((tmp_path / "artifacts").iterdir())) == 1


def test_files_preserve_project_scope_run_ownership_and_read_permissions(collaboration):
    admin, application = collaboration
    project_id = project(admin)["id"]
    hidden_id = project(admin, "Hidden")["id"]
    foreign_run = run(admin, hidden_id)
    other_run = run(admin, project_id)
    hidden_artifact = upload(admin, hidden_id, "hidden.txt", b"secret").json()
    shared = upload(admin, project_id, "shared.txt", b"shared").json()
    assert upload(admin, project_id, "mismatch.txt", b"x", run_id=foreign_run["id"]).status_code == 409
    with TestClient(application) as runner, TestClient(application) as viewer:
        posted(runner, "/api/auth/accept-invite", acceptance(invite(admin, project_id, "runner"), "runner"))
        posted(viewer, "/api/auth/accept-invite", acceptance(invite(admin, project_id, "viewer"), "viewer"))
        owned = run(runner, project_id)
        assert upload(runner, project_id, "owned.bin", b"x", run_id=owned["id"]).status_code == 200
        assert upload(runner, project_id, "other.bin", b"x", run_id=other_run["id"]).status_code == 403
        assert upload(runner, project_id, "project.bin", b"x").status_code == 403
        assert upload(runner, project_id, "foreign.bin", b"x", run_id=foreign_run["id"]).status_code == 404
        assert upload(viewer, project_id, "blocked.bin", b"x", run_id=owned["id"]).status_code == 403
        for reader in (runner, viewer):
            assert reader.get(shared["download_url"]).content == b"shared"
            assert reader.get(hidden_artifact["url"]).status_code == 404
            assert reader.get(hidden_artifact["download_url"]).status_code == 404
            assert reader.get("/api/artifacts", params={"project_id": hidden_id}).status_code == 404
            assert all(item["project_id"] == project_id for item in reader.get("/api/artifacts").json())
    with TestClient(application) as anonymous:
        assert anonymous.get(shared["download_url"]).status_code == 401


def test_file_larger_than_old_image_limit_uses_expanded_request_limit(client):
    content = b"x" * (21 * 1024 * 1024)
    response = upload(client, project(client)["id"], "dataset.bin", content)
    assert response.status_code == 200, response.text
    artifact = response.json()
    assert artifact["size"] == len(content)
    assert client.get(artifact["download_url"]).content == content


def test_token_files_require_write_permission_and_run_ownership(collaboration):
    admin, application = collaboration
    project_id = project(admin)["id"]
    initial = run(admin, project_id)
    api = f"/api/projects/{project_id}/tokens"
    token = posted(admin, api, {"name": "Writer", "permissions": ["read", "runs:write", "artifacts:write"]})
    with TestClient(application, headers={"Authorization": f"Bearer {token['token']}"}) as credential:
        owned = run(credential, project_id)
        assert upload(credential, project_id, "data.bin", b"x", run_id=initial["id"]).status_code == 403
        response = upload(credential, project_id, "data.bin", b"x", run_id=owned["id"])
        assert response.status_code == 200, response.text
        assert credential.get(response.json()["download_url"]).content == b"x"
        admin.delete(f"{api}/{token['id']}")
        assert credential.get(response.json()["download_url"]).status_code == 401
    reader = posted(admin, api, {"name": "Reader", "permissions": ["read"]})
    with TestClient(application, headers={"Authorization": f"Bearer {reader['token']}"}) as credential:
        assert upload(credential, project_id, "data.bin", b"x").status_code == 403
