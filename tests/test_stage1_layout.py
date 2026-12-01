"""1-bosqich: loyiha tuzilmasi va konfiguratsiya fayllari."""
from pathlib import Path

from shared import protocol

ROOT = Path(__file__).resolve().parents[1]

REQUIRED_ENV = [
    "BOT_TOKEN", "TEACHER_IDS", "PUBLIC_URL", "ENROLL_CODE",
    "DATABASE_PATH", "LESSON_MAX_MINUTES", "TZ", "LOG_LEVEL",
]


def test_env_example_has_all_keys():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    keys = {line.split("=", 1)[0] for line in text.splitlines() if "=" in line and not line.startswith("#")}
    for key in REQUIRED_ENV:
        assert key in keys, key


def test_gitignore_protects_secrets():
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in text and "*.db" in text


def test_docs_exist():
    for name in ["docs/SPEC.md", "docs/ARCHITECTURE.md", "CLAUDE.md", "README.md"]:
        assert (ROOT / name).is_file(), name


def test_frame_roundtrip():
    jpeg = b"\xff\xd8fake\xff\xd9"
    data = protocol.pack_frame(protocol.KIND_THUMB, 0, 320, 180, jpeg)
    hdr = protocol.unpack_header(data)
    assert hdr == protocol.FrameHeader(protocol.KIND_THUMB, 0, 320, 180)
    stamped = protocol.restamp(data, 7)
    assert protocol.unpack_header(stamped).device_id == 7
    assert stamped[protocol.FRAME_HEADER_SIZE:] == jpeg


def test_bad_header_rejected():
    assert protocol.unpack_header(b"short") is None
    bad = protocol.FRAME_HEADER.pack(9, 1, 0, 1, 1) + b"x"
    assert protocol.unpack_header(bad) is None


def test_installer_files_ascii_and_present():
    """Windows PowerShell 5.1 BOM siz UTF-8 ni noto'g'ri o'qiydi — skriptlar faqat ASCII bo'lsin."""
    d = ROOT / "installer" / "windows"
    for name in ["install.bat", "install.ps1", "uninstall.bat", "uninstall.ps1"]:
        data = (d / name).read_bytes()
        assert data.isascii(), name
    for name in ["docs/WINDOWS_INSTALL.md", "docs/LIMITATIONS.md", ".github/workflows/release.yml",
                 ".github/workflows/tests.yml"]:
        assert (ROOT / name).is_file(), name
