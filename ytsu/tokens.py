"""Fernet-encrypted per-persona OAuth token storage (one file per channel)."""
import json
from pathlib import Path
from cryptography.fernet import Fernet
from . import config

def _path(persona: str) -> Path:
    if persona not in config.PERSONAS:
        raise ValueError(f"unknown persona {persona!r}")
    return config.TOKEN_DIR / f"yt_{persona}.tok"

def save(persona: str, data: dict) -> Path:
    p = _path(persona)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(Fernet(config.token_key()).encrypt(json.dumps(data).encode()))
    try:
        p.chmod(0o600)
    except OSError:
        pass
    return p

def load(persona: str) -> dict | None:
    p = _path(persona)
    if not p.exists():
        return None
    return json.loads(Fernet(config.token_key()).decrypt(p.read_bytes()))
