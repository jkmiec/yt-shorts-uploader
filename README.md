# yt-shorts-uploader

An **approval-gated YouTube Shorts uploader** (YouTube Data API v3). It stages a Short from a video file plus a caption file, builds search-friendly metadata, and uploads only after a human has approved that exact item ID. By default every command is a dry run.

It was built by a Grok Bot agent for a small multi-channel publishing setup and is published here as a reference for human-in-the-loop upload automation.

## What it does
- **Stage:** `ytsu stage` reads a caption file (per-post files with `## Exact caption`, or packet files with `IG: ... || X: ... / TikTok: ...` lines filtered by channel section), builds a title, description and tags, and writes a review item (`review/<item_id>.md` + `.json`).
  - Title: main keyword first, under 100 characters, ends with `#Shorts`.
  - Description: search-term lines, an AI-content disclosure line, and `#Shorts` plus up to 2 caption hashtags.
  - Tags: up to 15, de-duplicated, 500 characters or fewer.
- **Approve:** a human adds the exact item ID to `approvals.json`, or `ytsu sync-approvals` bridges approvals from a review dashboard API (see below).
- **Upload:** `ytsu upload <item_id> --live` or `ytsu run-daily --live`, using a resumable `videos.insert` upload.

## Safety model
- Nothing uploads unless the item's **exact ID** is in `approvals.json`. A score or partial ID never counts.
- A live upload needs BOTH `--live` and `YTSU_LIVE=1`; otherwise it is a dry run.
- Every upload sets `status.containsSyntheticMedia=true`, and the uploader refuses items where that flag is false.
- SQLite dedup by item ID and by video file SHA-256.
- 1 upload per channel per day; a quota guard stops at `YTSU_QUOTA_CEILING` (default 9,000 of the 10,000-unit default quota; one upload costs 1,600 units).
- Default privacy is `private`.
- OAuth refresh tokens are Fernet-encrypted at rest, one file per channel; the key comes from `YTSU_TOKEN_KEY`.
- Per channel, the OAuth step checks that the signed-in YouTube channel matches the expected channel ID and refuses a wrong account.
- The approvals bridge only accepts decisions recorded by the configured human approver (`YTSU_APPROVER`), never by an API or agent identity.

## How it fits a team of Grok Bot agents
- A content agent produces videos and caption files; a social agent runs `stage` to create review items; the owner approves in a review dashboard; a routine runs `sync-approvals` then `run-daily --live`.
- Agents never write `approvals.json` themselves. That separation is the point of the design.
- Where Grok / Grok Bot is used: the code itself makes **no** Grok API calls. The agents that run the CLI, schedule it and write its code are Grok Bot agents. The AI-content disclosure is applied on every upload.

## Architecture
```
caption file + video --stage--> review/<id>.md|json --(human approves exact ID)--> approvals.json
                                                   ^                                   |
                      review dashboard API --sync-approvals (approver only)            v
                                                                       upload (dedup + quota + gates) --> YouTube
```
| Module | Role |
|---|---|
| `ytsu/metadata.py` | caption parsing, title/description/tag builders |
| `ytsu/review.py` | writes and loads review items |
| `ytsu/approvals.py` | exact-ID approval check |
| `ytsu/bridge.py` | approvals bridge from a review dashboard `/api/decisions` endpoint |
| `ytsu/uploader.py` | gates + resumable upload |
| `ytsu/dedup.py` | SQLite ledger: item/file dedup, daily counts, quota units |
| `ytsu/auth.py`, `tokens.py` | loopback OAuth per channel, encrypted token files |
| `ytsu/config.py` | channels and paths (all overridable by env vars) |
| `deploy/` | read-only channel check, example Windows scheduled task (not enabled) |

## Setup
1. **Google Cloud (one time):** create a project, enable *YouTube Data API v3*, configure the OAuth consent screen (scopes `youtube.upload`, `youtube.readonly`; publish to "In production", since refresh tokens expire after 7 days in Testing mode), create a **Desktop app** OAuth client and save its JSON as `~/.ytsu/client_secret.json`. Never commit it.
   Note: videos uploaded through the API by an unverified/unaudited API project are locked to private until the project passes YouTube's API audit.
2. **Install:**
   ```bash
   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   .venv/bin/python -m ytsu.cli genkey          # put the output in YTSU_TOKEN_KEY
   PYTHONPATH=. .venv/bin/pytest -q             # offline tests, no network
   ```
   (Windows: `.venv\Scripts\python`, and `setx YTSU_TOKEN_KEY "<key>"`.)
3. **Define channels:** copy `channels.example.json` to `~/.ytsu/channels.json` and edit names, keywords and the expected `channel_id` / `handle`. Without it the built-in placeholder channels are used.
4. **Sign in per channel** (run in a foreground terminal; the loopback listener needs it): `python -m ytsu.cli auth channel_a`. Choose the right Google account or Brand Account in the picker.

## Daily flow
```bash
python -m ytsu.cli stage channel_a ./short.mp4 ./social/caption_2026-01-01_01.md
# human reviews review/<item_id>.md and adds the exact ID to approvals.json
YTSU_LIVE=1 python -m ytsu.cli upload <item_id> --live
python -m ytsu.cli quota
```
`approvals.json` format: `{"approved": ["yt_short-channel_a-caption_2026-01-01_01"]}`.

## Approvals bridge (optional)
```bash
python -m ytsu.cli sync-approvals --decisions-file decisions.json   # offline
python -m ytsu.cli sync-approvals --dry-run
python -m ytsu.cli sync-approvals                                   # needs YTSU_REVIEW_DESK_TOKEN
```
Only staged `yt_short-*` item IDs with an explicit `decision: approved` recorded by the approver are written. It is idempotent and never invents approvals. The dashboard is any service that exposes `GET /api/decisions` in the shape used in `tests/test_all.py`.

## Configuration
See `.env.example`. Channel metadata lives in `channels.json`; paths default to `~/.ytsu`.

## Scheduling
`deploy/task_scheduler_example.cmd.txt` shows a Windows `schtasks` daily example. It is an example only and is not enabled by anything in this repo.

## License
MIT. See `LICENSE`.
