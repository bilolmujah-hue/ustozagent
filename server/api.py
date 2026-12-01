"""REST endpointlar: /health, /api/enroll, /api/devices, /api/policy."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from .auth import Teacher, authenticate_teacher, client_ip, code_matches, hash_token, new_token
from .hub import normalize_name

router = APIRouter()


class EnrollIn(BaseModel):
    code: str = Field(max_length=200)
    name: str = Field(min_length=1, max_length=100)
    platform: str = Field(default="windows", max_length=16)


class RenameIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class PolicyIn(BaseModel):
    mode: str = "blocklist"
    blocklist: list[str] = Field(default_factory=list, max_length=500)
    whitelist: list[str] = Field(default_factory=list, max_length=500)


def _ip(request: Request) -> str:
    settings = request.app.state.settings
    return client_ip(request.headers, request.client.host if request.client else None, settings.trust_proxy)


def require_teacher(request: Request, x_telegram_init_data: str = Header(default="")) -> Teacher:
    tracker = request.app.state.auth_tracker
    ip = _ip(request)
    teacher = authenticate_teacher(x_telegram_init_data, request.client.host if request.client else None,
                                   request.app.state.settings)
    if not teacher:  # to'g'ri initData IP ban bo'lsa ham o'tadi (sinf bitta NAT ortida)
        banned = tracker.is_banned(ip)
        tracker.fail(ip)
        if banned:
            raise HTTPException(429, "Juda ko'p urinish, keyinroq qayta urining")
        raise HTTPException(401, "Ruxsat yo'q")
    return teacher


@router.get("/health")
async def health(request: Request) -> dict:
    """Railway healthcheck: server va SQLite (Volume) ishlayaptimi."""
    db = getattr(request.app.state, "db", None)
    try:
        if db is None or db.conn is None:
            raise RuntimeError("db yopiq")
        async with db.conn.execute("SELECT 1") as cur:
            await cur.fetchone()
    except Exception as e:
        raise HTTPException(503, "Baza ishlamayapti") from e
    return {"ok": True}


@router.post("/api/enroll")
async def enroll(body: EnrollIn, request: Request) -> dict:
    hub, settings, tracker = request.app.state.hub, request.app.state.settings, request.app.state.auth_tracker
    ip = _ip(request)
    if tracker.is_banned(ip):
        raise HTTPException(429, "Juda ko'p urinish, keyinroq qayta urining")
    if not code_matches(body.code.strip(), settings.enroll_code):
        tracker.fail(ip)
        raise HTTPException(403, "Ro'yxatdan o'tish kodi noto'g'ri")
    name = normalize_name(body.name)
    if not name:
        raise HTTPException(422, "Ism bo'sh")
    platform = body.platform if body.platform in ("windows", "mac", "sim") else "windows"
    token = new_token()
    device_id = await hub.enroll(name, hash_token(token), platform)
    return {"device_id": device_id, "token": token, "name": name}


@router.patch("/api/devices/{device_id}")
async def rename(device_id: int, body: RenameIn, request: Request, _t: Teacher = Depends(require_teacher)) -> dict:
    if not await request.app.state.hub.rename_device(device_id, body.name):
        raise HTTPException(404, "Qurilma topilmadi")
    return {"ok": True}


@router.delete("/api/devices/{device_id}")
async def revoke(device_id: int, request: Request, _t: Teacher = Depends(require_teacher)) -> dict:
    if not await request.app.state.hub.remove_device(device_id):
        raise HTTPException(404, "Qurilma topilmadi")
    return {"ok": True}


@router.get("/api/policy")
async def get_policy(request: Request, _t: Teacher = Depends(require_teacher)) -> dict:
    return request.app.state.hub.policy


@router.put("/api/policy")
async def put_policy(body: PolicyIn, request: Request, _t: Teacher = Depends(require_teacher)) -> dict:
    return await request.app.state.hub.set_policy(body.model_dump())
