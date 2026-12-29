from app.capabilities import (
    ASRResult,
    ASRSegment,
    Capability,
    CapabilityProfile,
    ChatResult,
    EmbeddingResult,
    ModelConfig,
    ModelError,
    ModelUnavailableError,
    OCRResult,
    ProviderKind,
    TTSResult,
)


def test_model_config_is_local():
    local = ModelConfig(Capability.LLM, ProviderKind.BUILTIN_LOCAL)
    cloud = ModelConfig(
        Capability.LLM,
        ProviderKind.CLOUD,
        base_url="https://api.example.com/v1",
        model="m",
    )
    assert local.is_local is True
    assert cloud.is_local is False


def test_result_types_and_error_hierarchy():
    seg = ASRSegment(start=0.0, end=1.5, text="你好")
    asr = ASRResult(segments=[seg], text="你好")
    assert asr.segments[0].text == "你好"

    emb = EmbeddingResult(vectors=[[0.1, 0.2]], dim=2)
    assert emb.dim == 2

    chat = ChatResult(text="ok")
    assert chat.tool_calls == [] and chat.tokens_in == 0

    assert TTSResult(audio=b"x").content_type == "audio/wav"
    assert OCRResult(text="t").text == "t"
    assert CapabilityProfile(capability=Capability.LLM).supports_tools is False
    assert issubclass(ModelUnavailableError, ModelError)
