"""Hard approval gate: only exact item IDs in approvals.json count. Scores never count."""
import json
from . import config

def load() -> set[str]:
    p = config.APPROVALS_PATH
    if not p.exists():
        return set()
    data = json.loads(p.read_text(encoding="utf-8-sig"))
    ids = data.get("approved", []) if isinstance(data, dict) else data
    return {i for i in ids if isinstance(i, str)}

def is_approved(item_id: str) -> bool:
    return item_id in load()
