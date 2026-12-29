from app import db, model_store
from app.capabilities import Capability, ModelConfig, ModelUnavailableError, ProviderKind
from app.runtime import Runtime, build_runtime
from app import runtime as runtime_mod


class FakeAdapter:
    def __init__(self, config):
        self.config = config

    def chat(self, messages, **kwargs):
        class R:
            text = "fake-answer"
        return R()

    def transcribe(self, data, filename):
        from app.capabilities import ASRResult, ASRSegment
        return ASRResult(segments=[ASRSegment(0, 1, "hi")], text="hi")

    def synthesize(self, text, **kwargs):
        from app.capabilities import TTSResult
        return TTSResult(audio=b"RIFF")


def _conn(tmp_path):
    conn = db.connect(tmp_path / "rt.db")
    db.run_migrations(conn)
    return conn


def test_build_runtime_without_config_reports_blocking_reason(tmp_path):
    conn = _conn(tmp_path)
    rt = build_runtime(conn, data_dir=tmp_path)
    assert rt.chat_fn is None
    assert "未配置 LLM" in rt.blocking_reason


def test_build_runtime_with_cloud_llm_requires_external_switch(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_model_config(
        conn,
        ModelConfig(Capability.LLM, ProviderKind.CLOUD, base_url="https://api.example.com/v1", model="m", api_key="k"),
    )
    rt = build_runtime(conn, data_dir=tmp_path)
    assert rt.chat_fn is None
    assert "外发" in rt.blocking_reason

    model_store.set_allow_external(conn, True)
    rt = build_runtime(conn, data_dir=tmp_path)
    assert rt.chat_fn is not None


def test_budget_exceeded_blocks_cloud_llm(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_model_config(
        conn,
        ModelConfig(Capability.LLM, ProviderKind.CLOUD, base_url="https://api.example.com/v1", model="m"),
    )
    model_store.set_allow_external(conn, True)
    model_store.set_monthly_budget(conn, 1)
    model_store.record_usage(conn, Capability.LLM, "cloud", cost=2.0)
    rt = build_runtime(conn, data_dir=tmp_path)
    assert rt.chat_fn is None
    assert "预算" in rt.blocking_reason


def test_openai_compat_asr_and_tts_wired_when_allowed(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_allow_external(conn, True)
    model_store.set_model_config(
        conn,
        ModelConfig(Capability.ASR, ProviderKind.OPENAI_COMPAT, base_url="http://127.0.0.1:9000/v1", model="whisper"),
    )
    model_store.set_model_config(
        conn,
        ModelConfig(Capability.TTS, ProviderKind.OPENAI_COMPAT, base_url="http://127.0.0.1:9000/v1", model="tts"),
    )
    rt = build_runtime(conn, data_dir=tmp_path)
    assert rt.asr_fn is not None
    assert rt.tts_fn is not None


def test_fallback_preserves_injected_functions(tmp_path):
    conn = _conn(tmp_path)
    fallback = Runtime(chat_fn=lambda m: "injected", blocking_reason="test")
    rt = build_runtime(conn, data_dir=tmp_path, fallback=fallback)
    assert rt.chat_fn is not None
    assert rt.chat_fn([{"role": "user", "content": "hi"}]) == "injected"


def test_hot_words_prompt_used_for_asr(tmp_path):
    from app import hot_words, runtime as rt_mod

    db_path = tmp_path / "rt.db"
    conn = db.connect(db_path)
    db.run_migrations(conn)
    hot_words.add_hot_word(conn, "支付回调")
    hot_words.add_hot_word(conn, "灰度名单")
    conn.close()

    assert rt_mod._hot_words_prompt(db_path) == "支付回调 灰度名单"


def test_local_openai_compat_asr_works_without_external_switch(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_model_config(
        conn,
        ModelConfig(Capability.ASR, ProviderKind.OPENAI_COMPAT, base_url="http://127.0.0.1:8001/v1", model="whisper"),
    )
    rt = build_runtime(conn, data_dir=tmp_path)
    assert rt.asr_fn is not None


def test_remote_openai_compat_asr_requires_external_switch(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_model_config(
        conn,
        ModelConfig(Capability.ASR, ProviderKind.OPENAI_COMPAT, base_url="http://10.0.0.5:8001/v1", model="whisper"),
    )
    rt = build_runtime(conn, data_dir=tmp_path)
    assert rt.asr_fn is None


def test_embed_fn_wired_for_local_embedding_server(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_model_config(
        conn,
        ModelConfig(Capability.EMBEDDING, ProviderKind.OPENAI_COMPAT, base_url="http://127.0.0.1:8003/v1", model="bge-small-zh-v1.5"),
    )
    rt = build_runtime(conn, data_dir=tmp_path)
    assert rt.embed_fn is not None


def test_ocr_fn_wired_for_local_ocr(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_model_config(
        conn,
        ModelConfig(Capability.OCR, ProviderKind.OPENAI_COMPAT, base_url="http://127.0.0.1:9001/v1", model="vlm"),
    )
    rt = build_runtime(conn, data_dir=tmp_path)
    assert rt.ocr_fn is not None
