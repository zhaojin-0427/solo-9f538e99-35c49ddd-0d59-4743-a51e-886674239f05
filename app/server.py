"""篮球技术台 · 单节回看 Flask 应用。

启动：
    python -m app.server                 # 本地直接运行（默认 127.0.0.1:8000）
    docker compose up --build            # 容器演示（见 docker-compose.yml）
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any

from flask import (
    Flask,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from . import clock, services
from .config import BASE_DIR, resolve_data_dir
from .db import close_db, get_db, init_db
from .media import send_video
from .seed import DEMO_ASSET_NAME, seed_demo_quarter

VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".m4v", ".ogv", ".ogg", ".mkv"}
MAX_UPLOAD_BYTES = 4 * 1024**3  # 单节原片可能较大，放宽到 4GB


def create_app(data_dir: str | Path | None = None) -> Flask:
    data_path = resolve_data_dir(data_dir)
    db_path = data_path / "clock_review.db"
    upload_dir = data_path / "uploads"
    init_db(db_path)

    app = Flask(__name__, template_folder=str(BASE_DIR / "templates"),
                static_folder=str(BASE_DIR / "static"))
    app.config.update(
        DATA_DIR=str(data_path),
        DB_PATH=str(db_path),
        UPLOAD_DIR=str(upload_dir),
        MAX_CONTENT_LENGTH=MAX_UPLOAD_BYTES,
        JSON_AS_ASCII=False,
    )
    app.teardown_appcontext(close_db)

    # ------------------------------------------------------------------ 错误处理
    @app.errorhandler(clock.ClockError)
    def handle_clock_error(exc: clock.ClockError):
        if request.path.startswith("/api/"):
            return jsonify({"error": str(exc)}), 400
        return render_template("error.html", message=str(exc)), 400

    @app.errorhandler(404)
    def handle_404(exc):
        if request.path.startswith("/api/"):
            return jsonify({"error": "资源不存在"}), 404
        return render_template("error.html", message="页面不存在"), 404

    @app.errorhandler(413)
    def handle_413(exc):
        return jsonify({"error": f"上传文件过大（上限 {MAX_UPLOAD_BYTES // (1024**3)}GB）"}), 413

    @app.errorhandler(KeyError)
    def handle_key_error(exc: KeyError):
        return jsonify({"error": f"资源不存在：{exc.args[0]}"}), 404

    # ------------------------------------------------------------------ 页面
    @app.get("/healthz")
    def healthz():
        return jsonify({"ok": True, "service": "basketball-clock-review"})

    @app.get("/")
    def index():
        conn = get_db()
        quarters = [dict(r) for r in services.list_quarters(conn)]
        return render_template("index.html", quarters=quarters,
                               default_initial=600,
                               demo_asset_available=(BASE_DIR / "static" / "demo" / DEMO_ASSET_NAME).is_file())

    @app.get("/quarters/<int:quarter_id>")
    def quarter_page(quarter_id: int):
        conn = get_db()
        q = services.get_quarter(conn, quarter_id)
        if q is None:
            abort(404)
        markers = services.marker_dicts(conn, quarter_id)
        evidence = services.list_evidence(conn, quarter_id)
        initial = {
            "quarter": dict(q),
            "markers": markers,
            "evidence": evidence,
        }
        return render_template("quarter.html", initial=initial)

    # ------------------------------------------------------------------ 上传
    def _save_upload() -> dict[str, Any]:
        upload = request.files.get("video")
        if upload is None or not upload.filename:
            raise clock.ClockError("请选择本节原片视频文件")
        original_name = Path(upload.filename).name
        ext = Path(original_name).suffix.lower()
        if ext not in VIDEO_EXTENSIONS:
            # 允许无扩展名或非常规封装，但浏览器能否播放取决于编码
            ext = ext if ext else ".mp4"
        stored_name = f"{uuid.uuid4().hex}{ext}"
        target = Path(app.config["UPLOAD_DIR"]) / stored_name
        upload.save(target)
        size = target.stat().st_size

        title = (request.form.get("title") or "").strip() or f"节次回看 {__import__('datetime').datetime.now():%m-%d %H:%M}"
        initial_raw = request.form.get("initial_remaining", "600")
        initial = clock.coerce_nonneg_int(initial_raw if initial_raw != "" else 600, "开局剩余秒数")
        duration_raw = request.form.get("duration")
        duration: float | None = None
        if duration_raw:
            try:
                duration = float(duration_raw)
                if duration < 0:
                    duration = None
            except ValueError:
                duration = None
        mime = upload.mimetype or "video/mp4"
        if not mime.startswith("video/"):
            mime = "video/mp4"

        conn = get_db()
        qid = services.create_quarter(
            conn, title=title, initial_remaining=initial, duration=duration,
            original_name=original_name, stored_name=stored_name, mime=mime, size=size,
        )
        return {"id": qid, "stored_name": stored_name, "original_name": original_name}

    @app.post("/quarters")
    def upload_form():
        created = _save_upload()
        return redirect(url_for("quarter_page", quarter_id=created["id"]))

    @app.post("/api/quarters")
    def api_create_quarter():
        created = _save_upload()
        conn = get_db()
        q = services.get_quarter(conn, created["id"])
        payload = {
            "quarter": dict(q),
            "markers": services.marker_dicts(conn, created["id"]),
            "evidence": services.list_evidence(conn, created["id"]),
        }
        resp = jsonify(payload)
        resp.status_code = 201
        resp.headers["Location"] = url_for("quarter_page", quarter_id=created["id"])
        return resp

    @app.get("/api/quarters")
    def api_list_quarters():
        conn = get_db()
        return jsonify({"quarters": [dict(r) for r in services.list_quarters(conn)]})

    @app.get("/api/quarters/<int:quarter_id>")
    def api_quarter_detail(quarter_id: int):
        conn = get_db()
        q = services.get_quarter(conn, quarter_id)
        if q is None:
            abort(404)
        return jsonify({
            "quarter": dict(q),
            "markers": services.marker_dicts(conn, quarter_id),
            "evidence": services.list_evidence(conn, quarter_id),
        })

    @app.post("/api/quarters/<int:quarter_id>/meta")
    def api_update_meta(quarter_id: int):
        data = request.get_json(silent=True) or {}
        conn = get_db()
        try:
            q = services.update_quarter_meta(
                conn, quarter_id,
                title=data.get("title"),
                duration=data.get("duration"),
                initial_remaining=data.get("initial_remaining"),
            )
        except KeyError:
            abort(404)
        return jsonify({"quarter": dict(q)})

    @app.delete("/api/quarters/<int:quarter_id>")
    def api_delete_quarter(quarter_id: int):
        conn = get_db()
        ok = services.delete_quarter(conn, quarter_id, Path(app.config["UPLOAD_DIR"]))
        if not ok:
            abort(404)
        return jsonify({"ok": True})

    # ------------------------------------------------------------------ 标记
    @app.post("/api/quarters/<int:quarter_id>/markers")
    def api_add_marker(quarter_id: int):
        data = request.get_json(silent=True) or {}
        conn = get_db()
        if services.get_quarter(conn, quarter_id) is None:
            abort(404)
        row = services.add_marker(
            conn, quarter_id,
            kind=data.get("kind"),
            sec=data.get("sec"),
            remaining=data.get("remaining"),
        )
        return jsonify({"marker": dict(row)}), 201

    @app.delete("/api/quarters/<int:quarter_id>/markers/<int:marker_id>")
    def api_delete_marker(quarter_id: int, marker_id: int):
        conn = get_db()
        if not services.delete_marker(conn, quarter_id, marker_id):
            abort(404)
        return jsonify({"ok": True})

    # ------------------------------------------------------------------ 查询/时间轴
    @app.get("/api/quarters/<int:quarter_id>/timeline")
    def api_timeline(quarter_id: int):
        conn = get_db()
        q = services.get_quarter(conn, quarter_id)
        if q is None:
            abort(404)
        markers = services.marker_dicts(conn, quarter_id)
        return jsonify(clock.timeline(q["initial_remaining"], markers, q["duration"]))

    @app.get("/api/quarters/<int:quarter_id>/intervals")
    def api_intervals(quarter_id: int):
        reading = request.args.get("reading", "")
        conn = get_db()
        q = services.get_quarter(conn, quarter_id)
        if q is None:
            abort(404)
        markers = services.marker_dicts(conn, quarter_id)
        intervals = clock.find_intervals(
            q["initial_remaining"], markers, reading, q["duration"]
        )
        return jsonify({
            "quarter_id": quarter_id,
            "reading": clock.coerce_nonneg_int(reading, "查询剩余秒数"),
            "intervals": intervals,
        })

    # ------------------------------------------------------------------ 证据
    @app.post("/api/quarters/<int:quarter_id>/evidence")
    def api_save_evidence(quarter_id: int):
        data = request.get_json(silent=True) or {}
        conn = get_db()
        if services.get_quarter(conn, quarter_id) is None:
            abort(404)
        result = services.save_evidence(
            conn,
            quarter_id=quarter_id,
            reading=data.get("reading"),
            hit_start=data.get("hit_start"),
            hit_end=data.get("hit_end"),
            seg_start=data.get("seg_start"),
            seg_end=data.get("seg_end"),
        )
        return jsonify(result), 200

    @app.delete("/api/evidence/<int:evidence_id>")
    def api_delete_evidence(evidence_id: int):
        conn = get_db()
        if not services.delete_evidence(conn, evidence_id):
            abort(404)
        return jsonify({"ok": True})

    # ------------------------------------------------------------------ 演示种子
    @app.post("/api/demo/seed")
    def api_demo_seed():
        asset = BASE_DIR / "static" / "demo" / DEMO_ASSET_NAME
        if not asset.is_file():
            return jsonify({
                "error": "内置演示视频缺失；可自行上传原片，或在仓库执行 "
                         "python tools/make_demo_video.py 生成演示片段。"
            }), 503
        conn = get_db()
        result = seed_demo_quarter(
            conn,
            upload_dir=Path(app.config["UPLOAD_DIR"]),
            asset_path=asset,
        )
        return jsonify(result), 201 if not result["already"] else 200

    # ------------------------------------------------------------------ 视频分发
    @app.get("/media/quarters/<int:quarter_id>/<path:name>")
    def media_video(quarter_id: int, name: str):
        conn = get_db()
        q = services.get_quarter(conn, quarter_id)
        if q is None or q["stored_name"] != name:
            abort(404)
        path = Path(app.config["UPLOAD_DIR"]) / q["stored_name"]
        return send_video(path, download_name=q["original_name"])

    return app


app = create_app(data_dir=os.environ.get("DATA_DIR"))


def main() -> None:
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    app.run(host=host, port=port, threaded=True)


if __name__ == "__main__":
    main()
