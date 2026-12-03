"""REST endpointlar: /health, /api/enroll, /api/devices, /api/groups (sinflar), /api/policy, /api/admin/*.

Egalik serverda tekshiriladi: ustoz faqat o'z sinflari va qurilmalarini ko'radi/o'zgartiradi. Begona qurilma yoki
sinf so'ralsa 404 (mavjudligi ham oshkor qilinmaydi). /api/admin/* — faqat bosh admin (TEACHER_IDS)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from .auth import Teacher, client_ip, code_matches, hash_token, new_token, resolve_teacher
from .db import TEACHER_ACTIVE, TEACHER_BLOCKED, normalize_code
from .download import download_url, invite_text, qr_png, safe_error
from .hub import normalize_name
from .websession import COOKIE_NAME, LOGIN_TTL_S, SESSION_TTL_S

router = APIRouter()


class EnrollIn(BaseModel):
    code: str = Field(default="", max_length=200)  # ixtiyoriy: to'g'ri ENROLL_CODE → avtomatik qabul
    name: str = Field(min_length=1, max_length=100)
    platform: str = Field(default="windows", max_length=16)


class RenameIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)


class DeviceGroupIn(BaseModel):
    device_ids: list[int] = Field(min_length=1, max_length=200)
    group_id: int | None = None  # sinf; None — "Default" (faqat bosh admin)


class TeacherIn(BaseModel):
    id: int = Field(gt=0, lt=10**13)
    name: str = Field(min_length=1, max_length=64)


class TeacherPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    status: str | None = None  # active | blocked


class ClassOwnerIn(BaseModel):
    teacher_id: int | None = None  # None — bosh admin sinfi


class PolicyIn(BaseModel):
    mode: str = "blocklist"
    blocklist: list[str] = Field(default_factory=list, max_length=500)
    whitelist: list[str] = Field(default_factory=list, max_length=500)


def _ip(request: Request) -> str:
    settings = request.app.state.settings
    return client_ip(request.headers, request.client.host if request.client else None, settings.trust_proxy)


async def require_teacher(request: Request, x_telegram_init_data: str = Header(default="")) -> Teacher:
    """Telegram initData (Web App) yoki brauzer sessiya cookie (kompyuterda ochilgan panel)."""
    tracker = request.app.state.auth_tracker
    ip = _ip(request)
    h = request.headers
    teacher = await resolve_teacher(request.app.state, x_telegram_init_data, request.cookies.get(COOKIE_NAME),
                                    request.client.host if request.client else None,
                                    h.get("origin"), h.get("sec-fetch-site"), h.get("host"))
    if not teacher:  # to'g'ri initData IP ban bo'lsa ham o'tadi (sinf bitta NAT ortida)
        banned = tracker.is_banned(ip)
        tracker.fail(ip)
        if banned:
            raise HTTPException(429, "Juda ko'p urinish, keyinroq qayta urining")
        raise HTTPException(401, "Ruxsat yo'q")
    return teacher


async def require_admin(t: Teacher = Depends(require_teacher)) -> Teacher:
    if not t.is_admin:
        raise HTTPException(403, "Faqat bosh admin uchun")
    return t


def _room(request: Request, t: Teacher) -> int:
    return request.app.state.hub.room_key_for(t)


def _device_or_404(request: Request, t: Teacher, device_id: int) -> None:
    if not request.app.state.hub.can_device(t, device_id):
        raise HTTPException(404, "Qurilma topilmadi")


def _class_or_404(request: Request, t: Teacher, group_id: int) -> None:
    if not request.app.state.hub.can_class(t, group_id):
        raise HTTPException(404, "Sinf topilmadi")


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
    """Sinf kodi → darhol shu sinfga. ENROLL_CODE → darhol "Default" ga. Kodsiz — bosh admin tasdig'ini kutadi."""
    hub, settings, tracker = request.app.state.hub, request.app.state.settings, request.app.state.auth_tracker
    ip = _ip(request)
    if tracker.is_banned(ip):
        raise HTTPException(429, "Juda ko'p urinish, keyinroq qayta urining")
    code = body.code.strip()
    approved, class_id = False, None
    if code:
        if code_matches(code, settings.enroll_code):
            approved = True
        else:
            class_id = hub.class_by_code(code)
            if class_id is None:
                tracker.fail(ip)
                raise HTTPException(403, "Sinf kodi noto'g'ri. Ustozdan kodni so'rang yoki bo'sh qoldiring")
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
    device_id = await hub.enroll(name, hash_token(token), platform, approved=approved, class_id=class_id)
    cls = hub.classes.get(hub.devices[device_id].group_id) if approved else None
    return {"device_id": device_id, "token": token, "name": name,
            "status": "approved" if approved else "pending", "class": cls.name if cls else None}


