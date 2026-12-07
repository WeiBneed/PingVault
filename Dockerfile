# ==============================================================================
# SubRadar V1.0 Multi-Stage Single-Container Dockerfile (Engineering Spec §11.3)
# Stage 1: Build Vue 3 + TypeScript + Tailwind SPA static bundle
# Stage 2: Python 3.11 runtime with tzdata & ca-certificates + single-worker Uvicorn
# ==============================================================================

# ---------- Stage 1: Frontend Static Build ----------
FROM node:20-alpine AS frontend-builder

WORKDIR /frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build


# ---------- Stage 2: Full-Stack Single-Port Runtime ----------
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai \
    SUBRADAR_TIMEZONE=Asia/Shanghai \
    SUBRADAR_DATA_DIR=/app/data \
    PORT=8000

# 必装 tzdata（保障 Asia/Shanghai 每日 00:05 / 09:00 调度准确）与 ca-certificates（保障公网 HTTPS / RDAP / TLS 探测根证书完整）
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata ca-certificates \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime \
    && echo "$TZ" > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./
COPY --from=frontend-builder /frontend/dist /app/static

RUN mkdir -p /app/data/uploads /app/data/logs

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; port = os.environ.get('PORT', '8000'); urllib.request.urlopen(f'http://127.0.0.1:{port}/api/v1/health', timeout=4).read()" || exit 1

# 硬性红线：启动前自动执行 alembic upgrade head，且强制 --workers 1 严防进程内 APScheduler 多实例并发重复巡检！
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
