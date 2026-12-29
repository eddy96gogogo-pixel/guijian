from app.config import Settings, load_settings


def test_load_settings_defaults(monkeypatch, tmp_path):
    monkeypatch.setenv("SHIYU_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("SHIYU_HOST", raising=False)
    monkeypatch.delenv("SHIYU_PORT", raising=False)

    s = load_settings()

    assert s.data_dir == tmp_path / "data"
    assert s.host == "127.0.0.1"
    assert s.port == 8787
    assert s.db_path == tmp_path / "data" / "shiyu.db"


def test_load_settings_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("SHIYU_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SHIYU_HOST", "0.0.0.0")
    monkeypatch.setenv("SHIYU_PORT", "9000")

    s = load_settings()

    assert s.host == "0.0.0.0"
    assert s.port == 9000


def test_ensure_dirs_creates_data_and_audio(tmp_path):
    s = Settings(data_dir=tmp_path / "new")
    s.ensure_dirs()
    assert (tmp_path / "new").is_dir()
    assert (tmp_path / "new" / "audio").is_dir()
