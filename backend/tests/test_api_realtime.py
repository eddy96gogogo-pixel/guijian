def test_realtime_settings_defaults(client):
    r = client.get("/api/realtime/settings")
    assert r.status_code == 200
    body = r.json()
    assert body["provider"] == "batch"
    assert body["transport"] == "ws"
    assert body["has_cloud_api_key"] is False
    assert body["asr_ready"] is False
    assert body["webrtc_available"] is True


def test_realtime_settings_update_and_mask_key(client):
    r = client.put(
        "/api/realtime/settings",
        json={
            "provider": "cloud",
            "transport": "webrtc",
            "cloud_endpoint": "wss://example.test/v1/realtime",
            "cloud_model": "gpt-4o-transcribe",
            "cloud_api_key": "sk-secret",
            "self_hosted_endpoint": "ws://127.0.0.1:9999/asr",
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["provider"] == "cloud"
    assert body["transport"] == "webrtc"
    assert body["has_cloud_api_key"] is True
    assert "cloud_api_key" not in body

    got = client.get("/api/realtime/settings").json()
    assert got["cloud_endpoint"] == "wss://example.test/v1/realtime"
    assert got["has_cloud_api_key"] is True


def test_realtime_settings_validation(client):
    assert client.put("/api/realtime/settings", json={"provider": "bogus"}).status_code == 400
    assert client.put("/api/realtime/settings", json={"transport": "bogus"}).status_code == 400


def test_webrtc_ws_accepts_connection_and_cancel(client):
    with client.websocket_connect("/api/realtime/webrtc") as ws:
        ws.send_json({"type": "cancel"})


def test_frame_to_pcm16k_handles_stereo_interleaved():
    import numpy as np
    from aiortc.mediastreams import AudioFrame
    from app.api_realtime import frame_to_pcm16k

    # stereo 48k, 960 samples → to_ndarray() 是 (1, 1920) 交错数据
    frame = AudioFrame(format="s16", layout="stereo", samples=960)
    frame.sample_rate = 48000
    stereo = np.zeros((960, 2), dtype=np.int16)
    stereo[:, 0] = np.arange(960, dtype=np.int16) * 10
    stereo[:, 1] = stereo[:, 0]
    frame.planes[0].update(stereo.reshape(-1).tobytes())

    pcm = frame_to_pcm16k(frame)

    assert len(pcm) == 320 * 2          # 960 @48k → 320 samples @16k
    out = np.frombuffer(pcm, dtype="<i2")
    assert out[0] == 0
    assert out[-1] > out[0]             # 单调递增（拉平 stereo 后仍单调）


def test_frame_to_pcm16k_mono_48k_resample():
    import numpy as np
    from aiortc.mediastreams import AudioFrame
    from app.api_realtime import frame_to_pcm16k

    frame = AudioFrame(format="s16", layout="mono", samples=960)
    frame.sample_rate = 48000
    data = np.full(960, 1000, dtype=np.int16)
    frame.planes[0].update(data.tobytes())
    pcm = frame_to_pcm16k(frame)
    out = np.frombuffer(pcm, dtype="<i2")
    assert len(out) == 320
    assert int(out[0]) == 1000
