from fastapi.testclient import TestClient
from workbench.app import create_app


def test_citation_snapshots_backlinks_and_permissions(tmp_path):
    app = create_app(tmp_path, "test-secret")
    with TestClient(app, headers={"Authorization": "Bearer test-secret"}) as client:
        project = client.post("/api/projects", json={"name": "Citations"}).json()["id"]
        other = client.post("/api/projects", json={"name": "Other"}).json()["id"]
        reference = client.post("/api/references", json={"project_id": project, "title": "Original", "authors": "Author", "year": 2025}).json()
        citation = {"referenceId": reference["id"], "snapshot": {key: reference[key] for key in ("version", "title", "authors", "year", "venue", "doi", "url")}}
        node = {"type": "referenceCitation", "attrs": citation}
        content = {"type": "doc", "content": [{"type": "paragraph", "content": [node, node, {"type": "text", "text": "Legacy citation"}]}]}
        document = client.post("/api/documents", json={"project_id": project, "kind": "doc", "title": "Writing", "content": content}).json()
        deck = client.post("/api/documents", json={"project_id": project, "kind": "deck", "title": "Presentation", "content": {"slides": [{"id": "slide", "elements": [{"type": "text", "reference_citations": [citation]}]}]}}).json()
        # Same opaque ID in another project cannot add a foreign document backlink.
        client.post("/api/documents", json={"project_id": other, "kind": "doc", "title": "Private", "content": content})
        updated = client.put(f"/api/references/{reference['id']}", json={"version": 1, "title": "Revised"})
        assert updated.status_code == 200
        path = f"/api/documents/{document['id']}"
        assert client.get(path).json()["content"] == content
        assert client.get(path + "/bibliography").json() == [citation]
        uses_path = f"/api/references/{reference['id']}/usages"
        usages = client.get(uses_path).json()
        assert {use["document_id"]: use["count"] for use in usages} == {document["id"]: 2, deck["id"]: 1}
        assert all(use["citation_versions"] == [1] for use in usages)
        assert client.patch(path + "/archive", json={"version": 1, "archived": True}).status_code == 200
        assert next(use for use in client.get(uses_path).json() if use["kind"] == "doc")["archived"] is True
        assert client.delete(f"/api/documents/{deck['id']}?version=1").status_code == 204
        assert len(client.get(uses_path).json()) == 1
        for project_id, permissions, expected in [(project, ["read"], 200), (project, ["documents:write"], 403), (other, ["read"], 404)]:
            token = client.post(f"/api/projects/{project_id}/tokens", json={"name": "Reader", "permissions": permissions}).json()["token"]
            with TestClient(app, headers={"Authorization": f"Bearer {token}"}) as reader:
                assert reader.get(uses_path).status_code == expected
                assert reader.get(path + "/bibliography").status_code == expected
        # A plain linked citation carries no invented reference identity.
        legacy = client.post("/api/documents", json={"project_id": project, "kind": "doc", "title": "Legacy", "content": {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Original", "marks": [{"type": "link", "attrs": {"href": "https://example.test/paper"}}]}]}]}}).json()
        assert client.get(f"/api/documents/{legacy['id']}/bibliography").json() == []
