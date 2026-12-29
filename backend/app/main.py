from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import __version__, db
from .api_notes import router as notes_router
from .api_organize import router as organize_router
from .api_agents import router as agents_router
from .api_data import router as data_router
from .api_images import router as images_router
from .api_realtime import router as realtime_router
from .api_settings import router as settings_router
from .api_v2 import router as v2_router
from .api_voice import router as voice_router
from . import runtime as runtime_mod
from .config import Settings, load_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or load_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        cfg.ensure_dirs()
        conn = db.connect(cfg.db_path)
        db.run_migrations(conn)
        runtime = runtime_mod.build_runtime(conn, data_dir=cfg.data_dir, db_path=cfg.db_path)
        conn.close()
        runtime_mod.apply_runtime(app.state, runtime)
        from . import scheduler

        sched_task = scheduler.start_scheduler(app)
        yield
        sched_task.cancel()
        try:
            await sched_task
        except BaseException:  # noqa: BLE001
            pass

    app = FastAPI(title="Shiyu", version=__version__, lifespan=lifespan)
    app.state.settings = cfg
    app.include_router(notes_router)
    app.include_router(organize_router)
    app.include_router(voice_router)
    app.include_router(agents_router)
    app.include_router(v2_router)
    app.include_router(settings_router)
    app.include_router(realtime_router)
    app.include_router(images_router)
    app.include_router(data_router)

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "version": __version__}

    @app.get("/api/status")
    def status() -> dict:
        return {
            "version": __version__,
            "data_dir": str(cfg.data_dir),
            "db_ready": cfg.db_path.exists(),
            "host": cfg.host,
            "port": cfg.port,
        }

    return app


app = create_app()
