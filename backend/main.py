"""FastAPI app for the sale UI.

Run: uvicorn backend.main:app --host 0.0.0.0 --port 8000
The built frontend (frontend/dist) is served from the same address.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.sessions import SessionMiddleware

from sapo_tool.config import PROJECT_ROOT, Settings, load_settings
from sapo_tool.db import User, make_engine, make_session_factory
from sapo_tool.review import ReviewError
from sapo_tool.sapo_client import SapoError
from sapo_tool.sheets import SheetError
from sapo_tool.tool1_prepare import PrepareError

from . import routes_exclusions, routes_mapping, routes_queue
from .auth import session_secret, verify_password
from .jobs import Busy, Jobs
from .sapo_login import SapoLogin
from .state import AppState, CatalogMissing, Catalogs


class LoginIn(BaseModel):
    username: str
    password: str


def _setup_logging(data_dir: Path) -> None:
    logs = data_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("sapo_tool")
    if not logger.handlers:
        h = logging.FileHandler(logs / "backend.log", encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logger.addHandler(h)
        logger.setLevel(logging.INFO)


def create_app(
    db_path: Path | None = None,
    data_dir: Path | None = None,
    settings: Settings | None = None,
    prepare=None,
    refresh_catalog=None,
    create=None,
    exclusion_sheet=None,
    mapping_sheet=None,
    open_login_window=None,
    rules_path: Path | None = None,
    frontend_dir: Path | None = PROJECT_ROOT / "frontend" / "dist",
) -> FastAPI:
    from sapo_tool.env import load_env

    if db_path is None:
        db_path = load_env().db_path
    data_dir = data_dir or PROJECT_ROOT / "data"
    settings = settings or load_settings()
    if prepare is None:
        from sapo_tool.tool1_prepare import prepare
    if refresh_catalog is None:
        from sapo_tool.catalog import refresh_catalog
    if create is None:
        from sapo_tool.tool2_create import create
    if exclusion_sheet is None:
        from sapo_tool.exclusions import open_sheet

        def exclusion_sheet():
            return open_sheet(settings, load_env().google_service_account_file)
    if mapping_sheet is None:
        from sapo_tool.mapping_sheet import open_sheet as open_mapping_sheet

        def mapping_sheet():
            return open_mapping_sheet(settings, load_env().google_service_account_file)
    if open_login_window is None:
        from sapo_tool.sapo_client import open_login_window as _open

        def open_login_window():
            return _open(settings, load_env().chrome_profile_dir)
    _setup_logging(data_dir)
    sapo_login = SapoLogin(open_login_window)

    app = FastAPI(title="sapo-tool", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.s = AppState(
        settings=settings,
        Session=make_session_factory(make_engine(db_path)),
        data_dir=data_dir,
        catalogs=Catalogs(data_dir, settings),
        jobs=Jobs(user_errors=(PrepareError, SheetError, SapoError, CatalogMissing),
                  guard=sapo_login.guard),
        sapo_login=sapo_login,
        prepare=prepare,
        refresh_catalog=refresh_catalog,
        create=create,
        exclusion_sheet=exclusion_sheet,
        mapping_sheet=mapping_sheet,
        rules_path=rules_path,
    )
    app.add_middleware(
        SessionMiddleware,
        secret_key=session_secret(data_dir),
        session_cookie="sapo_tool_session",
        max_age=14 * 24 * 3600,
        same_site="lax",
    )

    @app.exception_handler(ReviewError)
    @app.exception_handler(CatalogMissing)
    @app.exception_handler(Busy)
    async def _conflict(_request: Request, exc: Exception):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    # --- auth ----------------------------------------------------------------
    @app.post("/api/login")
    def login(body: LoginIn, request: Request):
        with app.state.s.Session() as s:
            u = s.get(User, body.username.strip())
            if u is None or not u.active or not verify_password(body.password, u.password_hash):
                raise HTTPException(401, "Sai tên đăng nhập hoặc mật khẩu.")
            request.session["user"] = u.username
            return {"username": u.username, "role": u.role}

    @app.post("/api/logout")
    def logout(request: Request):
        request.session.clear()
        return {"ok": True}

    @app.post("/api/sapo/login")
    def sapo_login_open(user: User = Depends(routes_queue.current_user)):
        """Open the Sapo login window on the machine running the app."""
        job = app.state.s.jobs.status()
        if job and job["state"] == "running":
            raise HTTPException(409, f"Đang chạy: {job['label']}. Đợi xong rồi đăng nhập lại.")
        try:
            return app.state.s.sapo_login.start()
        except SapoError as exc:
            raise HTTPException(500, str(exc)) from exc

    @app.get("/api/sapo/login")
    def sapo_login_status(user: User = Depends(routes_queue.current_user)):
        return app.state.s.sapo_login.status()

    @app.get("/api/me")
    def me(user: User = Depends(routes_queue.current_user)):
        return {"username": user.username, "role": user.role}

    app.include_router(routes_queue.router)
    app.include_router(routes_mapping.router)
    app.include_router(routes_exclusions.router)

    # --- built frontend (single page app) --------------------------------------
    if frontend_dir is not None and (frontend_dir / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=frontend_dir / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(404)
            file = (frontend_dir / path).resolve()
            if path and file.is_file() and frontend_dir.resolve() in file.parents:
                return FileResponse(file)
            return FileResponse(frontend_dir / "index.html")

    return app


def __getattr__(name: str):
    # `uvicorn backend.main:app` builds the real app lazily, so importing this module
    # (tests) does not need config/settings.yaml.
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
