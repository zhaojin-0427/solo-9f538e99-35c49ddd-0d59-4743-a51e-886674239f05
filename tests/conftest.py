"""pytest 公共夹具：每个测试使用独立临时 DATA_DIR。"""

import io
import os
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# 避免导入 app.server 时在仓库 data/ 下创建全局库
os.environ.setdefault("DATA_DIR", "/tmp/clock-review-pytest-global")

from app.server import create_app  # noqa: E402


@pytest.fixture()
def app(tmp_path):
    application = create_app(data_dir=tmp_path / "data")
    application.testing = True
    return application


@pytest.fixture()
def client(app):
    return app.test_client()


def upload_quarter(client, *, initial=600, duration=120.0, title="测试节次",
                   filename="quarter.mp4", content=b"FAKEMP4-CONTENT-" + b"0" * 200):
    """通过 multipart API 上传一个节次，返回 quarter_id。"""
    data = {
        "title": title,
        "initial_remaining": str(initial),
        "duration": str(duration),
        "video": (io.BytesIO(content), filename, "video/mp4"),
    }
    resp = client.post("/api/quarters", data=data)
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["quarter"]["id"]


def add_marker(client, qid, kind, sec, remaining=None):
    body = {"kind": kind, "sec": sec}
    if remaining is not None:
        body["remaining"] = remaining
    return client.post(f"/api/quarters/{qid}/markers", json=body)
