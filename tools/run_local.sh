#!/usr/bin/env bash
# Lokal sinov: server + 5 ta soxta agent. Panel: http://127.0.0.1:8000/panel/
# DEV_TEACHER_BYPASS faqat localhost uchun ishlaydi.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=python3
[ -x .venv/bin/python ] && PY=.venv/bin/python
[ -x .venv/Scripts/python ] && PY=.venv/Scripts/python

export ENROLL_CODE=local-kod DEV_TEACHER_BYPASS=1 DATABASE_PATH=data/local.db \
       PUBLIC_URL=http://127.0.0.1:8000 LESSON_MAX_MINUTES=90 TEACHER_IDS="${TEACHER_IDS:-1}"
export BOT_TOKEN="${BOT_TOKEN:-}"

"$PY" -m uvicorn server.main:app --host 127.0.0.1 --port 8000 &
SERVER_PID=$!
trap 'kill $SERVER_PID 2>/dev/null' EXIT
sleep 3
echo "Panel: http://127.0.0.1:8000/panel/"
"$PY" tools/simulate_agents.py --server http://127.0.0.1:8000 --code local-kod --count 5 --static 4
