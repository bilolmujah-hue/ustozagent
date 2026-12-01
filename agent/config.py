"""Agent sozlamalari: config.json (device_id, token, server_url, name).

Joylashuvi: %PROGRAMDATA%\\SinfNazorat\\config.json (Windows, admin o'rnatish — kompyuter uchun bitta),
%LOCALAPPDATA%\\SinfNazorat\\config.json (o'quvchi o'zi o'rnatgan — foydalanuvchi uchun),
macOS: ~/Library/Application Support/SinfNazorat/config.json. SINF_CONFIG env bilan almashtirish mumkin.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from . import build_info


def default_config_path() -> Path:
    if os.environ.get("SINF_CONFIG"):
        return Path(os.environ["SINF_CONFIG"])
    if sys.platform == "win32":
        base = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
        if getattr(sys, "frozen", False):
            from .selfinstall import classify
            if classify(Path(sys.executable)) == "user":  # admin'siz o'rnatish — foydalanuvchi papkasi
                base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path.home() / ".config"
    return base / "SinfNazorat" / "config.json"


@dataclass
class AgentConfig:
    server_url: str = ""
    device_id: int | None = None
    token: str = ""
    name: str = ""

    @property
    def enrolled(self) -> bool:
        return bool(self.device_id and self.token)

    @property
    def effective_server(self) -> str:
        return (self.server_url or build_info.SERVER_URL).strip().rstrip("/")


def ws_url(server: str, path: str = "/ws/agent") -> str:
    """https://x → wss://x/ws/agent, http://x → ws://x/ws/agent"""
    server = server.strip().rstrip("/")
    if server.startswith("https://"):
        return "wss://" + server[len("https://"):] + path
    if server.startswith("http://"):
        return "ws://" + server[len("http://"):] + path
    return server + path


def load(path: Path | None = None) -> AgentConfig:
    path = path or default_config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return AgentConfig()
    cfg = AgentConfig()
    for key in asdict(cfg):
        if key in data:
            setattr(cfg, key, data[key])
    if not isinstance(cfg.device_id, int):
        cfg.device_id = None
    return cfg


def save(cfg: AgentConfig, path: Path | None = None) -> Path:
    path = path or default_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(cfg), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return path


def clear_credentials(path: Path | None = None) -> None:
    """Revoke qilinganda: server_url saqlanadi, token o'chiriladi."""
    cfg = load(path)
    cfg.device_id, cfg.token = None, ""
    save(cfg, path)
