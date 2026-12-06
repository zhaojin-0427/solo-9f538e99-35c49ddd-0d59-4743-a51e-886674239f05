"""HTTP API 与页面端到端测试（Flask test client + 临时数据目录）。"""

import json

from conftest import add_marker, upload_quarter


DEMO_SCRIPT = [
    ("start", 3, None),
    ("stop", 20, None),
    ("adjust", 30, 90),
    ("start", 32, None),
    ("stop", 45, None),
    ("adjust", 50, 66),
    ("adjust", 55, 103),
    ("start", 60, None),
    ("stop", 70, None),
]


def seed_script(client, qid):
    for kind, sec, rem in DEMO_SCRIPT:
        resp = add_marker(client, qid, kind, sec, rem)
        assert resp.status_code == 201, resp.get_data(as_text=True)


def test_healthz_and_index_page(client):
    assert client.get("/healthz").get_json()["ok"] is True
    resp = client.get("/")
    assert resp.status_code == 200
    assert "上传一节原片" in resp.get_data(as_text=True)


def test_upload_form_redirects_and_quarter_page_renders(client):
    data = {
        "title": "表单上传节",
        "initial_remaining": "720",
        "duration": "12.5",
        "video": (__import__("io").BytesIO(b"mp4-bytes"), "form.mp4", "video/mp4"),
    }
    resp = client.post("/quarters", data=data)
    assert resp.status_code == 302
    qid = int(resp.headers["Location"].rstrip("/").split("/")[-1])

    page = client.get(f"/quarters/{qid}")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "表单上传节" in html
    assert "__INITIAL__" in html
    assert "/media/quarters/%d/" % qid in html

    detail = client.get(f"/api/quarters/{qid}").get_json()
    assert detail["quarter"]["initial_remaining"] == 720
    assert detail["quarter"]["duration"] == 12.5


def test_video_range_request_served(client):
    content = b"0123456789ABCDEF" * 10  # 160 bytes
    qid = upload_quarter(client, duration=16.0, content=content, filename="range.mp4")
    q = client.get(f"/api/quarters/{qid}").get_json()["quarter"]
    url = f"/media/quarters/{qid}/{q['stored_name']}"

    full = client.get(url)
    assert full.status_code == 200
    assert full.headers["Accept-Ranges"] == "bytes"
    assert full.data == content

    part = client.get(url, headers={"Range": "bytes=10-29"})
    assert part.status_code == 206
    assert part.data == content[10:30]
    assert part.headers["Content-Range"] == "bytes 10-29/160"
    assert part.headers["Content-Length"] == "20"

    suffix = client.get(url, headers={"Range": "bytes=-16"})
    assert suffix.status_code == 206
    assert suffix.data == content[-16:]

    bad = client.get(url, headers={"Range": "bytes=9999-"})
    assert bad.status_code == 416


def test_marker_rules_enforced_by_api(client):
    qid = upload_quarter(client, initial=600, duration=60.0)

    # 开局默认停表：第 5 秒直接拨表合法
    r = add_marker(client, qid, "adjust", 5, 300)
    assert r.status_code == 201
    assert r.get_json()["marker"]["remaining"] == 300

    # 第 6 秒开表（第 5 秒拨表后处于停表），第 7 秒处于走表
    assert add_marker(client, qid, "start", 6).status_code == 201

    # 走表时拨表被拒（服务端强制，前端也有预检）
    blocked = add_marker(client, qid, "adjust", 7, 250)
    assert blocked.status_code == 400
    assert "拨表只能在停表时办理" in blocked.get_json()["error"]

    # 同一整秒先停表、再拨表：按录入顺序生效，均合法
    assert add_marker(client, qid, "stop", 7).status_code == 201
    ok = add_marker(client, qid, "adjust", 7, 200)
    assert ok.status_code == 201

    # 越界秒数
    out = add_marker(client, qid, "stop", 999)
    assert out.status_code == 400
    assert "超出视频范围" in out.get_json()["error"]

    # 非法剩余秒数（非整数）
    bad = add_marker(client, qid, "adjust", 8, "12.5")
    assert bad.status_code == 400

    timeline = client.get(f"/api/quarters/{qid}/timeline").get_json()
    assert timeline["last_sec"] == 59
    slot7 = timeline["slots"][7]
    # 第 7 秒：先走表减一到 299，停表后再拨到 200，最终停表
    assert slot7["remaining"] == 200 and slot7["running"] is False
    # 第 6 秒开表所在画面仍为拨表后的 300
    assert timeline["slots"][6]["remaining"] == 300
    assert timeline["slots"][6]["running"] is True


def test_delete_marker_recomputes(client):
    qid = upload_quarter(client, initial=120, duration=90.0)
    seed_script(client, qid)
    markers = client.get(f"/api/quarters/{qid}").get_json()["markers"]
    adjust50 = [m for m in markers if m["kind"] == "adjust" and m["sec"] == 50][0]

    ivs = client.get(f"/api/quarters/{qid}/intervals?reading=77").get_json()["intervals"]
    assert [(i["start_sec"], i["end_sec"]) for i in ivs] == [(45, 49)]

    assert client.delete(f"/api/quarters/{qid}/markers/{adjust50['id']}").status_code == 200
    ivs = client.get(f"/api/quarters/{qid}/intervals?reading=77").get_json()["intervals"]
    assert [(i["start_sec"], i["end_sec"]) for i in ivs] == [(45, 54)]


