import pytest

from app import db, model_store, routing
from app.capabilities import Capability, ModelConfig, ModelUnavailableError, ProviderKind
from app.routing import TaskClass


def _conn(tmp_path):
    conn = db.connect(tmp_path / "r.db")
    db.run_migrations(conn)
    return conn


def _cloud_llm(url="https://api.example.com/v1"):
    return ModelConfig(
        capability=Capability.LLM,
        kind=ProviderKind.CLOUD,
        base_url=url,
        model="deepseek-chat",
        api_key="k",
    )


def test_light_defaults_to_local_even_on_cloud_tier(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_runtime_tier(conn, "cloud")
    model_store.set_model_config(conn, _cloud_llm())
    model_store.set_allow_external(conn, True)

    route = routing.resolve_llm_route(conn, TaskClass.LIGHT)

    assert route.primary.kind == ProviderKind.BUILTIN_LOCAL
    assert route.reason == "light_default_local"
    assert route.fallback is None


def test_heavy_follows_tier_cloud(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_runtime_tier(conn, "cloud")
    model_store.set_model_config(conn, _cloud_llm())
    model_store.set_allow_external(conn, True)

    route = routing.resolve_llm_route(conn, TaskClass.HEAVY)

    assert route.primary.kind == ProviderKind.CLOUD
    assert route.reason == "configured"
    assert route.fallback is not None and route.fallback.is_local


def test_external_blocked_when_switch_off(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_runtime_tier(conn, "cloud")
    model_store.set_model_config(conn, _cloud_llm())
    # allow_external 默认关闭

    route = routing.resolve_llm_route(conn, TaskClass.HEAVY)

    assert route.primary.is_local
    assert route.reason == "external_blocked"


def test_budget_exceeded_falls_back_to_local(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_runtime_tier(conn, "cloud")
    model_store.set_model_config(conn, _cloud_llm())
    model_store.set_allow_external(conn, True)
    model_store.set_monthly_budget(conn, 10)
    model_store.record_usage(conn, Capability.LLM, "cloud", cost=10.0)

    route = routing.resolve_llm_route(conn, TaskClass.HEAVY)

    assert route.primary.is_local
    assert route.reason == "budget_exceeded"


def test_override_local_wins(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_runtime_tier(conn, "cloud")
    model_store.set_model_config(conn, _cloud_llm())
    model_store.set_allow_external(conn, True)
    model_store.set_route(conn, "heavy", "local")

    route = routing.resolve_llm_route(conn, TaskClass.HEAVY)

    assert route.primary.is_local
    assert route.reason == "route_override_local"


def test_run_with_fallback_uses_local_on_error(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_runtime_tier(conn, "cloud")
    model_store.set_model_config(conn, _cloud_llm())
    model_store.set_allow_external(conn, True)

    calls = []

    def fn(cfg):
        calls.append(cfg.kind)
        if not cfg.is_local:
            raise ModelUnavailableError("cloud down")
        return "answered-locally"

    result, used = routing.run_llm_with_fallback(conn, TaskClass.HEAVY, fn)

    assert result == "answered-locally"
    assert used.is_local
    assert calls == [ProviderKind.CLOUD, ProviderKind.BUILTIN_LOCAL]


def test_run_with_fallback_reraises_when_no_fallback(tmp_path):
    conn = _conn(tmp_path)

    def fn(cfg):
        raise ModelUnavailableError("local broken")

    with pytest.raises(ModelUnavailableError):
        routing.run_llm_with_fallback(conn, TaskClass.LIGHT, fn)
