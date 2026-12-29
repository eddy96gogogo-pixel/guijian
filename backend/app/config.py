from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import __version__

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8787


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    version: str = __version__

    @property
    def db_path(self) -> Path:
        return self.data_dir / "shiyu.db"

    @property
    def audio_dir(self) -> Path:
        return self.data_dir / "audio"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.audio_dir.mkdir(parents=True, exist_ok=True)


def load_settings() -> Settings:
    data_dir = Path(
        os.environ.get("SHIYU_DATA_DIR", str(Path.home() / "shiyu"))
    ).expanduser()
    host = os.environ.get("SHIYU_HOST", DEFAULT_HOST)
    port = int(os.environ.get("SHIYU_PORT", DEFAULT_PORT))
    return Settings(data_dir=data_dir, host=host, port=port)
