"""业务服务层：在 SQLite 连接上完成节次、标记、证据的写入与规则判定。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from . import clock


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_quarter(conn: sqlite3.Connection, quarter_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM quarter WHERE id=?", (quarter_id,)).fetchone()


def list_quarters(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT q.*,
               (SELECT COUNT(*) FROM marker m WHERE m.quarter_id = q.id) AS marker_count,
               (SELECT COUNT(*) FROM evidence e WHERE e.quarter_id = q.id
                 AND e.status = 'confirmed') AS confirmed_count,
               (SELECT COUNT(*) FROM evidence e WHERE e.quarter_id = q.id
                 AND e.status = 'pending') AS pending_count
        FROM quarter q
        ORDER BY q.id DESC
        """
    ).fetchall()


def create_quarter(
    conn: sqlite3.Connection,
    *,
    title: str,
    initial_remaining: int,
    duration: float | None,
    original_name: str,
    stored_name: str,
    mime: str,
    size: int,
) -> int:
    initial = clock.coerce_nonneg_int(initial_remaining, "开局剩余秒数")
    cur = conn.execute(
        """
        INSERT INTO quarter (title, stored_name, original_name, mime, size, duration, initial_remaining)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (title.strip() or "未命名节次", stored_name, original_name, mime, size, duration, initial),
    )
    conn.commit()
    return int(cur.lastrowid)


def update_quarter_meta(
    conn: sqlite3.Connection,
    quarter_id: int,
    *,
    title: str | None = None,
    duration: float | None = None,
    initial_remaining: int | None = None,
) -> sqlite3.Row:
    q = get_quarter(conn, quarter_id)
    if q is None:
        raise KeyError(quarter_id)
    if title is not None and title.strip():
        conn.execute("UPDATE quarter SET title=? WHERE id=?", (title.strip(), quarter_id))
    if duration is not None:
        try:
            d = float(duration)
        except (TypeError, ValueError):
            raise clock.ClockError("视频时长必须是数字（秒）")
        if d >= 0:
            conn.execute("UPDATE quarter SET duration=? WHERE id=?", (d, quarter_id))
    if initial_remaining is not None:
        value = clock.coerce_nonneg_int(initial_remaining, "开局剩余秒数")
        conn.execute("UPDATE quarter SET initial_remaining=? WHERE id=?", (value, quarter_id))
    conn.commit()
    return get_quarter(conn, quarter_id)  # type: ignore[return-value]


def list_markers(conn: sqlite3.Connection, quarter_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM marker WHERE quarter_id=? ORDER BY sec ASC, id ASC",
        (quarter_id,),
    ).fetchall()


def marker_dicts(conn: sqlite3.Connection, quarter_id: int) -> list[dict[str, Any]]:
    return [dict(r) for r in list_markers(conn, quarter_id)]


def add_marker(
    conn: sqlite3.Connection,
    quarter_id: int,
    kind: str,
    sec: Any,
    remaining: Any = None,
) -> sqlite3.Row:
    q = get_quarter(conn, quarter_id)
    if q is None:
        raise KeyError(quarter_id)
    sec_value = clock.coerce_nonneg_int(sec, "画面整秒", max_value=10**9)
    remaining_value: int | None = None
    if kind == "adjust":
        remaining_value = clock.coerce_nonneg_int(remaining, "拨表剩余秒数")

    existing = marker_dicts(conn, quarter_id)
    # 规则校验：拨表只能在停表时办理、到零不能直接开表、秒数不越界
    clock.validate_new_marker(
        q["initial_remaining"], existing, kind, sec_value,
        remaining_value, q["duration"],
    )

    cur = conn.execute(
        "INSERT INTO marker (quarter_id, kind, sec, remaining) VALUES (?, ?, ?, ?)",
        (quarter_id, kind, sec_value, remaining_value),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM marker WHERE id=?", (cur.lastrowid,)).fetchone()
    return row  # type: ignore[return-value]


def delete_marker(conn: sqlite3.Connection, quarter_id: int, marker_id: int) -> bool:
    cur = conn.execute(
        "DELETE FROM marker WHERE id=? AND quarter_id=?", (marker_id, quarter_id)
    )
    conn.commit()
    return cur.rowcount > 0


def delete_quarter(conn: sqlite3.Connection, quarter_id: int, upload_dir: Path) -> bool:
    q = get_quarter(conn, quarter_id)
    if q is None:
        return False
    conn.execute("DELETE FROM quarter WHERE id=?", (quarter_id,))
    conn.commit()
    try:
        (upload_dir / q["stored_name"]).unlink(missing_ok=True)
    except OSError:
        pass
    return True


def _evidence_dict(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["mismatch"] = json.loads(row["mismatch_json"]) if row["mismatch_json"] else []
    return data


def list_evidence(conn: sqlite3.Connection, quarter_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM evidence WHERE quarter_id=? ORDER BY id DESC", (quarter_id,)
    ).fetchall()
    return [_evidence_dict(r) for r in rows]


def delete_evidence(conn: sqlite3.Connection, evidence_id: int) -> bool:
    cur = conn.execute("DELETE FROM evidence WHERE id=?", (evidence_id,))
    conn.commit()
    return cur.rowcount > 0


def save_evidence(
    conn: sqlite3.Connection,
    *,
    quarter_id: int,
    reading: Any,
    hit_start: Any,
    hit_end: Any,
    seg_start: Any,
    seg_end: Any,
) -> dict[str, Any]:
    """保存裁判圈选的待核片段并按“保存时刻生效的计时”复核。

    同一 (节次, 片段起, 片段止, 原读数) 重复确认只保留一条：
    已确认记录直接幂等返回；待核记录在重新校验通过后转为已确认。
    """
    q = get_quarter(conn, quarter_id)
    if q is None:
        raise KeyError(quarter_id)

    reading_v = clock.coerce_nonneg_int(reading, "查询剩余秒数")
    hs = clock.coerce_nonneg_int(hit_start, "命中区间起秒", max_value=10**9)
    he = clock.coerce_nonneg_int(hit_end, "命中区间止秒", max_value=10**9)
    ss = clock.coerce_nonneg_int(seg_start, "圈选片段起秒", max_value=10**9)
    se = clock.coerce_nonneg_int(seg_end, "圈选片段止秒", max_value=10**9)

    if hs > he:
        raise clock.ClockError("命中区间起秒不能晚于止秒")
    if ss > se:
        raise clock.ClockError("圈选片段起秒不能晚于止秒")
    if not (hs <= ss and se <= he):
        raise clock.ClockError("圈选片段必须位于所查询的命中区间之内")

    markers = marker_dicts(conn, quarter_id)
    ok, mismatches, text = clock.validate_segment(
        q["initial_remaining"], markers, ss, se, reading_v, q["duration"]
    )
    mismatch_json = json.dumps(mismatches, ensure_ascii=False) if mismatches else None
    status = "confirmed" if ok else "pending"
    stamp = now_str()

    existing = conn.execute(
        """
        SELECT * FROM evidence
        WHERE quarter_id=? AND seg_start=? AND seg_end=? AND query_reading=?
        """,
        (quarter_id, ss, se, reading_v),
    ).fetchone()

    duplicate = False
    if existing is not None:
        if existing["status"] == "confirmed":
            # 已确认证据照原区间和读数复播；重复确认只记一次，不再改写
            evidence = _evidence_dict(existing)
            duplicate = True
            message = "该证据已确认，重复确认只记录一次；仍按原区间与原读数复播。"
        else:
            if ok:
                conn.execute(
                    """
                    UPDATE evidence
                       SET hit_start=?, hit_end=?, status='confirmed',
                           mismatch_json=NULL, mismatch_text=NULL, confirmed_at=?
                     WHERE id=?
                    """,
                    (hs, he, stamp, existing["id"]),
                )
            else:
                conn.execute(
                    """
                    UPDATE evidence
                       SET hit_start=?, hit_end=?, status='pending',
                           mismatch_json=?, mismatch_text=?
                     WHERE id=?
                    """,
                    (hs, he, mismatch_json, text, existing["id"]),
                )
            conn.commit()
            evidence = _evidence_dict(
                conn.execute("SELECT * FROM evidence WHERE id=?", (existing["id"],)).fetchone()
            )
            message = (
                "复核通过：圈选片段整段仍对应原读数，证据已确认并按原区间、读数保存。"
                if ok
                else f"未通过复核：{text} 该片段保留为待核，请重新圈选。"
            )
    else:
        cur = conn.execute(
            """
            INSERT INTO evidence
                (quarter_id, query_reading, hit_start, hit_end, seg_start, seg_end,
                 status, mismatch_json, mismatch_text, confirmed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                quarter_id, reading_v, hs, he, ss, se, status,
                mismatch_json, text or None, stamp if ok else None,
            ),
        )
        conn.commit()
        evidence = _evidence_dict(
            conn.execute("SELECT * FROM evidence WHERE id=?", (cur.lastrowid,)).fetchone()
        )
        message = (
            "确认通过：圈选片段整段与原读数一致，证据已保存。"
            if ok
            else f"未通过复核：{text} 已保留为待核，请重新圈选。"
        )

    return {
        "evidence": evidence,
        "status": evidence["status"],
        "duplicate": duplicate,
        "valid": ok,
        "message": message,
    }
