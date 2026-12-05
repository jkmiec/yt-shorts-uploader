"""Installed-app OAuth (loopback) per persona. the owner runs: python -m ytsu.cli auth <persona>."""
from __future__ import annotations

import json

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

from . import config, tokens

# Force account + Brand Account chooser every time (space-separated Google prompts).
AUTH_PROMPT = "select_account consent"


class AuthRefused(Exception):
    """OAuth succeeded but the bound YouTube channel is not the expected one."""


def _channel_mine(creds: Credentials) -> dict:
    """Return {id, title, handle} for channels.list(mine=true) first item."""
    from googleapiclient.discovery import build

    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    resp = yt.channels().list(part="snippet", mine=True).execute()
    items = resp.get("items") or []
    if not items:
        return {"id": None, "title": "(no channel)", "handle": None}
    ch = items[0]
    sn = ch.get("snippet") or {}
    custom = sn.get("customUrl") or ""
    if custom.startswith("@"):
        handle = custom
    elif custom:
        handle = "@" + custom
    else:
        handle = None
    return {"id": ch.get("id"), "title": sn.get("title") or "(untitled)", "handle": handle}


def verify_channel(persona: str, creds: Credentials) -> dict:
    """Compare mine=true channel against PERSONAS[persona].channel_id.

    Returns the observed channel dict on success.
    Raises AuthRefused on mismatch (caller must not save the token).
    Skips check when expected channel_id is missing/placeholder.
    """
    expected = config.expected_channel_id(persona)
    observed = _channel_mine(creds)
    if expected is None:
        return observed
    if observed.get("id") == expected:
        return observed
    handle = (config.PERSONAS.get(persona) or {}).get("handle") or expected
    title = observed.get("title") or "(unknown)"
    raise AuthRefused(
        f"Wrong channel: got {title} (id {observed.get('id')}, handle {observed.get('handle')}), expected {expected}; pick {handle} on the Google picker"
    )


def run_auth(persona: str, port: int = 0) -> str:
    from google_auth_oauthlib.flow import InstalledAppFlow

    if persona not in config.PERSONAS:
        raise ValueError(f"unknown persona {persona!r}")
    if not config.CLIENT_SECRET.exists():
        raise FileNotFoundError(f"Put the Desktop OAuth client JSON at {config.CLIENT_SECRET}")
    flow = InstalledAppFlow.from_client_secrets_file(str(config.CLIENT_SECRET), config.SCOPES)
    meta = config.PERSONAS[persona]
    hint = meta.get("handle") or meta["name"]
    print(
        f"Sign in as the Google account that owns {meta['name']}'s channel "
        f"({hint}). Use the account/Brand Account picker — do not keep Some Other Channel."
    )
    creds = flow.run_local_server(
        host="127.0.0.1",
        port=port,
        open_browser=True,
        prompt=AUTH_PROMPT,
        access_type="offline",
    )
    # Verify BEFORE saving so a wrong Brand Account never lands on disk.
    observed = verify_channel(persona, creds)
    tokens.save(persona, json.loads(creds.to_json()))
    print(
        f"OK: {persona} bound to {observed.get('title')} "
        f"({observed.get('id')}) {observed.get('handle') or ''}".rstrip()
    )
    return persona


def get_credentials(persona: str) -> Credentials:
    data = tokens.load(persona)
    if not data:
        raise RuntimeError(f"No token for {persona}. Run: python -m ytsu.cli auth {persona}")
    creds = Credentials.from_authorized_user_info(data, config.SCOPES)
    if not creds.valid and creds.refresh_token:
        creds.refresh(Request())
        tokens.save(persona, json.loads(creds.to_json()))
    return creds
