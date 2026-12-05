"""Write review items (exact text) + _NEW_SINCE_REVIEW.txt index."""
import json, datetime as dt
from pathlib import Path
from . import config

def write_item(item: dict, review_dir: Path | None = None) -> Path:
    d = Path(review_dir or config.REVIEW_DIR); d.mkdir(parents=True, exist_ok=True)
    p = d / f"{item['item_id']}.md"
    m = item["metadata"]
    p.write_text(
        f"# [AI-generated] YouTube Short — {item['persona']} — {item['item_id']}\n\n"
        f"- Video file: {item['video_path']}\n- Caption source: {item.get('source','')}\n"
        f"- Privacy on upload: {item.get('privacy', config.DEFAULT_PRIVACY)}\n"
        f"- containsSyntheticMedia: true (required)\n\n"
        f"## Exact title\n{m['title']}\n\n## Exact description\n{m['description']}\n\n"
        f"## Exact tags\n{', '.join(m['tags'])}\n\n"
        f"To approve, add this exact ID to approvals.json: `{item['item_id']}`\n"
        f"DECISION: [ ] APPROVE  [ ] EDIT: ______  [ ] SKIP\n", encoding="utf-8")
    (d / f"{item['item_id']}.json").write_text(json.dumps(item, indent=2), encoding="utf-8")
    idx = d / "_NEW_SINCE_REVIEW.txt"
    old = idx.read_text(encoding="utf-8") if idx.exists() else ""
    line = f"{dt.date.today().isoformat()} | {item['persona']} Short: {m['title'][:60]} | {p.resolve()}\n"
    idx.write_text(line + old, encoding="utf-8")  # newest at top
    return p

def load_item(item_id: str, review_dir: Path | None = None) -> dict:
    d = Path(review_dir or config.REVIEW_DIR)
    return json.loads((d / f"{item_id}.json").read_text(encoding="utf-8"))
