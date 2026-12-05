"""CLI: genkey | auth <persona> | stage ... | upload | run-daily | quota | sync-approvals"""
import argparse, os, sys, re
from pathlib import Path
from . import config, metadata, review, dedup, approvals

def main(argv=None):
    # Fresh Windows shells often miss User-scoped YTSU_TOKEN_KEY; load quietly.
    config.ensure_token_key()
    ap = argparse.ArgumentParser(prog="ytsu")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("genkey")
    a = sp.add_parser("auth"); a.add_argument("persona", choices=list(config.PERSONAS))
    s = sp.add_parser("stage"); s.add_argument("persona", choices=list(config.PERSONAS))
    s.add_argument("video"); s.add_argument("caption_file"); s.add_argument("--item-id")
    u = sp.add_parser("upload"); u.add_argument("item_id"); u.add_argument("--live", action="store_true")
    r = sp.add_parser("run-daily"); r.add_argument("--live", action="store_true")
    sp.add_parser("quota")
    sa = sp.add_parser("sync-approvals", help="Bridge review dashboard decisions -> approvals.json (yt_short-* only)")
    sa.add_argument("--decisions-file", help="Local JSON dump of /api/decisions (offline/tests)")
    sa.add_argument("--dashboard-file", help="Local dashboard queue/cards JSON (full card text for truncated titles)")
    sa.add_argument("--dry-run", action="store_true")
    sa.add_argument("--url", help="Override decisions API URL")
    args = ap.parse_args(argv)
    live_ok = lambda f: f and os.environ.get("YTSU_LIVE") == "1"

    if args.cmd == "genkey":
        from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())
    elif args.cmd == "auth":
        from .auth import run_auth, AuthRefused
        try:
            run_auth(args.persona)
            print(f"Saved encrypted token for {args.persona}")
        except AuthRefused as e:
            print(str(e))
            return 2
    elif args.cmd == "stage":
        parsed = metadata.parse_caption_file(Path(args.caption_file), args.persona)
        item_id = args.item_id or f"yt_short-{args.persona}-" + re.sub(r"\W+", "-", Path(args.caption_file).stem).strip("-").lower()
        item = {"item_id": item_id, "persona": args.persona, "video_path": str(Path(args.video).resolve()),
                "source": parsed["source"], "caption": parsed["caption"], "privacy": config.DEFAULT_PRIVACY,
                "containsSyntheticMedia": True,
                "metadata": metadata.build(args.persona, parsed["caption"], explicit_title=parsed.get("title"))}
        print(review.write_item(item))
    elif args.cmd == "upload":
        from .uploader import upload, Refused
        try:
            print(upload(review.load_item(args.item_id), live=live_ok(args.live)))
        except Refused as e:
            print(f"REFUSED: {e}"); return 2
    elif args.cmd == "run-daily":
        from .uploader import upload, Refused
        approved = approvals.load(); done = set()
        for f in sorted(Path(config.REVIEW_DIR).glob("*.json")):
            item = review.load_item(f.stem)
            if item["item_id"] not in approved or item["persona"] in done:
                continue
            try:
                print(item["persona"], upload(item, live=live_ok(args.live))); done.add(item["persona"])
            except Refused as e:
                print(f"{item['item_id']}: REFUSED: {e}")
    elif args.cmd == "quota":
        c = dedup.connect(); d = dedup.today()
        print(f"{d}: {dedup.units_used(c, d)} / {config.DAILY_QUOTA} units (ceiling {config.QUOTA_SAFETY_CEILING})")
    elif args.cmd == "sync-approvals":
        from . import bridge
        summary = bridge.sync_approvals(
            decisions_file=args.decisions_file,
            dashboard_file=args.dashboard_file,
            dry_run=args.dry_run,
            url=args.url,
        )
        import json as _json
        print(_json.dumps(summary, indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
