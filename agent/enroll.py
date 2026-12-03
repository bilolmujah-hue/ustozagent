"""Ro'yxatdan o'tish (POST /api/enroll). Oddiy urllib — qo'shimcha kutubxona shart emas."""
from __future__ import annotations

import json
import urllib.error
import urllib.request


class EnrollError(Exception):
    pass


def enroll(server: str, name: str, code: str = "", platform: str = "windows", timeout: float = 15) -> dict:
    """Muvaffaqiyatli bo'lsa {"device_id", "token", "name", "status"} qaytaradi, aks holda EnrollError.
    code bo'sh — ustoz tasdig'ini kutadi (status="pending")."""
    if not server:
        raise EnrollError("Server manzili ko'rsatilmagan")
    url = server.rstrip("/") + "/api/enroll"
    body = json.dumps({"code": code.strip(), "name": name.strip(), "platform": platform}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise EnrollError("Sinf kodi noto'g'ri yoki eskirgan. Ustozdan yangi havola so'rang yoki kodni bo'sh qoldiring") from e
        if e.code == 429:
            raise EnrollError("Juda ko'p so'rov. 10 daqiqadan keyin qayta urining") from e
        if e.code == 422:
            raise EnrollError("Ism noto'g'ri kiritilgan") from e
        raise EnrollError(f"Server xatosi ({e.code})") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise EnrollError("Serverga ulanib bo'lmadi. Internetni tekshiring") from e
    if not isinstance(data.get("device_id"), int) or not data.get("token"):
        raise EnrollError("Serverdan noto'g'ri javob")
    return data
