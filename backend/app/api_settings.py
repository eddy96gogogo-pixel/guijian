from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import audio_store, db, local_engine, model_store, probe, runtime as runtime_mod, scheduler
from .capabilities import Capability, ModelConfig, ModelError, ProviderKind
from .openai_compat import OpenAICompatAdapter

router = APIRouter(prefix="/api")


def _conn(request: Request):
    return db.connect(request.app.state.settings.db_path)


def _config_payload(cfg: ModelConfig) -> dict:
    return {
        "capability": cfg.capability.value,
        "kind": cfg.kind.value,
        "base_url": cfg.base_url,
        "model": cfg.model,
        "has_api_key": bool(cfg.api_key),
        "options": cfg.options,
    }


class ModelConfigRequest(BaseModel):
    capability: str
    kind: str
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    options: dict | None = None


class RuntimeSettingsRequest(BaseModel):
    tier: str | None = None
    allow_external: bool | None = None
    monthly_budget: float | None = None


class RouteRequest(BaseModel):
    task_class: str
    route: str


class ProbeRequest(BaseModel):
    capability: str
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None


@router.get("/settings/models")
def list_models(request: Request):
    """所有能力的模型配置 + 运行档位 + 外发开关 + 预算 + 能力档案。"""
    conn = _conn(request)
    try:
        configs = []
        for cap in Capability:
            cfg = model_store.get_model_config(conn, cap)
            if cfg:
                entry = _config_payload(cfg)
            else:
                entry = {"capability": cap.value, "kind": "builtin_local", "base_url": None, "model": None, "has_api_key": False, "options": {}}
            profile = model_store.get_profile(conn, cap)
            entry["profile"] = (
                {
                    "supports_stream": profile.supports_stream,
                    "supports_json": profile.supports_json,
                    "supports_tools": profile.supports_tools,
                    "embedding_dim": profile.embedding_dim,
                    "checked_at": profile.checked_at,
                }
                if profile
                else None
            )
            configs.append(entry)
        runtime = getattr(request.app.state, "runtime", None)
        return {
            "tier": model_store.get_runtime_tier(conn),
            "allow_external": model_store.get_allow_external(conn),
            "monthly_budget": model_store.get_monthly_budget(conn),
            "month_spend": model_store.month_spend(conn),
            "routes": {
                "light": model_store.get_route(conn, "light"),
                "heavy": model_store.get_route(conn, "heavy"),
            },
            "runtime_ready": bool(runtime and runtime.chat_fn),
            "blocking_reason": runtime.blocking_reason if runtime else "未初始化",
            "configs": configs,
        }
    finally:
        conn.close()


@router.put("/settings/models/{capability}")
def put_model_config(request: Request, capability: str, body: ModelConfigRequest):
    if capability not in {c.value for c in Capability}:
        raise HTTPException(status_code=400, detail="invalid capability")
    try:
        kind = ProviderKind(body.kind)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid provider kind")
    if kind != ProviderKind.BUILTIN_LOCAL and not body.base_url:
        raise HTTPException(status_code=400, detail="base_url is required")
    conn = _conn(request)
    try:
        cfg = ModelConfig(
            capability=Capability(capability),
            kind=kind,
            base_url=body.base_url,
            model=body.model,
            api_key=body.api_key,
            options=body.options or {},
        )
        model_store.set_model_config(conn, cfg)
        _refresh_runtime(request, conn)
        return _config_payload(cfg)
    finally:
        conn.close()


@router.get("/settings/runtime")
def get_runtime_settings(request: Request):
    conn = _conn(request)
    try:
        return {
            "tier": model_store.get_runtime_tier(conn),
            "allow_external": model_store.get_allow_external(conn),
            "monthly_budget": model_store.get_monthly_budget(conn),
            "month_spend": model_store.month_spend(conn),
        }
    finally:
        conn.close()


@router.put("/settings/runtime")
def put_runtime_settings(request: Request, body: RuntimeSettingsRequest):
    conn = _conn(request)
    try:
        try:
            if body.tier is not None:
                model_store.set_runtime_tier(conn, body.tier)
            if body.allow_external is not None:
                model_store.set_allow_external(conn, body.allow_external)
            if body.monthly_budget is not None:
                model_store.set_monthly_budget(conn, body.monthly_budget)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _refresh_runtime(request, conn)
        return {
            "tier": model_store.get_runtime_tier(conn),
            "allow_external": model_store.get_allow_external(conn),
            "monthly_budget": model_store.get_monthly_budget(conn),
            "month_spend": model_store.month_spend(conn),
        }
    finally:
        conn.close()


@router.put("/settings/routes")
def put_route(request: Request, body: RouteRequest):
    conn = _conn(request)
    try:
        try:
            model_store.set_route(conn, body.task_class, body.route)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"task_class": body.task_class, "route": model_store.get_route(conn, body.task_class)}
    finally:
        conn.close()


