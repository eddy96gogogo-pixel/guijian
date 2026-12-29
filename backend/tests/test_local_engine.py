import httpx
import pytest

from app import local_engine
from app.capabilities import ModelUnavailableError


def test_detect_hardware_and_recommend(tmp_path):
    hw = local_engine.detect_hardware(tmp_path)
    assert hw.arch
    assert hw.memory_gb >= 0
    assert hw.disk_free_gb >= 0

    hw_low = local_engine.HardwareInfo(
        arch="x86_64", avx2=True, avx512=False, memory_gb=4, disk_free_gb=1
    )
    ids = [m.id for m in local_engine.recommend(local_engine.CATALOG, hw_low)]
    assert "llm-qwen3-4b-q4" not in ids
    assert "asr-sensevoice-small" in ids


def test_recommend_excludes_failed_eval():
    catalog = [local_engine.ModelPackage("bad", "llm", "Bad", 1, 1, 1, False, 1)]
    hw = local_engine.HardwareInfo("x86_64", True, False, 32, 100)
    assert local_engine.recommend(catalog, hw) == []


def _write_stub(tmp_path):
    stub = tmp_path / "fake_llama_server.py"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import argparse\n"
        "from http.server import BaseHTTPRequestHandler, HTTPServer\n"
        "p = argparse.ArgumentParser()\n"
        "p.add_argument('-m')\n"
        "p.add_argument('--host', default='127.0.0.1')\n"
        "p.add_argument('--port', type=int)\n"
        "a = p.parse_args()\n"
        "class H(BaseHTTPRequestHandler):\n"
        "    def do_GET(self):\n"
        "        ok = self.path == '/health'\n"
        "        self.send_response(200 if ok else 404)\n"
        "        self.end_headers()\n"
        "        self.wfile.write(b'{\"status\":\"ok\"}')\n"
        "    def log_message(self, *args):\n"
        "        pass\n"
        "HTTPServer((a.host, a.port), H).serve_forever()\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    return stub


def test_llama_server_start_and_stop(tmp_path):
    stub = _write_stub(tmp_path)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"fake")

    server = local_engine.LlamaServer(
        stub, model, local_engine.free_port(), startup_timeout=10
    )
    with server:
        assert httpx.get(server.health_url, timeout=2).status_code == 200
        assert server.base_url.endswith("/v1")

    with pytest.raises(httpx.HTTPError):
        httpx.get(server.health_url, timeout=1)


def test_llama_server_exits_early_raises(tmp_path):
    stub = tmp_path / "bad_llama_server.py"
    stub.write_text("#!/usr/bin/env python3\nimport sys\nsys.exit(1)\n", encoding="utf-8")
    stub.chmod(0o755)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"fake")

    server = local_engine.LlamaServer(
        stub, model, local_engine.free_port(), startup_timeout=5
    )

    with pytest.raises(ModelUnavailableError):
        server.start()
