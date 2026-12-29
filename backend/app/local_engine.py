from __future__ import annotations

import os
import platform
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from .capabilities import ModelUnavailableError


@dataclass
class HardwareInfo:
    arch: str
    avx2: bool
    avx512: bool
    memory_gb: float
    disk_free_gb: float


@dataclass
class ModelPackage:
    id: str
    capability: str
    name: str
    size_gb: float
    min_memory_gb: float
    min_disk_gb: float
    eval_pass: bool
    est_tokens_per_s: int


CATALOG: list[ModelPackage] = [
    ModelPackage("asr-sensevoice-small", "asr", "SenseVoice-Small (ONNX)", 0.5, 4, 1, True, 0),
    ModelPackage("llm-qwen3-4b-q4", "llm", "Qwen3-4B-Instruct Q4_K_M", 2.6, 8, 4, True, 12),
    ModelPackage("emb-bge-small-zh", "embedding", "bge-small-zh-v1.5 (ONNX)", 0.1, 2, 0.2, True, 0),
    ModelPackage("tts-kokoro-82m", "tts", "Kokoro-82M (ONNX)", 0.4, 2, 0.5, True, 0),
    ModelPackage("ocr-rapidocr", "ocr", "RapidOCR", 0.2, 2, 0.5, True, 0),
]


def _cpu_flags() -> str:
    try:
        cpuinfo = Path("/proc/cpuinfo")
        if cpuinfo.exists():
            return cpuinfo.read_text(errors="ignore").lower()
        proc = subprocess.run(
            ["sysctl", "-n", "machdep.cpu.features", "machdep.cpu.leaf7_features"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        return proc.stdout.lower()
    except Exception:
        return ""


def detect_hardware(disk_path: Path) -> HardwareInfo:
    arch = platform.machine()
    flags = _cpu_flags()
    try:
        memory_gb = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    except (ValueError, OSError):
        memory_gb = 0.0
    disk_free_gb = shutil.disk_usage(disk_path).free / 1e9
    return HardwareInfo(
        arch=arch,
        avx2="avx2" in flags,
        avx512="avx512f" in flags,
        memory_gb=round(memory_gb, 1),
        disk_free_gb=round(disk_free_gb, 1),
    )


def recommend(catalog: list[ModelPackage], hardware: HardwareInfo) -> list[ModelPackage]:
    """只推荐达标模型：评测通过，且内存与磁盘满足最低要求。"""
    return [
        m
        for m in catalog
        if m.eval_pass
        and hardware.memory_gb >= m.min_memory_gb
        and hardware.disk_free_gb >= m.min_disk_gb
    ]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class LlamaServer:
    """把 llama-server 当 OpenAI 兼容服务用：起子进程 → 等健康检查 → 退出时停掉。"""

    def __init__(
        self,
        binary: Path,
        model_path: Path,
        port: int,
        *,
        host: str = "127.0.0.1",
        startup_timeout: float = 60.0,
    ):
        self.binary = binary
        self.model_path = model_path
        self.port = port
        self.host = host
        self.startup_timeout = startup_timeout
        self._proc: subprocess.Popen | None = None

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}/v1"

    @property
    def health_url(self) -> str:
        return f"http://{self.host}:{self.port}/health"

    def start(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        self._proc = subprocess.Popen(
            [
                str(self.binary),
                "-m",
                str(self.model_path),
                "--host",
                self.host,
                "--port",
                str(self.port),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + self.startup_timeout
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                raise ModelUnavailableError(
                    f"llama-server exited with code {self._proc.returncode}"
                )
            try:
                if httpx.get(self.health_url, timeout=1.0).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        self.stop()
        raise ModelUnavailableError("llama-server did not become healthy in time")

    def stop(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)

    def __enter__(self) -> "LlamaServer":
        self.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.stop()
