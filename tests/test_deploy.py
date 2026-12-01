"""8-bosqich: Railway deploy sozlamalari (Dockerfile, railway.json, production ogohlantirishlari)."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from server.config import Settings
from server.main import create_app

from .conftest import FakeNotifier, make_settings

ROOT = Path(__file__).resolve().parents[1]

PROD_ENV = {
    "RAILWAY_ENVIRONMENT": "production", "RAILWAY_VOLUME_MOUNT_PATH": "/data",
    "BOT_TOKEN": "1:x", "TEACHER_IDS": "111", "PUBLIC_URL": "https://ustozagent-production.up.railway.app",
    "ENROLL_CODE": "uzun-tasodifiy-kod", "DATABASE_PATH": "/data/sinf.db", "GITHUB_TOKEN": "github_pat_x",
}


def test_dockerfile_uses_port_and_single_worker():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "${PORT:-8080}" in text and "--workers 1" in text
    assert "server.main:app" in text
    for d in ("COPY shared/", "COPY server/", "COPY panel/"):
        assert d in text
    assert "DATABASE_PATH=/data/sinf.db" in text


def test_dockerignore_excludes_secrets():
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    for item in (".env", ".git", "*.db", "data", "agent"):
        assert item in lines, item


def test_railway_json():
    cfg = json.loads((ROOT / "railway.json").read_text(encoding="utf-8"))
    assert cfg["build"]["builder"] == "DOCKERFILE"
    assert cfg["deploy"]["healthcheckPath"] == "/health"
    assert cfg["deploy"]["numReplicas"] == 1  # jonli holat xotirada — faqat bitta instance


def test_production_settings_ok():
    s = Settings.from_env(PROD_ENV)
    assert s.is_production and not s.bypass_allowed and s.trust_proxy
    assert s.panel_url == "https://ustozagent-production.up.railway.app/panel/"
    assert s.problems(PROD_ENV) == []


def test_production_bypass_forced_off():
    env = dict(PROD_ENV, DEV_TEACHER_BYPASS="1")
    assert not Settings.from_env(env).bypass_allowed


def test_production_problems_detected():
    env = dict(PROD_ENV, BOT_TOKEN="", ENROLL_CODE="123", PUBLIC_URL="http://x.up.railway.app")
    env.pop("RAILWAY_VOLUME_MOUNT_PATH")
    problems = " | ".join(Settings.from_env(env).problems(env))
    for word in ("BOT_TOKEN", "ENROLL_CODE", "PUBLIC_URL", "Volume"):
        assert word in problems
    env = dict(PROD_ENV, DATABASE_PATH="/app/data/sinf.db")
    assert "Volume" in " ".join(Settings.from_env(env).problems(env))


def test_health_checks_db(tmp_path):
    app = create_app(make_settings(database_path=str(tmp_path / "h.db")), notifier=FakeNotifier(), start_bot=False)
    with TestClient(app) as c:
        assert c.get("/health").json() == {"ok": True}
        db = app.state.db
        conn, db.conn = db.conn, None
        assert c.get("/health").status_code == 503
        db.conn = conn
