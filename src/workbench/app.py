from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import asyncio
import logging
from math import isfinite
import os
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES

from . import accounts, artifacts, auth, budget, comments, db, documents, experiments, notifications, overview, pins, planning, projects, references, results, runs, search, team, trash
from .access import current_actor
from .settings import data_directory, secure_cookie


class Frontend(StaticFiles):
    async def get_response(self, path: str, scope):
        if path.split("/", 1)[0] in {"api", "slide-editor"}:
            raise HTTPException(404, "Not found")
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404 or path.split("/", 1)[0] in {"assets", "source", "downloads"}:
                raise
            response = await super().get_response("index.html", scope)
        if response.media_type == "text/html":
            response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(data_dir: Path | str | None = None, token: str | None = None) -> FastAPI:
    directory = data_directory(data_dir)
    directory.mkdir(parents=True, exist_ok=True)
    artifact_directory = directory / "artifacts"
    artifact_directory.mkdir(exist_ok=True)
    configured_token = token if token is not None else os.environ.get("WORKBENCH_TOKEN")
    secure = secure_cookie()
    engine = db.open_database(directory)
    admin = auth.bootstrap_admin(engine, directory)
    login_routes, account_routes, authenticate = auth.authentication(
        engine, configured_token or auth.persistent_secret(auth.token_path(directory)), admin, secure,
    )

    async def watch_run_health(stop):
        while not stop.is_set():
            try:
                await asyncio.to_thread(notifications.sweep_stale_runs, engine)
            except Exception:
                logging.getLogger(__name__).exception("Run notification scan failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=30)
            except TimeoutError:
                pass

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        stop = asyncio.Event()
        watcher = asyncio.create_task(watch_run_health(stop))
        try:
            yield
        finally:
            stop.set()
            await watcher
            engine.dispose()

    application = FastAPI(title="Research Workbench", lifespan=lifespan,
                          docs_url=None, redoc_url=None, openapi_url=None)
    application.add_middleware(
        GZipMiddleware,
        minimum_size=1000,
        compresslevel=6,
        exclude_content_types=(*DEFAULT_EXCLUDED_CONTENT_TYPES, "application/octet-stream"),
    )

    application.state.authenticate = authenticate

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        errors = exc.errors()
        if request.url.path.startswith("/api/auth/") or request.url.path == "/api/account/password":
            errors = [{key: value for key, value in error.items() if key not in {"input", "ctx"}} for error in errors]
        detail = jsonable_encoder(
            errors, custom_encoder={float: lambda number: number if isfinite(number) else str(number)},
        )
        return JSONResponse({"detail": detail}, status_code=422)

    @application.get("/api/health")
    def health():
        return {"ok": True}

    application.include_router(login_routes, prefix="/api")
    application.include_router(accounts.public_router(engine), prefix="/api")
    protected_api = APIRouter(prefix="/api", dependencies=[Depends(current_actor)])
    protected_api.include_router(account_routes)
    protected_api.include_router(accounts.router(engine))
    protected_api.include_router(team.router(engine))
    protected_api.include_router(team.skill_router())
    protected_api.include_router(projects.router(engine))
    protected_api.include_router(overview.router(engine))
    protected_api.include_router(trash.router(engine))
    protected_api.include_router(planning.router(engine))
    protected_api.include_router(experiments.router(engine))
    protected_api.include_router(pins.router(engine))
    protected_api.include_router(notifications.router(engine))
    protected_api.include_router(search.router(engine))
    protected_api.include_router(budget.router(engine))
    protected_api.include_router(runs.router(engine))
    protected_api.include_router(results.router(engine, artifact_directory))
    protected_api.include_router(documents.router(engine))
    protected_api.include_router(comments.router(engine))
    protected_api.include_router(references.router(engine))
    protected_api.include_router(artifacts.router(engine, artifact_directory))
    application.include_router(protected_api)

    slide_dist = Path("slide-editor/dist").resolve()
    if (slide_dist / "index.html").is_file():
        application.mount("/slide-editor", StaticFiles(directory=slide_dist, html=True))

    web_dist = Path("web/dist").resolve()
    if (web_dist / "index.html").is_file():
        application.mount("/", Frontend(directory=web_dist))

    return application


app = create_app()
