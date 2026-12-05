"""Gated resumable upload via videos.insert."""
from pathlib import Path
import time
from . import config, approvals, dedup, metadata

class Refused(Exception):
    pass

def build_body(item: dict) -> dict:
    m = item["metadata"]
    return {
        "snippet": {"title": m["title"], "description": m["description"],
                    "tags": m["tags"], "categoryId": m.get("categoryId", config.CATEGORY_ID)},
        "status": {"privacyStatus": item.get("privacy", config.DEFAULT_PRIVACY),
                   "selfDeclaredMadeForKids": False,
                   "containsSyntheticMedia": True},
    }

def check(item: dict, conn, sha: str, day: str):
    if item.get("containsSyntheticMedia", True) is not True:
        raise Refused("containsSyntheticMedia must be true")
    try:
        metadata.validate_youtube_title((item.get("metadata") or {}).get("title") or "")
    except metadata.TitleError as e:
        raise Refused(f"bad title for {item.get('item_id')}: {e}") from None
    if not approvals.is_approved(item["item_id"]):
        raise Refused(f"not approved: {item['item_id']} (exact ID required; scores never count)")
    if item["persona"] not in config.PERSONAS:
        raise Refused("unknown persona")
    if dedup.already_uploaded(conn, item["item_id"], sha):
        raise Refused("duplicate: already uploaded")
    if dedup.uploads_today(conn, item["persona"], day) >= config.PER_CHANNEL_DAILY:
        raise Refused(f"{item['persona']} already has {config.PER_CHANNEL_DAILY} upload today")
    used = dedup.units_used(conn, day)
    if used + config.UPLOAD_COST > config.QUOTA_SAFETY_CEILING:
        raise Refused(f"quota guard: {used} units used today, ceiling {config.QUOTA_SAFETY_CEILING}")

def upload(item: dict, youtube=None, conn=None, live: bool = False) -> str:
    """youtube: a googleapiclient resource (injected for tests)."""
    from googleapiclient.http import MediaFileUpload
    conn = conn or dedup.connect()
    day = dedup.today()
    video_path = item.get("video_path") or ""
    if not video_path or not Path(video_path).is_file():
        raise Refused(f"video file missing: {video_path!r}")
    sha = dedup.file_hash(video_path)
    check(item, conn, sha, day)
    body = build_body(item)
    assert body["status"]["containsSyntheticMedia"] is True
    if not live:
        raise Refused("dry run: pass --live to upload (YTSU_LIVE=1 also required)")
    if youtube is None:
        from googleapiclient.discovery import build
        from .auth import get_credentials
        youtube = build("youtube", "v3", credentials=get_credentials(item["persona"]))
    media = MediaFileUpload(video_path, mimetype="video/*", chunksize=8 * 1024 * 1024, resumable=True)
    req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    dedup.log_units(conn, day, config.UPLOAD_COST, f"videos.insert {item['item_id']}")
    resp = None
    failures = 0
    while resp is None:
        try:
            _status, resp = req.next_chunk(num_retries=3)
        except Exception:
            failures += 1
            if failures >= 3:
                raise
            time.sleep(0.4 * failures)
    vid = resp["id"]
    dedup.record_upload(conn, item["item_id"], item["persona"], sha, vid, day)
    return vid