@router.post("/settings/probe")
def probe_model(request: Request, body: ProbeRequest):
    """测试连接：用请求里的配置（或已保存配置）做能力探测并缓存档案。"""
    if body.capability not in {c.value for c in Capability}:
        raise HTTPException(status_code=400, detail="invalid capability")
    conn = _conn(request)
    try:
        capability = Capability(body.capability)
        base_url = body.base_url
        model = body.model
        api_key = body.api_key
        if not base_url:
            saved = model_store.get_model_config(conn, capability)
            if saved is None:
                raise HTTPException(status_code=400, detail="base_url is required")
            base_url, model, api_key = saved.base_url, saved.model, saved.api_key
        cfg = ModelConfig(
            capability=capability,
            kind=ProviderKind.CLOUD if "api." in (base_url or "") else ProviderKind.OPENAI_COMPAT,
            base_url=base_url,
            model=model,
            api_key=api_key,
        )
        try:
            profile = probe.probe(capability, OpenAICompatAdapter(cfg))
        except ModelError as exc:
            return {"ok": False, "error": str(exc)}
        model_store.save_profile(conn, profile)
        return {
            "ok": True,
            "supports_stream": profile.supports_stream,
            "supports_json": profile.supports_json,
            "supports_tools": profile.supports_tools,
            "embedding_dim": profile.embedding_dim,
            "raw": profile.raw,
        }
    finally:
        conn.close()


@router.get("/settings/hardware")
def hardware(request: Request):
    cfg = request.app.state.settings
    hw = local_engine.detect_hardware(cfg.data_dir)
    recommended = local_engine.recommend(local_engine.CATALOG, hw)
    return {
        "arch": hw.arch,
        "avx2": hw.avx2,
        "avx512": hw.avx512,
        "memory_gb": hw.memory_gb,
        "disk_free_gb": hw.disk_free_gb,
        "recommended": [
            {
                "id": m.id,
                "capability": m.capability,
                "name": m.name,
                "size_gb": m.size_gb,
                "min_memory_gb": m.min_memory_gb,
                "est_tokens_per_s": m.est_tokens_per_s,
            }
            for m in recommended
        ],
    }


@router.get("/settings/runtime-status")
def runtime_status(request: Request):
    runtime = getattr(request.app.state, "runtime", None)
    return {
        "chat_ready": bool(runtime and runtime.chat_fn),
        "asr_ready": bool(runtime and runtime.asr_fn),
        "tts_ready": bool(runtime and runtime.tts_fn),
        "blocking_reason": runtime.blocking_reason if runtime else "未初始化",
    }


def _refresh_runtime(request: Request, conn) -> None:
    """配置变更后重建运行时（保留测试注入的函数）。"""
    fallback = getattr(request.app.state, "runtime", None)
    new_runtime = runtime_mod.build_runtime(
        conn,
        data_dir=request.app.state.settings.data_dir,
        fallback=fallback,
        db_path=request.app.state.settings.db_path,
    )
    runtime_mod.apply_runtime(request.app.state, new_runtime)


class ScheduleRequest(BaseModel):
    daily_enabled: bool | None = None
    daily_time: str | None = None
    weekly_enabled: bool | None = None
    weekly_time: str | None = None


@router.get("/settings/local-models")
def local_models(request: Request):
    """本地 models/ 目录检查：llama-server 与 GGUF 是否就位。"""
    cfg = request.app.state.settings
    models_dir = cfg.data_dir / "models"
    binary = models_dir / "llama-server"
    gguf = models_dir / "qwen3-4b-instruct-q4.gguf"
    files = []
    if models_dir.is_dir():
        for p in sorted(models_dir.iterdir()):
            if p.is_file():
                files.append({"name": p.name, "size_mb": round(p.stat().st_size / 1e6, 1)})
    return {
        "dir": str(models_dir),
        "ready": binary.exists() and gguf.exists(),
        "llama_server": {"path": str(binary), "exists": binary.exists()},
        "model": {"path": str(gguf), "exists": gguf.exists()},
        "files": files,
    }


@router.get("/settings/schedule")
def get_schedule(request: Request):
    conn = _conn(request)
    try:
        return scheduler.get_schedule(conn)
    finally:
        conn.close()


@router.put("/settings/schedule")
def put_schedule(request: Request, body: ScheduleRequest):
    conn = _conn(request)
    try:
        return scheduler.set_schedule(
            conn,
            daily_enabled=body.daily_enabled,
            daily_time=body.daily_time,
            weekly_enabled=body.weekly_enabled,
            weekly_time=body.weekly_time,
        )
    finally:
        conn.close()
