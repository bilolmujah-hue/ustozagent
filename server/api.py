"""REST endpointlar: /health, /api/enroll, /api/devices, /api/policy."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from .auth import Teacher, authenticate_teacher, client_ip, code_matches, hash_token, new_token
from .download import download_url, invite_text, qr_png, safe_error
from .hub import normalize_name

router = APIRouter()


class EnrollIn(BaseModel):
    code: str = Field(default="", max_length=200)  # ixtiyoriy: to'g'ri ENROLL_CODE → avtomatik qabul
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
    """Kod berilsa va to'g'ri bo'lsa — darhol qabul. Kodsiz — ustoz tasdig'ini kutadi (status=pending)."""
    hub, settings, tracker = request.app.state.hub, request.app.state.settings, request.app.state.auth_tracker
    ip = _ip(request)
    if tracker.is_banned(ip):
        raise HTTPException(429, "Juda ko'p urinish, keyinroq qayta urining")
    code = body.code.strip()
    approved = False
    if code:
        if not code_matches(code, settings.enroll_code):
            tracker.fail(ip)
            raise HTTPException(403, "Ro'yxatdan o'tish kodi noto'g'ri. Kodni bilmasangiz, bo'sh qoldiring")
        approved = True
    name = normalize_name(body.name)
    if not name:
        raise HTTPException(422, "Ism bo'sh")
    if not approved:
        limiter = request.app.state.enroll_limiter
        if limiter.is_banned(ip) or hub.pending_full():
            raise HTTPException(429, "Juda ko'p so'rov. Ustoz avvalgilarini ko'rib chiqsin, keyin qayta urining")
        limiter.fail(ip)  # so'rovlar soni (IP bo'yicha)
    platform = body.platform if body.platform in ("windows", "mac", "sim") else "windows"
    token = new_token()
    device_id = await hub.enroll(name, hash_token(token), platform, approved=approved)
    return {"device_id": device_id, "token": token, "name": name,
            "status": "approved" if approved else "pending"}


@router.post("/api/devices/{device_id}/approve")
async def approve(device_id: int, request: Request, _t: Teacher = Depends(require_teacher)) -> dict:
    err = await request.app.state.hub.approve_device(device_id)
    if err:
        raise HTTPException(404, err)
    return {"ok": True}


@router.get("/api/invite")
async def invite(request: Request, _t: Teacher = Depends(require_teacher)) -> dict:
    """Panel "O'quvchi qo'shish": havola, QR, guruhga yuborish uchun matn."""
    settings, downloads = request.app.state.settings, request.app.state.downloads
    cached = await downloads.latest()
    return {"url": download_url(settings), "qr": "/download/qr.png", "text": invite_text(settings),
            "ready": cached is not None, "version": cached.tag if cached else None,
            "configured": downloads.configured, "error": downloads.last_error or None}


# ---------------- yuklab olish (ochiq: .exe ichida maxfiy narsa yo'q, qurilma baribir ustoz tasdig'ini kutadi)

@router.get("/download")
async def download(request: Request):
    limiter = request.app.state.download_limiter
    ip = _ip(request)
    if limiter.is_banned(ip):
        raise HTTPException(429, "Juda ko'p yuklab olish. Keyinroq urining")
    downloads = request.app.state.downloads
    cached = await downloads.latest()
    if cached is None or not cached.path.exists():
        msg = ("Yuklab olish hali sozlanmagan (serverda GITHUB_TOKEN yo'q)." if not downloads.configured
               else "Dastur fayli hozircha mavjud emas. Ustozga xabar bering.")
        return Response(msg, status_code=503, media_type="text/plain; charset=utf-8")
    limiter.fail(ip)
    return FileResponse(cached.path, filename="SinfNazorat.exe",
                        media_type="application/vnd.microsoft.portable-executable",
                        headers={"Cache-Control": "no-store", "X-Agent-Version": cached.tag})


@router.get("/download/info")
async def download_info(request: Request) -> dict:
    """Ochiq: qaysi versiya tarqatilyapti (o'rnatishdan oldin va release'dan keyin tekshirish uchun)."""
    downloads = request.app.state.downloads
    cached = await downloads.latest()
    return {"version": cached.tag if cached else None, "ready": cached is not None,
            "configured": downloads.configured, "error": safe_error(downloads.last_error)}


@router.get("/d", include_in_schema=False)
async def download_short() -> RedirectResponse:
    return RedirectResponse("/download", status_code=302)


@router.get("/download/qr.png")
async def download_qr(request: Request) -> Response:
    return Response(qr_png(download_url(request.app.state.settings)), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=3600"})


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