@router.post("/api/devices/{device_id}/approve")
async def approve(device_id: int, request: Request, group_id: int | None = None,
                  _t: Teacher = Depends(require_admin)) -> dict:
    hub = request.app.state.hub
    if group_id is not None and group_id not in hub.classes:
        raise HTTPException(404, "Sinf topilmadi")
    err = await hub.approve_device(device_id, group_id)
    if err:
        raise HTTPException(404, err)
    return {"ok": True}


@router.get("/api/invite")
async def invite(request: Request, group_id: int | None = None, t: Teacher = Depends(require_teacher)) -> dict:
    """Panel "O'quvchi qo'shish": sinf havolasi (kod bilan), QR, sinf guruhiga yuborish uchun matn."""
    hub, settings, downloads = request.app.state.hub, request.app.state.settings, request.app.state.downloads
    mine = [g for g in hub.group_list(_room(request, t))]
    if group_id is not None:
        _class_or_404(request, t, group_id)
        cls = hub.class_dict(group_id)
    else:
        # sinf tanlanmagan: birinchi o'z sinfi; faqat "Default" bo'lsa — umumiy havola (bosh admin tasdig'i bilan)
        cls = next((g for g in mine if not g["is_default"]), None)
    code = cls["code"] if cls else None
    cached = await downloads.latest()
    return {"url": download_url(settings, code), "qr": "/download/qr.png" + (f"?c={code}" if code else ""),
            "text": invite_text(settings, code, cls["name"] if cls else None),
            "group_id": cls["id"] if cls else None, "code": code,
            "classes": [{"id": g["id"], "name": g["name"], "code": g["code"]} for g in mine],
            "ready": cached is not None, "version": cached.tag if cached else None,
            "configured": downloads.configured, "error": downloads.last_error or None}


# ---------------- yuklab olish (ochiq: .exe ichida maxfiy narsa yo'q, qurilma baribir ustoz tasdig'ini kutadi)

@router.get("/download")
async def download(request: Request):
    return await _serve_exe(request, None)


@router.get("/d/{code}", include_in_schema=False)
async def download_class(code: str, request: Request):
    """Sinf havolasi: .exe `SinfNazorat-<KOD>.exe` nomi bilan — agent kodni fayl nomidan o'qiydi."""
    hub, tracker, ip = request.app.state.hub, request.app.state.auth_tracker, _ip(request)
    if tracker.is_banned(ip):
        raise HTTPException(429, "Juda ko'p urinish, keyinroq qayta urining")
    norm = normalize_code(code)
    if hub.class_by_code(norm) is None:
        tracker.fail(ip)  # kodni taxmin qilishdan himoya
        return Response("Havola eskirgan yoki noto'g'ri. Ustozdan yangi havola so'rang.", status_code=404,
                        media_type="text/plain; charset=utf-8")
    return await _serve_exe(request, norm)


