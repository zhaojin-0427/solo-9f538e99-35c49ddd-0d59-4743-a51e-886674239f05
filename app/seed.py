"""内置演示数据：把随仓库发布的 90 秒带秒数画面装入一个演示节次，
并按一套覆盖“开局停表 / 开表 / 停表 / 拨表重现 / 待核证据”的脚本录入标记与证据。

可通过界面“载入内置演示片段”按钮或 ``python -m app.seed`` 触发。
"""

from __future__ import annotations

import shutil
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from . import services
from .config import BASE_DIR, resolve_data_dir
from .db import init_db

DEMO_ASSET_NAME = "demo-quarter.mp4"
DEMO_ORIGINAL_NAME = "demo-quarter.mp4"
DEMO_TITLE = "内置演示 · 90 秒带秒数原片"
DEMO_DURATION = 90.0
DEMO_INITIAL = 120

# (kind, sec, remaining) —— 严格按秒数升序的操作脚本；
# 其中 sec=50 的拨表用于制造“旧命中区间被后续拨表改变”的待核证据场景。
DEMO_MARKERS: list[tuple[str, int, int | None]] = [
    ("start", 3, None),
    ("stop", 20, None),
    ("adjust", 30, 90),
    ("start", 32, None),
    ("stop", 45, None),
    ("adjust", 50, 66),
    ("adjust", 55, 103),   # 拨回早先出现过的读数 103 -> 重现区间
    ("start", 60, None),
    ("stop", 70, None),
]


def seed_demo_quarter(
    conn: sqlite3.Connection,
    *,
    upload_dir: Path,
    asset_path: Path,
) -> dict[str, Any]:
    """在给定连接上创建（或返回已存在的）演示节次及其标记、证据。"""
    existing = conn.execute(
        "SELECT * FROM quarter WHERE original_name=? ORDER BY id DESC LIMIT 1",
        (DEMO_ORIGINAL_NAME,),
    ).fetchone()
    if existing is not None:
        return {"quarter_id": existing["id"], "already": True}

    upload_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"demo-{uuid.uuid4().hex[:12]}{asset_path.suffix or '.mp4'}"
    target = upload_dir / stored_name
    shutil.copyfile(asset_path, target)
    size = target.stat().st_size

    qid = services.create_quarter(
        conn,
        title=DEMO_TITLE,
        initial_remaining=DEMO_INITIAL,
        duration=DEMO_DURATION,
        original_name=DEMO_ORIGINAL_NAME,
        stored_name=stored_name,
        mime="video/mp4",
        size=size,
    )

    for kind, sec, remaining in DEMO_MARKERS:
        services.add_marker(conn, qid, kind=kind, sec=sec, remaining=remaining)

    # 已确认证据：读数 103 的第一段命中区间 [20,29] 内圈选 [22,26]，
    # 当前计时下整段仍为 103 -> 确认。
    confirmed = services.save_evidence(
        conn,
        quarter_id=qid,
        reading=103,
        hit_start=20,
        hit_end=29,
        seg_start=22,
        seg_end=26,
    )

    # 待核证据：查询读数 77 时旧命中区间为 [45,54]，圈选 [48,52]；
    # 但保存前在第 50 秒补录了拨表（77 -> 66），片段不再整段对应 77
    # -> 按规则保留待核并给出重选提示。
    pending = services.save_evidence(
        conn,
        quarter_id=qid,
        reading=77,
        hit_start=45,
        hit_end=54,
        seg_start=48,
        seg_end=52,
    )

    return {
        "quarter_id": qid,
        "already": False,
        "confirmed_evidence_id": confirmed["evidence"]["id"],
        "pending_evidence_id": pending["evidence"]["id"],
        "pending_message": pending["message"],
    }


def main() -> None:
    data_dir = resolve_data_dir()
    db_path = data_dir / "clock_review.db"
    init_db(db_path)
    asset = BASE_DIR / "static" / "demo" / DEMO_ASSET_NAME
    if not asset.is_file():
        raise SystemExit(
            f"缺少演示视频 {asset}，请先运行：python tools/make_demo_video.py"
        )
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        result = seed_demo_quarter(
            conn, upload_dir=data_dir / "uploads", asset_path=asset
        )
    finally:
        conn.close()
    print("演示节次已就绪：", result)
    print("启动服务后访问：http://127.0.0.1:8000/quarters/%s" % result["quarter_id"])


if __name__ == "__main__":
    main()
