"""Sinf ulanish kodi: sinf havolasidan (`/d/<KOD>`) yuklangan fayl `SinfNazorat-<KOD>.exe` deb nomlanadi.
Agent kodni o'z fayl nomidan o'qiydi — o'quvchi hech narsa kiritmaydi, noutbuk to'g'ridan-to'g'ri o'sha sinfga tushadi.
Brauzer takroriy yuklashda qo'shadigan " (1)" ham hisobga olinadi."""
from __future__ import annotations

import re
from pathlib import Path

_NAME = re.compile(r"^SinfNazorat[-_ ]?([A-Za-z0-9]{6,12})(?: ?\(\d+\))?\.exe$", re.IGNORECASE)
_CODE = re.compile(r"^[A-Za-z0-9]{6,12}$")


def code_from_filename(path: str | Path) -> str | None:
    m = _NAME.match(Path(path).name)
    return m.group(1).upper() if m else None


def clean_code(raw: str | None) -> str | None:
    raw = (raw or "").strip()
    return raw.upper() if _CODE.match(raw) else None
