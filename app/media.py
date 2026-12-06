"""支持 HTTP Range（206）的视频发送，保证浏览器任意拖动/回放流畅。"""

from __future__ import annotations

import mimetypes
import os
import re
from pathlib import Path

from flask import Response, request

_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)$")


def _iter_chunks(path: Path, start: int, length: int, chunk_size: int = 1 << 20):
    remaining = length
    with open(path, "rb") as fh:
        fh.seek(start)
        while remaining > 0:
            chunk = fh.read(min(chunk_size, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def send_video(path: str | Path, download_name: str | None = None) -> Response:
    path = Path(path)
    if not path.is_file():
        return Response("video not found", status=404)

    size = path.stat().st_size
    mime = mimetypes.guess_type(str(path))[0] or "video/mp4"
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=0"}
    if download_name:
        # 内联播放为主，文件名仅在另存时使用
        headers["Content-Disposition"] = f'inline; filename="{download_name}"'

    range_header = request.headers.get("Range")
    if not range_header:
        return Response(
            _iter_chunks(path, 0, size),
            status=200,
            mimetype=mime,
            headers={**headers, "Content-Length": str(size)},
        )

    match = _RANGE_RE.match(range_header.strip())
    if not match:
        return Response("Invalid Range header", status=416, headers={"Content-Range": f"bytes */{size}"})

    start_s, end_s = match.group(1), match.group(2)
    if start_s == "" and end_s != "":
        # 后缀范围 bytes=-N：最后 N 字节
        suffix = int(end_s)
        start = max(0, size - suffix)
        end = size - 1
    else:
        start = int(start_s or 0)
        end = int(end_s) if end_s else size - 1

    if start >= size or start < 0 or end < start:
        return Response("Range not satisfiable", status=416,
                        headers={"Content-Range": f"bytes */{size}"})
    end = min(end, size - 1)
    length = end - start + 1

    return Response(
        _iter_chunks(path, start, length),
        status=206,
        mimetype=mime,
        headers={
            **headers,
            "Content-Range": f"bytes {start}-{end}/{size}",
            "Content-Length": str(length),
        },
    )
