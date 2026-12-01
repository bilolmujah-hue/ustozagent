# Sinf nazorat — server (FastAPI + WebSocket + Telegram bot), Railway uchun.
# Faqat server/, shared/, panel/ kiradi (agent kodi va testlar konteynerga kerak emas).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Tashkent \
    DATABASE_PATH=/data/sinf.db \
    PORT=8080

WORKDIR /app
COPY server/requirements.txt server/requirements.txt
RUN pip install -r server/requirements.txt

COPY shared/ shared/
COPY server/ server/
COPY panel/ panel/

EXPOSE 8080
# Railway PORT ni beradi; bitta jarayon, bitta worker (jonli holat xotirada).
# --timeout-graceful-shutdown: redeploy da WebSocketlar yopilib, bot polling to'xtashiga vaqt.
CMD ["sh", "-c", "exec uvicorn server.main:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1 --timeout-graceful-shutdown 10 --no-server-header"]
