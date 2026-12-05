"""Bridge review dashboard decisions → local approvals.json for staged yt_short-* items.

Only IDs that are BOTH:
  1) present as a staged review item whose item_id starts with yt_short-, and
  2) explicitly decision == "approved" in the review dashboard KV /api/decisions payload,
     recorded by the owner's own click (by == the approver name; never by == "api"/agents),
are written into approvals.json. Never invents approvals. Idempotent.

Also honors owner-approved review dashboard *cards* (e.g. dashboard/d-…) whose
title/note/item text names exact yt_short-* IDs. Exact string match only —
truncated/partial IDs never count. Decision KV is read-only.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import config

YT_SHORT_PREFIX = "yt_short-"
# Complete token only; truncated decision titles may yield a partial that will
# fail the exact staged-set membership check (never fuzzy-expanded).
YT_SHORT_ID_RE = re.compile(r"yt_short-[a-z0-9_-]+")
APPROVER_BY = os.environ.get("YTSU_APPROVER", "owner").lower()


def staged_yt_short_ids(review_dir: Path | None = None) -> set[str]:
    """Exact item_ids of staged review JSON whose id starts with yt_short-."""
    d = Path(review_dir or config.REVIEW_DIR)
    out: set[str] = set()
    if not d.is_dir():
        return out
    for f in d.glob("*.json"):
        try:
            data = json.loads(f.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        iid = data.get("item_id") if isinstance(data, dict) else None
        if isinstance(iid, str) and iid.startswith(YT_SHORT_PREFIX):
            out.add(iid)
        elif f.stem.startswith(YT_SHORT_PREFIX):
            # filename stem fallback when body lacks item_id
            out.add(f.stem)
    return out


def _candidate_ids(key: str, val: Any) -> list[str]:
    """Possible item ids from a hub decisions entry (bot/id keys)."""
    cands: list[str] = []
    if isinstance(val, dict):
        for field in ("id", "item_id"):
            v = val.get(field)
            if isinstance(v, str) and v.strip():
                cands.append(v.strip())
    if isinstance(key, str) and key.strip():
        k = key.strip()
        # hub shape: "social/yt_short-channel_a-..." or bare id
        if "/" in k:
            cands.append(k.split("/", 1)[1])
        cands.append(k)
    # preserve order, unique
    seen: set[str] = set()
    out: list[str] = []
    for c in cands:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def _decision_status(val: Any) -> str | None:
    if isinstance(val, dict):
        d = val.get("decision")
        return str(d).strip().lower() if d is not None else None
    if isinstance(val, str):
        return val.strip().lower()
    return None


def _is_owner_approved(val: Any) -> bool:
    """True only for explicit approved decisions recorded by the owner's click.

    review dashboard worker sets by='the owner' for cookie (UI) clicks and by='api'
    for token/API posts. Agents must never approve uploads.
    """
    if _decision_status(val) != "approved":
        return False
    if not isinstance(val, dict):
        # Bare string "approved" has no decider — refuse.
        return False
    by = str(val.get("by") or "").strip().lower()
    return by == APPROVER_BY


def _card_id(key: str, val: Any) -> str | None:
    if isinstance(val, dict):
        iid = val.get("id")
        if isinstance(iid, str) and iid.strip():
            return iid.strip()
    if isinstance(key, str) and "/" in key:
        return key.split("/", 1)[1]
    return None


def _decision_text_blobs(key: str, val: Any, dashboard_cards: dict[str, str]) -> list[str]:
    """All text fields on a decision, plus full dashboard card text when known."""
    blobs: list[str] = []
    if isinstance(key, str):
        blobs.append(key)
    if isinstance(val, dict):
        for field in (
            "title", "note", "id", "item_id", "summary", "item",
            "text", "body", "draft", "path",
        ):
            v = val.get(field)
            if isinstance(v, str) and v.strip():
                blobs.append(v)
    cid = _card_id(key, val)
    if cid and cid in dashboard_cards:
        blobs.append(dashboard_cards[cid])
    return blobs


def _yt_short_ids_in_text(blobs: list[str]) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for blob in blobs:
        for m in YT_SHORT_ID_RE.findall(blob):
            if m not in seen:
                seen.add(m)
                found.append(m)
    return found


def load_dashboard_cards(path: Path | str | None = None) -> dict[str, str]:
    """Map dashboard/card id -> full searchable text (for truncated decision titles).

    Decision KV truncates title to 200 chars, which can cut yt_short IDs mid-token.
    A local snapshot of the review dashboard dashboard queue supplies the full card text
    (read-only enrichment; never writes KV).
    """
    candidates: list[Path] = []
    if path is not None:
        candidates.append(Path(path))
    env_path = os.environ.get("YTSU_DASHBOARD_QUEUE")
    if env_path:
        candidates.append(Path(env_path))
    candidates.append(config.HOME / "dashboard_cards.json")
    candidates.append(config.HOME / "dashboard_queue.json")
    candidates.append(Path("./review-desk/queues/_dashboard.json"))
    candidates.append(Path("./dashboard_cards.json"))

    for p in candidates:
        try:
            if not p.is_file():
                continue
            data = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        out: dict[str, str] = {}
        if isinstance(data, dict) and isinstance(data.get("cards"), dict):
            for k, v in data["cards"].items():
                if isinstance(k, str) and isinstance(v, str):
                    out[k] = v
            if out:
                return out
        # Live/synced dashboard queue shape
        approvals = data.get("approvals") if isinstance(data, dict) else None
        if isinstance(approvals, list):
            for a in approvals:
                if not isinstance(a, dict):
                    continue
                cid = a.get("id")
                if not isinstance(cid, str):
                    continue
                parts = [
                    str(a.get(k) or "")
                    for k in ("item", "title", "path", "bot", "id", "due_text", "summary")
                ]
                out[cid] = "\n".join(x for x in parts if x)
            if out:
                return out
    return {}


def approved_matching_staged(
    decisions: dict[str, Any],
    staged: set[str],
    dashboard_cards: dict[str, str] | None = None,
) -> set[str]:
    """Return staged yt_short-* ids that have an explicit owner-approved decision.

    Exact string match only against `staged`. Rejected / missing / api-by / other
    bots never pass. Card decisions may name yt_short IDs in their text fields
    (or in a local dashboard card snapshot when the KV title was truncated).
    """
    matched: set[str] = set()
    if not isinstance(decisions, dict):
        return matched
    cards = dashboard_cards if dashboard_cards is not None else {}
    for key, val in decisions.items():
        if not _is_owner_approved(val):
            continue
        cands = list(_candidate_ids(key, val))
        cands.extend(_yt_short_ids_in_text(_decision_text_blobs(key, val, cards)))
        seen: set[str] = set()
        for cand in cands:
            if cand in seen:
                continue
            seen.add(cand)
            if cand in staged:
                matched.add(cand)
    return matched


def compute_next_approved(
    existing: set[str],
    bridge_approved: set[str],
    staged: set[str],
) -> list[str]:
    """Idempotent merge rules for the yt_short-* subset managed by the bridge.

    - Non-yt_short entries in existing approvals are preserved untouched.
    - yt_short-* entries are exactly the intersection of staged ∩ explicitly approved.
      (so a previously approved yt_short that is no longer approved, or no longer
      staged, is dropped; an unapproved yt_short is never kept.)
    """
    preserved = {i for i in existing if not i.startswith(YT_SHORT_PREFIX)}
    # Only bridge-approved ∩ currently staged may appear as yt_short approvals
    yt = {i for i in bridge_approved if i in staged and i.startswith(YT_SHORT_PREFIX)}
    return sorted(preserved | yt)


def fetch_decisions(
    url: str | None = None,
    token: str | None = None,
    decisions_file: Path | str | None = None,
) -> dict[str, Any]:
    """Load decisions from a local JSON dump or GET /api/decisions."""
    if decisions_file is not None:
        raw = Path(decisions_file).read_text(encoding="utf-8-sig")
        data = json.loads(raw)
        if isinstance(data, dict) and "decisions" in data and isinstance(data["decisions"], dict):
            return data["decisions"]
        if isinstance(data, dict):
            return data
        raise ValueError("decisions file must be a JSON object")

    endpoint = url or config.DECISIONS_URL
    # Allowed for the ytsu read token: GET /api/decisions(?bot=) and
    # GET /api/packet/<YYYY-MM-DD>/decisions. Default is /api/decisions.
    tok = token or os.environ.get("YTSU_REVIEW_DESK_TOKEN") or _token_from_file()
    if not tok:
        raise RuntimeError(
            "No review dashboard token. Set YTSU_REVIEW_DESK_TOKEN or "
            "YTSU_REVIEW_DESK_TOKEN_FILE (or place UPLOAD_TOKEN at the default path)."
        )
    # Cloudflare blocks urllib's default User-Agent; send a normal browser UA.
    # Never log or print the token.
    req = urllib.request.Request(
        endpoint,
        headers={
            "Authorization": f"Bearer {tok}",
            "Accept": "application/json",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            status = getattr(resp, "status", None) or resp.getcode()
            body = resp.read().decode("utf-8")
            # stash for callers that want status without re-fetching
            fetch_decisions.last_status = status  # type: ignore[attr-defined]
    except urllib.error.HTTPError as e:
        # Do not include response body/headers (may echo auth).
        raise RuntimeError(f"decisions fetch failed: HTTP {e.code}") from None
    data = json.loads(body)
    if isinstance(data, dict) and "decisions" in data and isinstance(data["decisions"], dict):
        return data["decisions"]
    if isinstance(data, dict):
        return data
    raise ValueError("unexpected decisions API payload")


def _token_from_file() -> str | None:
    candidates = []
    env_path = os.environ.get("YTSU_REVIEW_DESK_TOKEN_FILE")
    if env_path:
        candidates.append(Path(env_path))
    candidates.append(config.HOME / "review_desk_token.txt")
    candidates.append(Path("./review-desk/.secrets/UPLOAD_TOKEN.txt"))
    for p in candidates:
        try:
            if p.is_file():
                t = p.read_text(encoding="utf-8-sig").strip()
                if t:
                    return t
        except OSError:
            continue
    return None


def sync_approvals(
    *,
    decisions: dict[str, Any] | None = None,
    decisions_file: Path | str | None = None,
    review_dir: Path | None = None,
    approvals_path: Path | None = None,
    dry_run: bool = False,
    url: str | None = None,
    token: str | None = None,
    dashboard_cards: dict[str, str] | None = None,
    dashboard_file: Path | str | None = None,
) -> dict[str, Any]:
    """Fetch decisions (unless provided), match staged yt_short-* approvals, write file.

    Returns a summary dict; does not upload or schedule anything.
    """
    rev = Path(review_dir or config.REVIEW_DIR)
    apath = Path(approvals_path or config.APPROVALS_PATH)
    staged = staged_yt_short_ids(rev)
    dec = decisions if decisions is not None else fetch_decisions(
        url=url, token=token, decisions_file=decisions_file
    )
    cards = dashboard_cards if dashboard_cards is not None else load_dashboard_cards(dashboard_file)
    matched = approved_matching_staged(dec, staged, cards)
    existing = _load_path(apath)
    next_list = compute_next_approved(existing, matched, staged)
    added = sorted(set(next_list) - existing)
    removed = sorted(existing - set(next_list))
    summary = {
        "staged_yt_short": sorted(staged),
        "matched_approved": sorted(matched),
        "added": added,
        "removed": removed,
        "approved": next_list,
        "dry_run": dry_run,
        "path": str(apath),
        "dashboard_cards_loaded": len(cards),
    }
    if not dry_run:
        apath.parent.mkdir(parents=True, exist_ok=True)
        payload = {"approved": next_list}
        apath.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return summary


def _load_path(p: Path) -> set[str]:
    if not p.exists():
        return set()
    data = json.loads(p.read_text(encoding="utf-8-sig"))
    ids = data.get("approved", []) if isinstance(data, dict) else data
    return {i for i in ids if isinstance(i, str)}
