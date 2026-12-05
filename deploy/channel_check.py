"""Read-only channels.list for ytsu tokens. Never prints YTSU_TOKEN_KEY."""
import json, os, sys
from pathlib import Path

# ensure repo importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from googleapiclient.discovery import build
from ytsu import config, auth

# Expected channels come from ytsu.config.PERSONAS (see YTSU_CHANNELS_FILE).
EXPECTED = {
    k: ({"channel_id": v["channel_id"]} if str(v.get("channel_id", "")).startswith("UC") else {"handle": v.get("handle", "")})
    for k, v in config.PERSONAS.items()
    if v.get("channel_id") or v.get("handle")
}

def main():
    config.ensure_token_key()
    rows = []
    for p in EXPECTED:
        row = {
            "persona": p,
            "ok": False,
            "channel_id": None,
            "handle": None,
            "title": None,
            "match": None,
            "expected": None,
            "error": None,
        }
        try:
            creds = auth.get_credentials(p)
            yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
            resp = yt.channels().list(part="snippet", mine=True).execute()
            items = resp.get("items") or []
            if not items:
                row["error"] = "no channel for mine=true"
            else:
                ch = items[0]
                sn = ch.get("snippet") or {}
                cid = ch.get("id")
                custom = sn.get("customUrl") or ""
                if custom.startswith("@"):
                    handle = custom
                elif custom:
                    handle = "@" + custom
                else:
                    handle = None
                title = sn.get("title")
                row.update(ok=True, channel_id=cid, handle=handle, title=title)
                exp = EXPECTED[p]
                if "channel_id" in exp:
                    row["expected"] = exp["channel_id"]
                    row["match"] = cid == exp["channel_id"]
                else:
                    row["expected"] = exp["handle"]
                    got = (handle or "").lstrip("@").lower()
                    eh = exp["handle"].lstrip("@").lower()
                    row["match"] = got == eh
        except Exception as e:
            row["error"] = f"{type(e).__name__}: {str(e)[:240]}"
        rows.append(row)

    out = Path(os.environ.get("TEMP", ".")) / "ytsu_channel_check.json"
    out.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(str(out))
    for r in rows:
        print("---")
        for k in ("persona", "ok", "channel_id", "handle", "title", "expected", "match", "error"):
            print(k, r.get(k))

if __name__ == "__main__":
    main()
