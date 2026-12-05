"""Config. All paths overridable by env vars so it runs on Windows, macOS or Linux."""
import json
import os
from pathlib import Path

# Channel definitions. Override by pointing YTSU_CHANNELS_FILE (or ~/.ytsu/channels.json)
# at a JSON object of the same shape. The defaults below are placeholders only.
_DEFAULT_PERSONAS = {
    "channel_a": {
        "name": "Example Channel A",
        "voice": "channel_a.md",
        "keywords": ["example topic one", "example topic two"],
        "channel_id": "UCxxxxxxxxxxxxxxxxxxxxxA",
        "handle": "@example_channel_a",
    },
    "channel_b": {
        "name": "Example Channel B",
        "voice": "channel_b.md",
        "keywords": ["example topic three", "example topic four"],
        "channel_id": "UCxxxxxxxxxxxxxxxxxxxxxB",
        "handle": "@example_channel_b",
    },
    "channel_c": {
        "name": "Example Channel C",
        "voice": "channel_c.md",
        "keywords": ["example topic five", "example topic six"],
        "channel_id": "UCxxxxxxxxxxxxxxxxxxxxxC",
        "handle": "@example_channel_c",
    },
    "channel_d": {
        "name": "Example Brand Channel D",
        "voice": "channel_d.md",
        "keywords": ["example brand topic", "example how-to"],
    },
    "channel_e": {
        "name": "Example Brand Channel E",
        "voice": "channel_e.md",
        "keywords": ["example niche one", "example niche two"],
        "channel_id": "UCxxxxxxxxxxxxxxxxxxxxxE",
        "handle": "@example_channel_e",
    },
    "channel_f": {
        "name": "Example Brand Channel F",
        "voice": "channel_f.md",
        "keywords": ["example niche three", "example niche four"],
        "channel_id": "UCxxxxxxxxxxxxxxxxxxxxxF",
        "handle": "@example_channel_f",
    },
    "channel_g": {
        "name": "Example Channel G (id not set yet)",
        "voice": "channel_g.md",
        "keywords": ["example topic seven"],
        "channel_id": "PLACEHOLDER_CHANNEL_ID",
    },
}


def _load_personas() -> dict:
    p = os.environ.get("YTSU_CHANNELS_FILE") or str(HOME / "channels.json")
    try:
        data = json.loads(Path(p).read_text(encoding="utf-8-sig"))
        if isinstance(data, dict) and data:
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return dict(_DEFAULT_PERSONAS)


DECISIONS_URL = os.environ.get("YTSU_DECISIONS_URL", "https://review-desk.example.workers.dev/api/decisions")

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]

HOME = Path(os.environ.get("YTSU_HOME", Path.home() / ".ytsu"))
PERSONAS = _load_personas()
TOKEN_DIR = HOME / "tokens"
DB_PATH = Path(os.environ.get("YTSU_DB", HOME / "ytsu.db"))
APPROVALS_PATH = Path(os.environ.get("YTSU_APPROVALS", HOME / "approvals.json"))
REVIEW_DIR = Path(os.environ.get("YTSU_REVIEW_DIR", HOME / "review"))
CLIENT_SECRET = Path(os.environ.get("YTSU_CLIENT_SECRET", HOME / "client_secret.json"))
SOCIAL_DIR = Path(os.environ.get("YTSU_SOCIAL_DIR", "./social"))

DEFAULT_PRIVACY = os.environ.get("YTSU_PRIVACY", "private")  # private | unlisted | public
CATEGORY_ID = os.environ.get("YTSU_CATEGORY", "22")  # People & Blogs; 10 = Music

UPLOAD_COST = 1600          # videos.insert quota units
DAILY_QUOTA = 10000         # default project quota
QUOTA_SAFETY_CEILING = int(os.environ.get("YTSU_QUOTA_CEILING", "9000"))  # stop before 10,000
PER_CHANNEL_DAILY = 1

def ensure_token_key() -> None:
    """Load YTSU_TOKEN_KEY into os.environ if missing.

    On Windows a fresh shell often lacks User-scoped env vars that Explorer has.
    Read the User Environment registry key only; never print the value.
    """
    if os.environ.get("YTSU_TOKEN_KEY"):
        return
    if os.name != "nt":
        return
    try:
        import winreg  # stdlib on Windows
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment") as key:
            val, _ = winreg.QueryValueEx(key, "YTSU_TOKEN_KEY")
        if isinstance(val, str) and val.strip():
            os.environ["YTSU_TOKEN_KEY"] = val.strip()
    except OSError:
        pass


def token_key() -> bytes:
    ensure_token_key()
    k = os.environ.get("YTSU_TOKEN_KEY")
    if not k:
        raise RuntimeError("YTSU_TOKEN_KEY not set. Generate one: python -m ytsu.cli genkey")
    return k.encode()


def expected_channel_id(persona: str) -> str | None:
    """Return a real expected channel_id, or None if unset/placeholder."""
    meta = PERSONAS.get(persona) or {}
    cid = meta.get("channel_id")
    if not cid or str(cid).startswith("PLACEHOLDER"):
        return None
    return str(cid)
