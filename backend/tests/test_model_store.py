from app import db, model_store
from app.capabilities import Capability, CapabilityProfile, ModelConfig, ProviderKind


def _conn(tmp_path):
    conn = db.connect(tmp_path / "m.db")
    db.run_migrations(conn)
    return conn


def test_model_config_roundtrip(tmp_path):
    conn = _conn(tmp_path)
    cfg = ModelConfig(
        capability=Capability.LLM,
        kind=ProviderKind.CLOUD,
        base_url="https://api.example.com/v1",
        model="deepseek-chat",
        api_key="sk-test",
        options={"temperature": 0.2},
    )
    model_store.set_model_config(conn, cfg)
    got = model_store.get_model_config(conn, Capability.LLM)
    assert got == cfg
    assert model_store.get_model_config(conn, Capability.ASR) is None


def test_runtime_tier_default_and_set(tmp_path):
    conn = _conn(tmp_path)
    assert model_store.get_runtime_tier(conn) == "local"
    model_store.set_runtime_tier(conn, "cloud")
    assert model_store.get_runtime_tier(conn) == "cloud"


def test_allow_external_default_off(tmp_path):
    conn = _conn(tmp_path)
    assert model_store.get_allow_external(conn) is False
    model_store.set_allow_external(conn, True)
    assert model_store.get_allow_external(conn) is True


def test_budget_default_none_and_set(tmp_path):
    conn = _conn(tmp_path)
    assert model_store.get_monthly_budget(conn) is None
    model_store.set_monthly_budget(conn, 100)
    assert model_store.get_monthly_budget(conn) == 100.0
    model_store.set_monthly_budget(conn, None)
    assert model_store.get_monthly_budget(conn) is None


def test_routes(tmp_path):
    conn = _conn(tmp_path)
    assert model_store.get_route(conn, "heavy") == "default"
    model_store.set_route(conn, "heavy", "local")
    assert model_store.get_route(conn, "heavy") == "local"
    try:
        model_store.set_route(conn, "heavy", "bogus")
        raised = False
    except ValueError:
        raised = True
    assert raised


def test_profile_roundtrip(tmp_path):
    conn = _conn(tmp_path)
    profile = CapabilityProfile(
        capability=Capability.LLM,
        supports_stream=True,
        supports_json=True,
        supports_tools=False,
        checked_at="2026-12-29T10:00:00+00:00",
        raw={"chat": True},
    )
    model_store.save_profile(conn, profile)
    assert model_store.get_profile(conn, Capability.LLM) == profile


def test_usage_and_month_spend(tmp_path):
    conn = _conn(tmp_path)
    model_store.record_usage(conn, Capability.LLM, "cloud", cost=1.5, tokens_in=10, tokens_out=20)
    model_store.record_usage(conn, Capability.LLM, "cloud", cost=2.5)
    assert model_store.month_spend(conn) == 4.0