def test_query_lists_all_contiguous_intervals_including_recurrence(client):
    qid = upload_quarter(client, initial=120, duration=90.0)
    seed_script(client, qid)

    resp = client.get(f"/api/quarters/{qid}/intervals?reading=103")
    assert resp.status_code == 200
    ivs = resp.get_json()["intervals"]
    assert [(i["start_sec"], i["end_sec"]) for i in ivs] == [(20, 29), (55, 60)]
    assert ivs[0]["origin_label"] == "停表区间"
    assert ivs[1]["origin_label"] == "拨表重现"

    bad = client.get(f"/api/quarters/{qid}/intervals?reading=abc")
    assert bad.status_code == 400


def test_evidence_confirm_pending_idempotent_and_reselect(client):
    qid = upload_quarter(client, initial=120, duration=90.0)
    seed_script(client, qid)

    def save(payload):
        return client.post(f"/api/quarters/{qid}/evidence", json=payload)

    # 1) 正常确认：[22,26] 整段对应原读数 103
    payload_ok = {"reading": 103, "hit_start": 20, "hit_end": 29,
                   "seg_start": 22, "seg_end": 26}
    r1 = save(payload_ok)
    assert r1.status_code == 200
    body1 = r1.get_json()
    assert body1["status"] == "confirmed" and body1["duplicate"] is False
    eid = body1["evidence"]["id"]

    # 2) 重复确认只记一次：同一 key 返回同一条记录
    r2 = save(payload_ok)
    body2 = r2.get_json()
    assert body2["duplicate"] is True
    assert body2["evidence"]["id"] == eid
    detail = client.get(f"/api/quarters/{qid}").get_json()
    same_key = [e for e in detail["evidence"]
                if e["query_reading"] == 103 and e["seg_start"] == 22 and e["seg_end"] == 26]
    assert len(same_key) == 1 and same_key[0]["status"] == "confirmed"

    # 3) 保存时刻计时已变（第 50 秒拨表），旧片段 [48,52] 不再整段对应 77 -> 待核
    payload_pending = {"reading": 77, "hit_start": 45, "hit_end": 54,
                       "seg_start": 48, "seg_end": 52}
    r3 = save(payload_pending)
    body3 = r3.get_json()
    assert body3["status"] == "pending" and body3["valid"] is False
    assert "第 50 秒" in body3["message"] and "重新圈选" in body3["message"]
    pid = body3["evidence"]["id"]
    assert body3["evidence"]["mismatch"] is not None

    # 4) 结构校验：片段必须在命中区间内
    r4 = save({"reading": 77, "hit_start": 45, "hit_end": 49,
               "seg_start": 40, "seg_end": 46})
    assert r4.status_code == 400
    assert "命中区间" in r4.get_json()["error"]

    # 5) 裁判重新圈选当前真实命中片段 [45,49] -> 新证据确认
    r5 = save({"reading": 77, "hit_start": 45, "hit_end": 49,
               "seg_start": 45, "seg_end": 49})
    body5 = r5.get_json()
    assert body5["status"] == "confirmed"
    assert body5["evidence"]["id"] != pid

    # 6) 修正计时（删除第 50 秒拨表）后，原待核记录再次保存同一 key -> 原地转确认
    markers = client.get(f"/api/quarters/{qid}").get_json()["markers"]
    adjust50 = [m for m in markers if m["kind"] == "adjust" and m["sec"] == 50][0]
    client.delete(f"/api/quarters/{qid}/markers/{adjust50['id']}")
    r6 = save(payload_pending)
    body6 = r6.get_json()
    assert body6["status"] == "confirmed"
    assert body6["evidence"]["id"] == pid
    assert body6["evidence"]["confirmed_at"]

    # 7) 删除证据
    assert client.delete(f"/api/evidence/{eid}").status_code == 200
    assert client.delete(f"/api/evidence/{eid}").status_code == 404


def test_demo_seed_creates_full_demo_and_is_idempotent(client):
    r = client.post("/api/demo/seed")
    assert r.status_code == 201, r.get_data(as_text=True)
    first = r.get_json()
    qid = first["quarter_id"]
    assert first["confirmed_evidence_id"] and first["pending_evidence_id"]

    detail = client.get(f"/api/quarters/{qid}").get_json()
    assert len(detail["markers"]) == 9
    statuses = {e["status"] for e in detail["evidence"]}
    assert statuses == {"confirmed", "pending"}

    # 演示视频可 Range 播放
    q = detail["quarter"]
    url = f"/media/quarters/{qid}/{q['stored_name']}"
    pr = client.get(url, headers={"Range": "bytes=0-1023"})
    assert pr.status_code == 206 and len(pr.data) == 1024

    # 再次载入幂等返回同一演示节次
    r2 = client.post("/api/demo/seed")
    assert r2.status_code == 200
    assert r2.get_json()["quarter_id"] == qid and r2.get_json()["already"] is True

    # 首页出现演示节次
    html = client.get("/").get_data(as_text=True)
    assert "内置演示" in html


def test_delete_quarter_removes_row(client):
    qid = upload_quarter(client)
    assert client.delete(f"/api/quarters/{qid}").status_code == 200
    assert client.get(f"/api/quarters/{qid}").status_code == 404
    assert client.delete(f"/api/quarters/{qid}").status_code == 404
