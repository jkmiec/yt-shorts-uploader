"""SQLite dedup + quota ledger."""
import hashlib, sqlite3, datetime as dt
from pathlib import Path
from . import config

def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or config.DB_PATH
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(path))
    c.executescript("""
    CREATE TABLE IF NOT EXISTS uploads(item_id TEXT PRIMARY KEY, persona TEXT, sha256 TEXT UNIQUE,
        video_id TEXT, day TEXT, ts TEXT);
    CREATE TABLE IF NOT EXISTS quota(day TEXT, units INTEGER, what TEXT, ts TEXT);
    """)
    return c

def file_hash(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def today() -> str:
    # Quota resets at midnight Pacific; use Pacific date.
    from zoneinfo import ZoneInfo
    return dt.datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()

def already_uploaded(c, item_id: str, sha: str) -> bool:
    return c.execute("SELECT 1 FROM uploads WHERE item_id=? OR sha256=?", (item_id, sha)).fetchone() is not None

def uploads_today(c, persona: str, day: str) -> int:
    return c.execute("SELECT COUNT(*) FROM uploads WHERE persona=? AND day=?", (persona, day)).fetchone()[0]

def record_upload(c, item_id, persona, sha, video_id, day):
    c.execute("INSERT INTO uploads VALUES(?,?,?,?,?,?)",
              (item_id, persona, sha, video_id, day, dt.datetime.now().isoformat()))
    c.commit()

def units_used(c, day: str) -> int:
    return c.execute("SELECT COALESCE(SUM(units),0) FROM quota WHERE day=?", (day,)).fetchone()[0]

def log_units(c, day: str, units: int, what: str):
    c.execute("INSERT INTO quota VALUES(?,?,?,?)", (day, units, what, dt.datetime.now().isoformat()))
    c.commit()
