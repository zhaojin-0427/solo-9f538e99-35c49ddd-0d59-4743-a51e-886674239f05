"""篮球比赛钟的离散整秒计时引擎。

时间模型（与前端“按画面整秒录入”严格对应）
-------------------------------------------
* 视频画面按整秒划分为若干“秒槽” ``s = 0, 1, 2, ...``，秒槽 ``s`` 对应
  视频时间区间 ``[s, s+1)``，也就是播放器 currentTime 向下取整得到的那一帧。
* 第 0 秒（开局画面）的初始状态为：剩余秒数 = 开局填入的 ``initial_remaining``，
  且**默认停表**。
* 从秒槽 ``s`` 推进到 ``s+1`` 时，若 ``s`` 槽处于走表且剩余 > 0，则读数减 1；
  减到 0 时自动停住（到零停表）。停表期间读数不变。
* 标记挂在某个整秒 ``sec`` 上，按录入顺序（数据库 id）作用于该秒槽的状态：
  - ``start`` 开表：该秒槽起进入走表；
  - ``stop`` 停表：该秒槽起停止；
  - ``adjust`` 拨表：仅允许在停表状态下录入，把该秒槽读数改为填入的剩余秒数。

因此一次“开表”所在的整秒画面仍显示开表前的读数，下一个整秒才减一，
与技术台实际操作一致。查询某个剩余秒数时，枚举全部秒槽，把读数等于该值的
**连续秒槽**合并成命中区间；停表长区间、走表单秒、拨表后重现都会被列出。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

MARKER_KINDS = ("start", "stop", "adjust")
KIND_LABELS = {
    "start": "开表",
    "stop": "停表",
    "adjust": "拨表",
}

MAX_REMAINING = 24 * 3600  # 剩余秒数的合理性上限（24 小时）


class ClockError(ValueError):
    """计时规则校验失败，message 可直接展示给裁判。"""


@dataclass(frozen=True)
class Slot:
    sec: int
    remaining: int
    running: bool

    def as_dict(self) -> dict[str, int | bool]:
        return {"sec": self.sec, "remaining": self.remaining, "running": self.running}


def coerce_nonneg_int(value: Any, field: str = "秒数", *, max_value: int = MAX_REMAINING) -> int:
    """把表单/JSON 入参严格转成非负整数（拒绝 12.5 之类的整秒以外读数）。"""
    if isinstance(value, bool):
        raise ClockError(f"{field}必须是整数")
    if isinstance(value, int):
        result = value
    elif isinstance(value, str) and value.strip().lstrip("+").isdigit():
        result = int(value.strip())
    elif isinstance(value, float) and value.is_integer():
        result = int(value)
    else:
        raise ClockError(f"{field}必须是非负整数（按画面整秒录入）")
    if result < 0:
        raise ClockError(f"{field}不能为负数")
    if result > max_value:
        raise ClockError(f"{field}超出允许范围（最大 {max_value}）")
    return result


def last_slot_of_duration(duration: float | int | None) -> int:
    """视频时长对应的最后一个有效整秒槽下标。

    duration=60.0 -> 秒槽 0..59（共 60 个整秒画面）；
    duration=60.5 -> 秒槽 0..60（第 60 槽覆盖 [60,60.5)）。
    """
    if duration is None:
        return 0
    try:
        d = float(duration)
    except (TypeError, ValueError):
        return 0
    if d <= 0:
        return 0
    return max(0, math.ceil(d) - 1)


def _ordered_markers(markers: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """按 (sec, id) 排序；没有 id 的（校验中的新标记除外，不会传入本函数分组）保持稳定。"""
    return sorted(markers, key=lambda m: (int(m["sec"]), int(m.get("id") or 0)))


def build_slots(
    initial_remaining: int,
    markers: Sequence[Mapping[str, Any]],
    last_sec: int,
) -> list[Slot]:
    """计算秒槽 0..last_sec 的读数与走表状态。

    markers 中可包含 sec 大于 last_sec 的标记，它们不会影响本次计算。
    """
    initial = coerce_nonneg_int(initial_remaining, "开局剩余秒数")
    if last_sec < 0:
        raise ClockError("整秒下标不能为负")

    by_sec: dict[int, list[Mapping[str, Any]]] = {}
    for m in markers:
        sec = int(m["sec"])
        if 0 <= sec <= last_sec:
            by_sec.setdefault(sec, []).append(m)
    for sec in by_sec:
        by_sec[sec].sort(key=lambda m: int(m.get("id") or 0))

    slots: list[Slot] = []
    remaining = initial
    running = False

    for sec in range(last_sec + 1):
        if sec > 0:
            # 从上一秒槽推进：走表每秒减一，到零停住
            if running:
                if remaining > 0:
                    remaining -= 1
                    if remaining == 0:
                        running = False
                else:
                    running = False

        # 作用于当前整秒画面的标记（同秒按录入先后）
        for m in by_sec.get(sec, ()):
            kind = m["kind"]
            if kind == "start":
                # 到零后自动停住，此时开表无意义
                running = remaining > 0
            elif kind == "stop":
                running = False
            elif kind == "adjust":
                remaining = coerce_nonneg_int(m.get("remaining"), "拨表剩余秒数")
                running = False
            else:
                raise ClockError(f"未知标记类型：{kind!r}")

        slots.append(Slot(sec=sec, remaining=remaining, running=running))

    return slots


def state_at(
    initial_remaining: int,
    markers: Sequence[Mapping[str, Any]],
    sec: int,
) -> Slot:
    """取第 sec 秒槽在“已有标记”作用后的状态（用于新标记录入校验）。"""
    sec = int(sec)
    if sec < 0:
        raise ClockError("整秒下标不能为负")
    return build_slots(initial_remaining, markers, sec)[sec]


def validate_new_marker(
    initial_remaining: int,
    existing_markers: Sequence[Mapping[str, Any]],
    kind: str,
    sec: int,
    remaining: int | None,
    duration: float | int | None,
) -> Slot:
    """校验一条待录入标记是否符合规则，返回该秒槽录入前的状态。

    * sec 必须落在视频整秒范围内；
    * 拨表只能在停表时办理；
    * 到零停住后不允许直接开表（需先拨表）。
    """
    if kind not in MARKER_KINDS:
        raise ClockError(f"标记类型必须是 {('/'.join(MARKER_KINDS))} 之一")
    sec = coerce_nonneg_int(sec, "画面整秒", max_value=10**9)
    horizon = last_slot_of_duration(duration)
    # duration 未知时，至少允许录入到已有标记之后
    if duration is None:
        horizon = max([horizon] + [int(m["sec"]) for m in existing_markers] + [sec])
    if sec > horizon:
        raise ClockError(f"第 {sec} 秒超出视频范围（视频最后整秒为第 {horizon} 秒）")

    current = state_at(initial_remaining, existing_markers, sec)

    if kind == "adjust":
        if remaining is None:
            raise ClockError("拨表必须填写拨表后的剩余秒数")
        coerce_nonneg_int(remaining, "拨表剩余秒数")
        if current.running:
            raise ClockError(
                f"拨表只能在停表时办理：第 {sec} 秒画面仍在走表（当前读数 {current.remaining} 秒）。"
                "请先录入“停表”，再录入拨表。"
            )
    elif kind == "start":
        if current.remaining <= 0:
            raise ClockError("比赛钟已走到 0 并自动停住，不能开表；请先拨表设置剩余秒数")
    return current


def _interval_origin(
    interval_start: int,
    slots: Sequence[Slot],
    markers: Sequence[Mapping[str, Any]],
) -> str:
    """判定命中区间的来源，用于界面标注“开局/停表/拨表重现/走表/到零”。"""
    at_start = [m for m in markers if int(m["sec"]) == interval_start]
    kinds = {m["kind"] for m in at_start}
    slot = slots[interval_start]
    if "adjust" in kinds:
        return "adjust"
    if interval_start == 0 and not kinds:
        return "opening"
    if slot.remaining == 0:
        return "zero"
    if "stop" in kinds:
        return "stop"
    if slot.running:
        return "running"
    return "stopped"


ORIGIN_LABELS = {
    "opening": "开局停表",
    "stop": "停表区间",
    "adjust": "拨表重现",
    "running": "走表瞬间",
    "zero": "到零停住",
    "stopped": "停表区间",
}


def find_intervals(
    initial_remaining: int,
    markers: Sequence[Mapping[str, Any]],
    reading: int,
    duration: float | int | None,
) -> list[dict[str, Any]]:
    """枚举全部读数等于 ``reading`` 的连续画面区间。

    返回按时间升序的区间列表，每项：
    ``{reading, start_sec, end_sec, slot_count, running, origin, origin_label}``。
    区间为闭区间秒槽；回放时播放视频时间 ``[start_sec, end_sec+1)``。
    """
    reading = coerce_nonneg_int(reading, "查询剩余秒数")
    horizon = last_slot_of_duration(duration)
    if duration is None:
        horizon = max([horizon] + [int(m["sec"]) for m in markers])
    slots = build_slots(initial_remaining, markers, horizon)
    ordered = _ordered_markers(markers)

    intervals: list[dict[str, Any]] = []
    i = 0
    while i < len(slots):
        if slots[i].remaining != reading:
            i += 1
            continue
        j = i
        while j + 1 < len(slots) and slots[j + 1].remaining == reading:
            j += 1
        origin = _interval_origin(i, slots, ordered)
        intervals.append(
            {
                "reading": reading,
                "start_sec": i,
                "end_sec": j,
                "slot_count": j - i + 1,
                "running_at_start": slots[i].running,
                "origin": origin,
                "origin_label": ORIGIN_LABELS[origin],
            }
        )
        i = j + 1
    return intervals


def timeline(
    initial_remaining: int,
    markers: Sequence[Mapping[str, Any]],
    duration: float | int | None,
) -> dict[str, Any]:
    """返回整段视频的逐秒状态，供前端时间轴绘制与当前读数显示。"""
    horizon = last_slot_of_duration(duration)
    if duration is None:
        horizon = max([horizon] + [int(m["sec"]) for m in markers])
    slots = build_slots(initial_remaining, markers, horizon)
    return {
        "last_sec": horizon,
        "duration": float(duration) if duration is not None else horizon + 1,
        "slots": [s.as_dict() for s in slots],
    }


def validate_segment(
    initial_remaining: int,
    markers: Sequence[Mapping[str, Any]],
    seg_start: int,
    seg_end: int,
    expected_reading: int,
    duration: float | int | None,
) -> tuple[bool, list[dict[str, Any]], str]:
    """确认保存时按“当前生效的计时”复核圈选片段整段是否仍对应原读数。

    返回 (是否通过, 不一致明细, 中文说明)。
    """
    seg_start = coerce_nonneg_int(seg_start, "片段起秒", max_value=10**9)
    seg_end = coerce_nonneg_int(seg_end, "片段止秒", max_value=10**9)
    expected_reading = coerce_nonneg_int(expected_reading, "原读数")
    if seg_start > seg_end:
        raise ClockError("片段起秒不能晚于止秒")

    horizon = last_slot_of_duration(duration)
    if duration is None:
        horizon = max([horizon] + [int(m["sec"]) for m in markers] + [seg_end])
    if seg_end > horizon:
        return False, [
            {
                "sec": seg_end,
                "expected": expected_reading,
                "actual": None,
                "reason": "out_of_range",
            }
        ], f"圈选片段超出视频整秒范围（最后整秒为第 {horizon} 秒），请重新选择"

    slots = build_slots(initial_remaining, markers, horizon)
    mismatches: list[dict[str, Any]] = []
    for sec in range(seg_start, seg_end + 1):
        slot = slots[sec]
        if slot.remaining != expected_reading:
            mismatches.append(
                {
                    "sec": sec,
                    "expected": expected_reading,
                    "actual": slot.remaining,
                    "running": slot.running,
                    "reason": "reading_mismatch",
                }
            )

    if not mismatches:
        return True, [], ""

    first = mismatches[0]
    if first["reason"] == "out_of_range":
        text = "圈选片段超出视频范围，请重新选择"
    else:
        text = (
            f"原片段不能整段对应原读数 {expected_reading} 秒："
            f"第 {first['sec']} 秒画面当前读数为 {first['actual']} 秒"
            f"（共 {len(mismatches)} 个整秒不一致），请重新圈选"
        )
    return False, mismatches, text


def fmt_clock_sec(sec: int) -> str:
    """整秒下标格式化为 m:ss（用于界面与区间标签）。"""
    sec = int(sec)
    sign = "-" if sec < 0 else ""
    sec = abs(sec)
    return f"{sign}{sec // 60}:{sec % 60:02d}"
