"""应用配置：数据目录（SQLite + 上传原片）可由 DATA_DIR 覆盖。"""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def resolve_data_dir(explicit: str | Path | None = None) -> Path:
    data_dir = Path(explicit or os.environ.get("DATA_DIR") or (BASE_DIR / "data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "uploads").mkdir(parents=True, exist_ok=True)
    return data_dir
