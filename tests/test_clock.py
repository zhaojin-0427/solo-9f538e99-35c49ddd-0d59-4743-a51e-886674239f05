"""计时引擎纯函数测试：整秒模型、状态机、区间枚举、片段复核。"""

from app.clock import (
    build_slots,
    find_intervals,
    last_slot_of_duration,
    validate_new_marker,
    validate_segment,
)

DEMO_INITIAL = 120
DEMO_MARKERS = [
    {"id": 1, "kind": "start", "sec": 3},
    {"id": 2, "kind": "stop", "sec": 20},
    {"id": 3, "kind": "adjust", "sec": 30, "remaining": 90},
    {"id": 4, "kind": "start", "sec": 32},
    {"id": 5, "kind": "stop", "sec": 45},
    {"id": 6, "kind": "adjust", "sec": 50, "remaining": 66},
    {"id": 7, "kind": "adjust", "sec": 55, "remaining": 103},
    {"id": 8, "kind": "start", "sec": 60},
    {"id": 9, "kind": "stop", "sec": 70},
]
DEMO_DURATION = 90.0


def test_last_slot_mapping():
    assert last_slot_of_duration(90.0) == 89
    assert last_slot_of_duration(60.5) == 60
    assert last_slot_of_duration(0) == 0
    assert last_slot_of_duration(None) == 0


def test_opening_is_stopped_with_initial_reading():
    slots = build_slots(600, [], 5)
    assert [s.remaining for s in slots] == [600] * 6
    assert all(not s.running for s in slots)


def test_running_decrements_one_per_second():
    markers = [{"id": 1, "kind": "start", "sec": 0}]
    slots = build_slots(100, markers, 5)
    # 开表所在秒槽仍显示 100，之后每秒减一
    assert [(s.sec, s.remaining, s.running) for s in slots] == [
        (0, 100, True), (1, 99, True), (2, 98, True), (3, 97, True), (4, 96, True), (5, 95, True)
    ]


def test_stop_freezes_reading_at_stop_second():
    markers = [
        {"id": 1, "kind": "start", "sec": 0},
        {"id": 2, "kind": "stop", "sec": 3},
    ]
    slots = build_slots(100, markers, 6)
    assert slots[3].remaining == 97 and slots[3].running is False
    # 秒槽 3..6（含停表所在秒）均冻结在 97
    assert [s.remaining for s in slots[3:]] == [97, 97, 97, 97]


def test_clock_stops_at_zero():
    markers = [{"id": 1, "kind": "start", "sec": 0}]
    slots = build_slots(2, markers, 3)
    assert [s.remaining for s in slots] == [2, 1, 0, 0]
    assert slots[2].running is False and slots[3].running is False


def test_adjust_only_allowed_when_stopped_and_same_second_order():
    # 开局默认停表 -> 第 5 秒拨表允许
    state = validate_new_marker(600, [], "adjust", 5, 300, 60.0)
    assert state.running is False

    # 先开表后，同秒拨表被拒
    running_markers = [{"id": 1, "kind": "start", "sec": 2}]
    try:
        validate_new_marker(600, running_markers, "adjust", 5, 300, 60.0)
        assert False, "走表时拨表应当被拒绝"
    except Exception as exc:
        assert "拨表只能在停表时办理" in str(exc)

    # 同一秒先停表（id 更小）再拨表：按录入顺序生效，允许
    same_sec = [
        {"id": 1, "kind": "start", "sec": 5},
        {"id": 2, "kind": "stop", "sec": 5},
    ]
    state = validate_new_marker(600, same_sec, "adjust", 5, 200, 60.0)
    assert state.running is False


def test_start_at_zero_rejected():
    markers = [{"id": 1, "kind": "start", "sec": 0}]
    # 初始 2 秒，走到第 2 秒已到零
    try:
        validate_new_marker(2, markers, "start", 2, None, 10.0)
        assert False
    except Exception as exc:
        assert "已走到 0" in str(exc)


def test_marker_sec_out_of_video_range():
    try:
        validate_new_marker(600, [], "stop", 999, None, 60.0)
        assert False
    except Exception as exc:
        assert "超出视频范围" in str(exc)


def test_demo_scenario_interval_enumeration():
    def ranges(reading):
        return [(iv["start_sec"], iv["end_sec"])
                for iv in find_intervals(DEMO_INITIAL, DEMO_MARKERS, reading, DEMO_DURATION)]

    # 开头默认停表 + 开表所在秒：120 连续命中 [0,3]
    assert ranges(120) == [(0, 3)]
    # 停表区间 [20,29] 与拨回 103 后重现 [55,60]
    assert ranges(103) == [(20, 29), (55, 60)]
    # 第 50 秒拨表后，77 只剩 [45,49]
    assert ranges(77) == [(45, 49)]
    assert ranges(66) == [(50, 54)]
    assert ranges(90) == [(30, 32)]
    assert ranges(89) == [(33, 33)]
    # 最后一次停表后的长区间到片尾
    assert ranges(93) == [(70, 89)]

    iv103 = find_intervals(DEMO_INITIAL, DEMO_MARKERS, 103, DEMO_DURATION)
    assert iv103[0]["origin"] == "stop"
    assert iv103[1]["origin"] == "adjust"
    assert iv103[0]["origin_label"] == "停表区间"
    assert iv103[1]["origin_label"] == "拨表重现"


def test_validate_segment_full_span_must_match_original_reading():
    ok, mismatches, text = validate_segment(
        DEMO_INITIAL, DEMO_MARKERS, 22, 26, 103, DEMO_DURATION)
    assert ok and mismatches == [] and text == ""

    ok, mismatches, text = validate_segment(
        DEMO_INITIAL, DEMO_MARKERS, 48, 52, 77, DEMO_DURATION)
    assert not ok
    secs = [(m["sec"], m["actual"]) for m in mismatches]
    assert secs == [(50, 66), (51, 66), (52, 66)]
    assert "请重新圈选" in text


def test_validate_segment_rejects_reversed_and_out_of_range():
    import pytest
    from app.clock import ClockError
    with pytest.raises(ClockError):
        validate_segment(120, DEMO_MARKERS, 10, 5, 120, 90.0)
    ok, _, text = validate_segment(120, DEMO_MARKERS, 88, 95, 93, 90.0)
    assert not ok and "超出视频整秒范围" in text
