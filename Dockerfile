FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/app/data \
    HOST=0.0.0.0 \
    PORT=8000

WORKDIR /app

# 先装依赖，利用 Docker 层缓存
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 拷贝应用代码与前端资源（内置演示片段随镜像发布）
COPY app ./app
COPY templates ./templates
COPY static ./static

RUN mkdir -p /app/data/uploads

EXPOSE 8000

# SQLite 与上传原片通过 compose 命名卷持久化到 /app/data
VOLUME ["/app/data"]

# 容器内用 gunicorn 承载 Flask WSGI 应用；本地开发也可直接 python -m app.server
CMD ["gunicorn", "-w", "2", "-k", "sync", "-b", "0.0.0.0:8000", "--timeout", "600", "--graceful-timeout", "30", "--access-logfile", "-", "--error-logfile", "-", "app.server:app"]
