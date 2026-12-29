from app import db, model_store
from app.agents.voice_realtime import realtime_available
from app.capabilities import Capability, ModelConfig, ProviderKind


def _conn(tmp_path):
    conn = db.connect(tmp_path / "vr.db")
    db.run_migrations(conn)
    return conn


def test_not_available_without_config(tmp_path):
    conn = _conn(tmp_path)
    res = realtime_available(conn)
    assert res["available"] is False
    assert "未配置" in res["reason"]


def test_not_available_with_local_cpu_config(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_model_config(
        conn,
        ModelConfig(Capability.LLM, ProviderKind.OPENAI_COMPAT, base_url="http://127.0.0.1:8080/v1", model="local"),
    )
    model_store.set_allow_external(conn, True)
    res = realtime_available(conn)
    assert res["available"] is False
    assert "本地 CPU" in res["reason"]


def test_available_with_cloud_and_external_allowed(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_model_config(
        conn,
        ModelConfig(Capability.LLM, ProviderKind.CLOUD, base_url="https://api.example.com/v1", model="m", api_key="k"),
    )
    model_store.set_allow_external(conn, True)
    assert realtime_available(conn)["available"] is True


def test_not_available_when_external_switch_off(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_model_config(
        conn,
        ModelConfig(Capability.LLM, ProviderKind.CLOUD, base_url="https://api.example.com/v1", model="m"),
    )
    res = realtime_available(conn)
    assert res["available"] is False
    assert "外发" in res["reason"]


def test_not_available_when_budget_exhausted(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_model_config(
        conn,
        ModelConfig(Capability.LLM, ProviderKind.CLOUD, base_url="https://api.example.com/v1", model="m"),
    )
    model_store.set_allow_external(conn, True)
    model_store.set_monthly_budget(conn, 5)
    model_store.record_usage(conn, Capability.LLM, "cloud", cost=5.0)
    res = realtime_available(conn)
    assert res["available"] is False
    assert "预算" in res["reason"]
