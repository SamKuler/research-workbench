from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, UnidentifiedImageError
from sqlalchemy import select

from . import db
from .notifications import run_changed
from .access import Principal, authorize, authorize_run, scope

MAX_BYTES = 20 * 1024 * 1024
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_PIXELS = 32_000_000
MIME_TYPES = {"PNG": "image/png", "JPEG": "image/jpeg"}


def image_mime(path: Path):
    try:
        with Image.open(path, formats=list(MIME_TYPES)) as image:
            if image.width < 1 or image.height < 1 or image.width * image.height > MAX_PIXELS:
                raise HTTPException(422, "Image dimensions exceed the supported pixel limit")
            mime = MIME_TYPES[image.format]
            image.verify()
        with Image.open(path, formats=list(MIME_TYPES)) as image:
            image.load()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError, ValueError):
        raise HTTPException(422, "Upload must be a valid PNG or JPEG image") from None
    return mime


def artifact_view(artifact):
    url = f"/api/artifacts/{artifact['id']}/content"
    return {**artifact, "url": url, "download_url": f"{url}?download=true"}


def router(engine, directory: Path):
    api = APIRouter()
    artifacts = db.artifacts

    def authorize_upload(conn, actor, project_id, run_id):
        role = authorize(conn, actor, project_id, "artifacts:write")
        db.get(conn, db.projects, project_id)
        upload_role = role
        if role == "token" and actor.token.get("member_user_id"):
            upload_role = conn.scalar(select(db.memberships.c.role).where(
                db.memberships.c.project_id == str(project_id),
                db.memberships.c.user_id == actor.token["member_user_id"],
            ))
        if upload_role == "runner" and run_id is None:
            raise HTTPException(403, "A runner can only upload artifacts for their runs")
        if run_id:
            run = db.get(conn, db.runs, run_id)
            if run["project_id"] != str(project_id):
                authorize(conn, actor, run["project_id"])
                raise HTTPException(409, "Artifact and run must belong to the same project")
            authorize_run(conn, actor, run, "artifacts:write")

    @api.post("/artifacts", max_body_size=MAX_FILE_BYTES + 64 * 1024)
    def upload_artifact(
        project_id: Annotated[UUID, Form()],
        file: UploadFile,
        actor: Principal,
        run_id: Annotated[UUID | None, Form()] = None,
    ):
        with engine.connect() as conn:
            authorize_upload(conn, actor, project_id, run_id)
        name = (file.filename or "file").replace("\\", "/").rsplit("/", 1)[-1]
        name = "".join(character for character in name if ord(character) >= 32 and ord(character) != 127) or "file"
        claims_image = (
            Path(name).suffix.lower() in {".png", ".jpg", ".jpeg", ".jpe", ".jfif"}
            or (file.content_type or "").split(";", 1)[0].strip().lower() in MIME_TYPES.values()
        )
        max_bytes = MAX_BYTES if claims_image else MAX_FILE_BYTES
        if file.size is not None and file.size > max_bytes:
            raise HTTPException(413, f"Artifact exceeds {max_bytes // (1024 * 1024)} MiB")
        artifact_id = db.new_id()
        target = directory / artifact_id
        source = None
        try:
            with NamedTemporaryFile(dir=directory, delete=False) as temporary:
                source = Path(temporary.name)
                size = 0
                while chunk := file.file.read(64 * 1024):
                    size += len(chunk)
                    if size > max_bytes:
                        raise HTTPException(413, f"Artifact exceeds {max_bytes // (1024 * 1024)} MiB")
                    temporary.write(chunk)
            with source.open("rb") as content:
                signature = content.read(8)
            is_image = claims_image or signature.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"))
            if is_image and size > MAX_BYTES:
                raise HTTPException(413, f"Artifact exceeds {MAX_BYTES // (1024 * 1024)} MiB")
            mime = image_mime(source) if is_image else "application/octet-stream"
            with db.write_transaction(engine) as conn:
                authorize_upload(conn, actor, project_id, run_id)
                artifact = db.create(
                    conn, artifacts, id=artifact_id, project_id=str(project_id),
                    run_id=str(run_id) if run_id else None, name=name, mime=mime, size=size,
                )
                if run_id:
                    run = db.update(conn, db.runs, run_id, {"heartbeat_at": db.now()})
                    run_changed(conn, run)
                source.replace(target)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        finally:
            if source is not None:
                source.unlink(missing_ok=True)
        return artifact_view(artifact)

    @api.get("/artifacts")
    def list_artifacts(actor: Principal, project_id: UUID | None = None, run_id: UUID | None = None):
        query = select(artifacts).order_by(artifacts.c.name, artifacts.c.id)
        if run_id is not None:
            query = query.where(artifacts.c.run_id == str(run_id))
        with engine.connect() as conn:
            visible = scope(conn, actor, query, artifacts.c.project_id, project_id)
            return [artifact_view(row) for row in db.fetch(conn, visible)]

    @api.get("/artifacts/{artifact_id}/content")
    def artifact_content(artifact_id: UUID, actor: Principal, download: bool = False):
        with engine.connect() as conn:
            artifact = db.get(conn, artifacts, artifact_id)
            authorize(conn, actor, artifact["project_id"])
        path = directory / artifact["id"]
        if not path.is_file():
            raise HTTPException(404, "Artifact content not found")
        is_image = artifact["mime"] in MIME_TYPES.values()
        return FileResponse(
            path, media_type=artifact["mime"] if is_image else "application/octet-stream",
            filename=artifact["name"],
            content_disposition_type="inline" if is_image and not download else "attachment",
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
        )

    return api
