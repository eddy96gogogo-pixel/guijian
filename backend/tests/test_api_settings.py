from app import db, model_store
from app.capabilities import Capability, ModelConfig, ProviderKind


def test_list_models_default_state(client):
    r = client.get("/api/settings/models")
    assert r.status_code == 200
    body = r.json()
    assert body["tier"] == "local"
    assert body["allow_external"] is False
    assert len(body["configs"]) == 5
    assert body["runtime_ready"] is False
    assert body["configs"][0]["profile"] is None


def test_put_model_config_and_runtime_status(client):
    r = client.put(
        "/api/settings/models/llm",
        json={"capability": "llm", "kind": "cloud", "base_url": "https://api.example.com/v1", "model": "m", "api_key": "k"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["kind"] == "cloud"
    assert body["has_api_key"] is True

    status = client.get("/api/settings/runtime-status").json()
    assert status["chat_ready"] is False   # 外发开关未开

    client.put("/api/settings/runtime", json={"allow_external": True})
    status = client.get("/api/settings/runtime-status").json()
    assert status["chat_ready"] is True


def test_put_model_config_validation(client):
    assert client.put("/api/settings/models/nope", json={"capability": "nope", "kind": "cloud"}).status_code == 400
    assert client.put("/api/settings/models/llm", json={"capability": "llm", "kind": "weird"}).status_code == 400
    assert client.put("/api/settings/models/llm", json={"capability": "llm", "kind": "cloud"}).status_code == 400


def test_runtime_tier_and_budget(client):
    r = client.put("/api/settings/runtime", json={"tier": "hybrid", "monthly_budget": 50})
    assert r.status_code == 200
    body = r.json()
    assert body["tier"] == "hybrid"
    assert body["monthly_budget"] == 50.0

    assert client.put("/api/settings/runtime", json={"tier": "bogus"}).status_code == 400


def test_routes_put(client):
    r = client.put("/api/settings/routes", json={"task_class": "heavy", "route": "local"})
    assert r.status_code == 200
    assert r.json()["route"] == "local"
    assert client.put("/api/settings/routes", json={"task_class": "heavy", "route": "bogus"}).status_code == 400


def test_hardware_endpoint(client):
    r = client.get("/api/settings/hardware")
    assert r.status_code == 200
    body = r.json()
    assert "arch" in body
    assert isinstance(body["recommended"], list)
    ids = [m["id"] for m in body["recommended"]]
    assert all(isinstance(i, str) for i in ids)


def test_probe_endpoint_returns_error_when_unreachable(client):
    r = client.post(
        "/api/settings/probe",
        json={"capability": "llm", "base_url": "http://127.0.0.1:1/v1", "model": "m"},
    )
    assert r.status_code == 200
    assert r.json()["ok"] is False


def test_probe_endpoint_invalid_capability(client):
    assert client.post("/api/settings/probe", json={"capability": "nope"}).status_code == 400


def test_local_models_endpoint(client, tmp_path):
    r = client.get("/api/settings/local-models")
    assert r.status_code == 200
    body = r.json()
    assert body["ready"] is False
    assert body["llama_server"]["exists"] is False


def test_schedule_endpoints(client):
    sched = client.get("/api/settings/schedule").json()
    assert sched["daily_enabled"] is True

    r = client.put("/api/settings/schedule", json={"daily_enabled": False, "daily_time": "09:30"})
    assert r.status_code == 200
    assert r.json()["daily_enabled"] is False
    assert r.json()["daily_time"] == "09:30"
