import re
from pathlib import Path

BUILD_FILE = Path(__file__).resolve().parents[1] / ".build-revision"


def build_identity() -> dict[str, str]:
    try:
        revision = BUILD_FILE.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        revision = "unknown"
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        revision = "unknown"
    return {"build_version": revision, "build_status": "known" if revision != "unknown" else "unknown"}