async def _serve_exe(request: Request, code: str | None):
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
    return FileResponse(cached.path, filename=f"SinfNazorat-{code}.exe" if code else "SinfNazorat.exe",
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
async def download_qr(request: Request, c: str = "") -> Response:
    code = normalize_code(c) if c else None
    if code and request.app.state.hub.class_by_code(code) is None:
        code = None
    return Response(qr_png(download_url(request.app.state.settings, code)), media_type="image/png",
                    headers={"Cache-Control": "private, max-age=3600"})


@router.patch("/api/devices/{device_id}")
async def rename(device_id: int, body: RenameIn, request: Request, t: Teacher = Depends(require_teacher)) -> dict:
    _device_or_404(request, t, device_id)
    if not await request.app.state.hub.rename_device(device_id, body.name):
        raise HTTPException(404, "Qurilma topilmadi")
    return {"ok": True}


@router.delete("/api/devices/{device_id}")
async def revoke(device_id: int, request: Request, t: Teacher = Depends(require_teacher)) -> dict:
    _device_or_404(request, t, device_id)
    if not await request.app.state.hub.remove_device(device_id):
        raise HTTPException(404, "Qurilma topilmadi")
    return {"ok": True}


@router.get("/api/groups")
async def list_groups(request: Request, t: Teacher = Depends(require_teacher)) -> list[dict]:
    """Faqat o'z sinflari (bosh admin — admin sinflari; hammasi: /api/admin/overview)."""
    return request.app.state.hub.group_list(_room(request, t))


@router.post("/api/groups")
async def create_group(body: GroupIn, request: Request, t: Teacher = Depends(require_teacher)) -> dict:
    owner = None if t.is_admin else t.id
    group, err = await request.app.state.hub.create_group(body.name, owner)
    if err:
        raise HTTPException(409 if "bor" in err else 422, err)
    return group


@router.patch("/api/groups/{group_id}")
async def rename_group(group_id: int, body: GroupIn, request: Request,
                       t: Teacher = Depends(require_teacher)) -> dict:
    _class_or_404(request, t, group_id)
    err = await request.app.state.hub.rename_group(group_id, body.name)
    if err:
        raise HTTPException(404 if "topilmadi" in err else 409, err)
    return {"ok": True}


@router.post("/api/groups/{group_id}/code")
async def new_group_code(group_id: int, request: Request, t: Teacher = Depends(require_teacher)) -> dict:
    """Yangi ulanish kodi (eskisi darhol ishlamay qoladi; ulangan noutbuklar qoladi)."""
    _class_or_404(request, t, group_id)
    code = await request.app.state.hub.new_class_code(group_id)
    if not code:
        raise HTTPException(404, "Sinf topilmadi")
    return {"code": code, "url": download_url(request.app.state.settings, code)}


@router.delete("/api/groups/{group_id}")
async def delete_group(group_id: int, request: Request, t: Teacher = Depends(require_teacher)) -> dict:
    _class_or_404(request, t, group_id)
    if not await request.app.state.hub.delete_group(group_id):
        raise HTTPException(404 if group_id not in request.app.state.hub.classes else 409,
                            "Sinf topilmadi" if group_id not in request.app.state.hub.classes
                            else "«Default» sinfni o'chirib bo'lmaydi")
    return {"ok": True}


@router.put("/api/device-group")
async def set_device_group(body: DeviceGroupIn, request: Request, t: Teacher = Depends(require_teacher)) -> dict:
    """Noutbuklarni boshqa sinfga ko'chirish. Ustoz — faqat o'z sinflari orasida."""
    hub = request.app.state.hub
    if body.group_id is None and not t.is_admin:
        raise HTTPException(422, "Sinfni tanlang")
    if body.group_id is not None:
        _class_or_404(request, t, body.group_id)
    for did in body.device_ids:
        _device_or_404(request, t, did)
    count, err = await hub.set_group(body.device_ids, body.group_id)
    if err:
        raise HTTPException(404, err)
    return {"ok": True, "count": count}


@router.get("/api/policy")
async def get_policy(request: Request, t: Teacher = Depends(require_teacher)) -> dict:
    return request.app.state.hub.room(_room(request, t)).policy


@router.put("/api/policy")
async def put_policy(body: PolicyIn, request: Request, t: Teacher = Depends(require_teacher)) -> dict:
    return await request.app.state.hub.set_policy(body.model_dump(), _room(request, t))


# ---------------- bosh admin

@router.get("/api/admin/overview")
async def admin_overview(request: Request, _a: Teacher = Depends(require_admin)) -> dict:
    return await request.app.state.hub.overview()


@router.post("/api/admin/teachers")
async def admin_add_teacher(body: TeacherIn, request: Request, a: Teacher = Depends(require_admin)) -> dict:
    hub = request.app.state.hub
    err = await hub.add_staff(body.id, body.name, a.id)
    if err:
        raise HTTPException(409 if "allaqachon" in err or "admin" in err else 422, err)
    notify = getattr(hub.notifier, "info", None)
    if notify:  # ustoz botni hali boshlamagan bo'lsa yetib bormaydi — xato emas
        hub.alerts.spawn(notify("👋 Siz «Sinf nazorat» ga ustoz sifatida qo'shildingiz. Panelni ochish uchun /start "
                                "yuboring.", to=[body.id]))
    return {"ok": True}


@router.patch("/api/admin/teachers/{teacher_id}")
async def admin_patch_teacher(teacher_id: int, body: TeacherPatch, request: Request,
                              _a: Teacher = Depends(require_admin)) -> dict:
    if body.status not in (None, TEACHER_ACTIVE, TEACHER_BLOCKED):
        raise HTTPException(422, "Holat noto'g'ri")
    err = await request.app.state.hub.update_staff(teacher_id, body.name, body.status)
    if err:
        raise HTTPException(404 if "topilmadi" in err else 422, err)
    if body.status == TEACHER_BLOCKED:
        await request.app.state.web_auth.delete_teacher_sessions(teacher_id)
    return {"ok": True}


@router.delete("/api/admin/teachers/{teacher_id}")
async def admin_delete_teacher(teacher_id: int, request: Request, _a: Teacher = Depends(require_admin)) -> dict:
    if not await request.app.state.hub.delete_staff(teacher_id):
        raise HTTPException(404, "Ustoz topilmadi")
    await request.app.state.web_auth.delete_teacher_sessions(teacher_id)
    return {"ok": True}


@router.patch("/api/admin/classes/{group_id}")
async def admin_class_owner(group_id: int, body: ClassOwnerIn, request: Request,
                            _a: Teacher = Depends(require_admin)) -> dict:
    err = await request.app.state.hub.set_class_owner(group_id, body.teacher_id)
    if err:
        raise HTTPException(404 if "topilmadi" in err else 409, err)
    return {"ok": True}


# ---------------- panelni kompyuter brauzerida ochish (bir martalik havola → cookie sessiya)

NO_STORE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY"}

_PAGE = """<!doctype html><html lang="uz"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light dark">
<meta name="referrer" content="no-referrer"><title>Sinf nazorat — kirish</title>
<style>
:root{--bg:#F6F7F9;--card:#fff;--text:#0E1116;--muted:#5A6372;--border:#E3E6EB;--accent:#4361EE}
@media (prefers-color-scheme:dark){:root{--bg:#0B0D12;--card:#13161D;--text:#ECEEF2;--muted:#9AA3B2;--border:#272C37}}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);
color:var(--text);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;padding:24px}
.card{max-width:420px;width:100%;background:var(--card);border:1px solid var(--border);border-radius:16px;
padding:32px;box-shadow:0 1px 2px rgba(16,24,40,.06),0 12px 32px rgba(16,24,40,.08)}
.logo{width:44px;height:44px;border-radius:12px;background:var(--accent);display:grid;place-items:center;margin-bottom:20px}
h1{font-size:20px;margin:0 0 6px;letter-spacing:-.01em}p{margin:0 0 20px;color:var(--muted)}
button{display:flex;align-items:center;justify-content:center;width:100%;min-height:44px;border:0;border-radius:10px;
background:var(--accent);color:#fff;font:600 15px system-ui,"Segoe UI",sans-serif;cursor:pointer}
button:focus-visible{outline:3px solid #9DB0F7;outline-offset:2px}
</style></head><body><main class="card">
<div class="logo"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2"
stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="3" width="20" height="14" rx="2.5"/>
<path d="M8 21h8M12 17v4"/></svg></div>%BODY%</main>%SCRIPT%</body></html>"""


def _page(body: str, script: str = "", status: int = 200) -> HTMLResponse:
    html = _PAGE.replace("%BODY%", body).replace("%SCRIPT%", script)
    return HTMLResponse(html, status_code=status, headers=NO_STORE)


def _bad_link() -> HTMLResponse:
    return _page("<h1>Havola eskirgan</h1><p>Kirish havolasi 5 daqiqa amal qiladi va faqat bir marta ishlaydi. "
                 "Telegram botda <b>/panel</b> yuboring va «Kompyuterda ochish» ni qayta bosing.</p>", status=400)


def _token_ok(t: str) -> bool:
    return 0 < len(t) <= 128 and t.replace("-", "").replace("_", "").isalnum()


@router.get("/auth/login", include_in_schema=False)
async def login_page(t: str = "") -> HTMLResponse:
    """Token bu yerda SARFLANMAYDI: havolani oldindan ochib ko'radigan botlar uni yeb qo'ymasin.
    Haqiqiy brauzerda JS darhol POST qiladi."""
    if not _token_ok(t):
        return _bad_link()
    body = ("<h1>Panelga kirish</h1><p>Sinf nazorat paneli shu brauzerda ochiladi. Sessiya 12 soat amal qiladi.</p>"
            f'<form id="f" method="post" action="/auth/login"><input type="hidden" name="t" value="{t}">'
            '<button type="submit">Panelni ochish</button></form>')
    return _page(body, '<script>document.getElementById("f").submit()</script>')


@router.post("/auth/login", include_in_schema=False)
async def login_submit(request: Request) -> Response:
    from urllib.parse import parse_qs
    raw = (await request.body())[:1024].decode("ascii", "ignore")
    token = (parse_qs(raw).get("t") or [""])[0]
    web, tracker, ip = request.app.state.web_auth, request.app.state.auth_tracker, _ip(request)
    if tracker.is_banned(ip):
        return _page("<h1>Juda ko'p urinish</h1><p>10 daqiqadan keyin qayta urining.</p>", status=429)
    teacher = web.consume_login(token) if _token_ok(token) else None
    if not teacher:
        tracker.fail(ip)
        return _bad_link()
    sid = await web.create_session(teacher)
    resp = RedirectResponse("/panel/", status_code=303, headers=NO_STORE)
    resp.set_cookie(COOKIE_NAME, sid, max_age=SESSION_TTL_S, httponly=True, secure=web.secure_cookie,
                    samesite="strict", path="/")
    return resp


@router.post("/auth/logout", include_in_schema=False)
async def logout(request: Request) -> Response:
    web, h = request.app.state.web_auth, request.headers
    if not web.request_ok(h.get("origin"), h.get("sec-fetch-site"), h.get("host")):
        raise HTTPException(403, "Ruxsat yo'q")
    sid_hash = await web.delete_session(request.cookies.get(COOKIE_NAME))
    if sid_hash:
        request.app.state.hub.close_teacher_sessions(sid_hash)
    resp = JSONResponse({"ok": True}, headers=NO_STORE)
    resp.delete_cookie(COOKIE_NAME, path="/", secure=web.secure_cookie, httponly=True, samesite="strict")
    return resp


@router.post("/api/browser-link")
async def browser_link(request: Request, t: Teacher = Depends(require_teacher)) -> dict:
    """Telegram ichidagi paneldan: kompyuter brauzerida ochish uchun bir martalik havola."""
    web = request.app.state.web_auth
    return {"url": web.login_url(web.issue_login(t.id, t.name)), "expires_in": LOGIN_TTL_S}


@router.get("/api/me")
async def me(t: Teacher = Depends(require_teacher)) -> dict:
    return {"id": t.id, "name": t.name, "via": t.via, "role": t.role}
