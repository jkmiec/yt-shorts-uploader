"""SEO metadata builder from a caption source captions (X / IG / TikTok)."""
import re
from pathlib import Path
from . import config

HASHTAG = re.compile(r"#(\w+)")
TITLE_MAX = 100
TAGS_CHAR_LIMIT = 500

class TitleError(ValueError):
    """Title violates YouTube hard limits; never silently rewrite."""


def parse_caption_file(path: Path, persona: str | None = None) -> dict:
    """Parse a a caption source caption file. Supports:
    - per-post files (*_caption_*.md) with an '## Exact caption' section
    - optional '## Title' for the exact YouTube title (uploaded as written)
    - packet lines with 'IG: ... || X: ...' (or 'TikTok:'/'TT:')"""
    text = Path(path).read_text(encoding="utf-8")
    if persona:  # multi-persona packets: keep only this persona's "## Name" section
        names = {"channel_d": ["channel_d", "channel_d"], "channel_e": ["example brand e", "example brand e", "channel_e"], "channel_f": ["example brand f", "channel_f"]}.get(persona, [persona, persona.replace("channel_a", "tory")])
        for sec in re.split(r"\n(?=## )", text):
            head = sec.splitlines()[0].lower() if sec else ""
            if head.startswith("## ") and any(n in head for n in names):
                text = sec; break
    title_m = re.search(r"##\s*Title\s*\n+(.+?)(?:\n##|\Z)", text, re.S)
    explicit_title = title_m.group(1).strip() if title_m else None
    m = re.search(r"##\s*Exact caption\s*\n+(.+?)(?:\n##|\Z)", text, re.S)
    if m:
        out = {"caption": m.group(1).strip(), "source": str(path)}
        if explicit_title:
            out["title"] = explicit_title
        return out
    out = {}
    for platform, key in (("TikTok", "tiktok"), ("TT", "tiktok"), ("IG", "instagram"), ("X", "x")):
        mm = re.search(rf"(?:^|\s|—\s){platform}:\s*(.+?)(?:\s\|\|\s|\n|\Z)", text)
        if mm and key not in out:
            out[key] = mm.group(1).strip()
    cap = out.get("tiktok") or out.get("instagram") or out.get("x")
    if not cap:
        raise ValueError(f"no caption found in {path}")
    result = {"caption": cap, "source": str(path), **out}
    if explicit_title:
        result["title"] = explicit_title
    return result

def _clean(s: str) -> str:
    """Light cleanup for descriptions. Keeps $, /, and : (prices and URLs)."""
    s = HASHTAG.sub("", s)
    # Drop emoji / odd symbols but keep $ / : & and common punctuation.
    s = re.sub(r"[^\w\s'’,.!?¿¡&:$/\-]", "", s)  # keep $ / : and Spanish ¿ ¡
    return re.sub(r"\s+", " ", s).strip()


def validate_youtube_title(title: str) -> str:
    """Enforce YouTube hard limits only; never rewrite or sanitize.

    Raises TitleError if title exceeds 100 chars or contains '<' or '>'.
    """
    if not isinstance(title, str) or not title.strip():
        raise TitleError("title is empty")
    if "<" in title or ">" in title:
        raise TitleError(
            f"title contains forbidden '<' or '>' characters ({len(title)} chars): {title!r}"
        )
    if len(title) > TITLE_MAX:
        raise TitleError(
            f"title exceeds YouTube {TITLE_MAX}-char limit ({len(title)} chars): {title!r}"
        )
    return title


def build_title(caption: str, keyword: str, explicit: str | None = None) -> str:
    """Build or accept an exact title. Never silently truncates or strips $ /."""
    if explicit is not None and str(explicit).strip():
        return validate_youtube_title(str(explicit).strip())
    suffix = " #Shorts"
    body = _clean(caption)
    first = re.split(r"(?<=[.!?])\s", body)[0].rstrip(".!? ")
    lead = keyword.title()
    title = f"{lead} | {first}" if keyword.lower() not in first.lower()[:40] else first
    return validate_youtube_title(title + suffix)

def build_tags(caption: str, keywords: list[str], persona_name: str) -> list[str]:
    cand = keywords + [h for h in HASHTAG.findall(caption)] + [persona_name, "shorts", "youtube shorts",
            "ai generated", "ai model", "viral shorts", "trending", "las vegas", "short video"]
    seen, tags = set(), []
    for t in cand:
        t = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", t).strip().lower()
        if t and t not in seen:
            seen.add(t); tags.append(t)
    tags = tags[:15]
    while sum(len(t) + (2 if " " in t else 0) for t in tags) + len(tags) - 1 > TAGS_CHAR_LIMIT:
        tags.pop()
    return tags

def build_description(caption: str, keywords: list[str], persona_name: str) -> str:
    tags = HASHTAG.findall(caption)[:2]
    hashtags = " ".join(["#Shorts"] + [f"#{t}" for t in tags])
    lines = [
        _clean(caption),
        f"{persona_name} — {', '.join(keywords[:3])}. New Shorts daily.",
        f"Searching for {' and '.join(keywords[:2])} content? Subscribe for more.",
        "This video contains AI-generated content.",
        hashtags,
    ]
    return "\n".join(lines)[:5000]

def build(
    persona: str,
    caption: str,
    extra_keywords: list[str] | None = None,
    explicit_title: str | None = None,
) -> dict:
    p = config.PERSONAS[persona]
    kws = (extra_keywords or []) + p["keywords"]
    return {
        "title": build_title(caption, kws[0], explicit=explicit_title),
        "description": build_description(caption, kws, p["name"]),
        "tags": build_tags(caption, kws, p["name"]),
        "categoryId": config.CATEGORY_ID,
    }
