import json
from unittest import mock
import pytest
from ytsu import tokens, metadata, review, dedup, uploader, config, approvals
from tests.conftest import approve

CAP = "Monday reset. Coffee and weekend highlights. #GameDay #CollegeFootball"

def make_item(tmp_path, iid="yt_short-channel_a-1", persona="channel_a", content=b"vid1"):
    v = tmp_path / f"{iid}.mp4"; v.write_bytes(content)
    title = f"Test Short {iid[-24:]} #Shorts"
    return {"item_id": iid, "persona": persona, "video_path": str(v), "containsSyntheticMedia": True,
            "privacy": "private", "metadata": metadata.build(persona, CAP, explicit_title=title[:100])}

def fake_yt(vid="VID123"):
    yt = mock.MagicMock()
    yt.videos.return_value.insert.return_value.next_chunk.return_value = (None, {"id": vid})
    return yt

def test_tokens_roundtrip_encrypted_per_persona(env):
    for p in config.PERSONAS:
        tokens.save(p, {"refresh_token": f"r-{p}"})
    assert tokens.load("channel_c")["refresh_token"] == "r-channel_c"
    raw = (env / "tokens" / "yt_channel_a.tok").read_bytes()
    assert b"r-channel_a" not in raw
    assert len(list((env / "tokens").iterdir())) == len(config.PERSONAS)

def test_unknown_persona(env):
    with pytest.raises(ValueError): tokens.save("bob", {})

def test_title_rules():
    t = metadata.build("channel_a", CAP)["title"]
    assert t.endswith("#Shorts") and len(t) < 100 and t.lower().startswith("example topic one")

def test_long_title_raises():
    import pytest
    with pytest.raises(metadata.TitleError):
        metadata.build_title("word " * 80, "keyword")

def test_explicit_title_kept_exact_with_dollar_slash():
    t = metadata.build_title("ignored", "keyword", explicit="Try $49 at example.com/listing-videos #Shorts")
    assert t == "Try $49 at example.com/listing-videos #Shorts"
    assert "$" in t and "/" in t

def test_parse_title_section(tmp_path):
    f = tmp_path / "cap.md"
    f.write_text("# x\n## Title\nExact Title Here #Shorts\n## Exact caption\n\nHello $14 / path\n")
    r = metadata.parse_caption_file(f)
    assert r["title"] == "Exact Title Here #Shorts"
    assert r["caption"].startswith("Hello $14")
    meta = metadata.build("channel_d", r["caption"], explicit_title=r["title"])
    assert meta["title"] == "Exact Title Here #Shorts"
    assert "$14" in meta["description"] and "/" in meta["description"]

def test_tags_rules():
    tags = metadata.build("channel_b", CAP)["tags"]
    assert 10 <= len(tags) <= 15 and len(",".join(tags)) <= 500 and len(set(tags)) == len(tags)

def test_description_hashtags_and_disclosure():
    d = metadata.build("channel_c", CAP)["description"]
    assert "#Shorts" in d and "#GameDay" in d and "AI-generated" in d and len(d.splitlines()) >= 4

def test_parse_exact_caption(tmp_path):
    f = tmp_path / "caption_a_x.md"
    f.write_text("# x\n- **Account:** Channel A\n\n## Exact caption\n\nHello world #GameDay\n\n## Tone notes\nfoo")
    assert metadata.parse_caption_file(f)["caption"] == "Hello world #GameDay"

def test_parse_packet_line(tmp_path):
    f = tmp_path / "p.md"
    f.write_text("1. **[AI-generated] post** — IG: Nurse on duty #Halloween || X: Short X one #Halloween\n")
    r = metadata.parse_caption_file(f)
    assert r["instagram"].startswith("Nurse on duty") and r["x"].startswith("Short X")

def test_review_index(env, tmp_path):
    p = review.write_item(make_item(tmp_path))
    idx = (env / "review" / "_NEW_SINCE_REVIEW.txt").read_text()
    assert str(p.resolve()) in idx and "channel_a" in idx
    review.write_item(make_item(tmp_path, "yt_short-channel_b-1", "channel_b"))
    assert "channel_b" in (env / "review" / "_NEW_SINCE_REVIEW.txt").read_text().splitlines()[0]
    assert "Exact title" in p.read_text()

def test_body_has_synthetic_flag(tmp_path):
    b = uploader.build_body(make_item(tmp_path))
    assert b["status"]["containsSyntheticMedia"] is True and b["status"]["privacyStatus"] == "private"

def test_refuses_unapproved(env, tmp_path):
    with pytest.raises(uploader.Refused, match="not approved"):
        uploader.upload(make_item(tmp_path), youtube=fake_yt(), live=True)

def test_score_never_counts(env, tmp_path):
    it = make_item(tmp_path); it["score"] = 0.99
    approve(env, "yt_short-channel_a")  # prefix, not exact
    with pytest.raises(uploader.Refused): uploader.upload(it, youtube=fake_yt(), live=True)

def test_refuses_synthetic_false(env, tmp_path):
    it = make_item(tmp_path); it["containsSyntheticMedia"] = False; approve(env, it["item_id"])
    with pytest.raises(uploader.Refused, match="containsSyntheticMedia"):
        uploader.upload(it, youtube=fake_yt(), live=True)

def test_dry_run_default(env, tmp_path):
    it = make_item(tmp_path); approve(env, it["item_id"]); yt = fake_yt()
    with pytest.raises(uploader.Refused, match="dry run"): uploader.upload(it, youtube=yt)
    yt.videos.assert_not_called()

@mock.patch("googleapiclient.http.MediaFileUpload")
def test_upload_ok_then_dedup(mfu, env, tmp_path):
    it = make_item(tmp_path); approve(env, it["item_id"]); yt = fake_yt()
    c = dedup.connect()
    assert uploader.upload(it, youtube=yt, conn=c, live=True) == "VID123"
    body = yt.videos.return_value.insert.call_args.kwargs["body"]
    assert body["status"]["containsSyntheticMedia"] is True
    assert mfu.call_args.kwargs["resumable"] is True
    assert dedup.units_used(c, dedup.today()) == 1600
    with pytest.raises(uploader.Refused, match="duplicate"):
        uploader.upload(it, youtube=yt, conn=c, live=True)

@mock.patch("googleapiclient.http.MediaFileUpload")
def test_same_file_different_id_dedup(mfu, env, tmp_path):
    a = make_item(tmp_path, "a", content=b"same"); b = make_item(tmp_path, "b", "channel_b", content=b"same")
    approve(env, "a", "b"); c = dedup.connect()
    uploader.upload(a, youtube=fake_yt(), conn=c, live=True)
    with pytest.raises(uploader.Refused, match="duplicate"):
        uploader.upload(b, youtube=fake_yt(), conn=c, live=True)

@mock.patch("googleapiclient.http.MediaFileUpload")
def test_one_per_channel_per_day(mfu, env, tmp_path):
    a = make_item(tmp_path, "a", content=b"1"); b = make_item(tmp_path, "b", content=b"2")
    approve(env, "a", "b"); c = dedup.connect()
    uploader.upload(a, youtube=fake_yt(), conn=c, live=True)
    with pytest.raises(uploader.Refused, match="already has"):
        uploader.upload(b, youtube=fake_yt(), conn=c, live=True)

@mock.patch("googleapiclient.http.MediaFileUpload")
def test_quota_guard(mfu, env, tmp_path):
    c = dedup.connect(); dedup.log_units(c, dedup.today(), 8000, "prior")
    it = make_item(tmp_path); approve(env, it["item_id"])
    with pytest.raises(uploader.Refused, match="quota guard"):
        uploader.upload(it, youtube=fake_yt(), conn=c, live=True)

@mock.patch("googleapiclient.http.MediaFileUpload")
def test_daily_persona_set_fits_or_hits_quota_guard(mfu, env, tmp_path):
    """PERSONAS count * UPLOAD_COST can exceed QUOTA_SAFETY_CEILING; only the first
    floor(ceiling/UPLOAD_COST) uploads succeed and the rest are refused by quota guard."""
    c = dedup.connect(); ids = []
    for i, p in enumerate(config.PERSONAS):
        it = make_item(tmp_path, f"i{i}", p, content=bytes([i])); ids.append(it)
    approve(env, *[i["item_id"] for i in ids])
    max_ok = config.QUOTA_SAFETY_CEILING // config.UPLOAD_COST
    ok = 0
    for it in ids:
        try:
            uploader.upload(it, youtube=fake_yt(), conn=c, live=True)
            ok += 1
        except uploader.Refused as e:
            assert "quota guard" in str(e)
            break
    assert ok == max_ok
    assert dedup.units_used(c, dedup.today()) == ok * config.UPLOAD_COST

def test_cli_upload_requires_env_live(env, tmp_path, monkeypatch):
    from ytsu import cli
    it = make_item(tmp_path); review.write_item(it); approve(env, it["item_id"])
    monkeypatch.delenv("YTSU_LIVE", raising=False)
    assert cli.main(["upload", it["item_id"], "--live"]) == 2

def test_cli_stage_real_social_format(env, tmp_path):
    from ytsu import cli
    f = tmp_path / "caption_a_2026-10-26_01.md"
    f.write_text(f"# t\n\n## Exact caption\n\n{CAP}\n\n## Tone notes\nx")
    v = tmp_path / "v.mp4"; v.write_bytes(b"x")
    cli.main(["stage", "channel_a", str(v), str(f)])
    item = review.load_item("yt_short-channel_a-caption_a_2026-10-26_01")
    assert item["containsSyntheticMedia"] is True

def test_parse_persona_section(tmp_path):
    f = tmp_path / "p.md"
    f.write_text("# h\n\n## channel_a (@x)\n1. **a** — IG: cap A #A || X: t\n\n## channel_c (@y)\n1. **b** — IG: cap C #B || X: k\n")
    assert metadata.parse_caption_file(f, "channel_c")["caption"].startswith("cap C")


def test_placeholder_persona_and_token_slot(env):
    assert "channel_g" in config.PERSONAS
    assert config.PERSONAS["channel_g"]["channel_id"] == "PLACEHOLDER_CHANNEL_ID"
    tokens.save("channel_g", {"refresh_token": "r-channel_g"})
    assert tokens.load("channel_g")["refresh_token"] == "r-channel_g"
    assert (env / "tokens" / "yt_channel_g.tok").exists()


def test_bridge_only_exact_approved_yt_short(env, tmp_path):
    from ytsu import bridge
    rev = env / "review"
    rev.mkdir(parents=True, exist_ok=True)
    staged = {
        "item_id": "yt_short-channel_a-sample-1",
        "persona": "channel_a",
        "video_path": str(tmp_path / "a.mp4"),
        "containsSyntheticMedia": True,
        "privacy": "private",
        "metadata": metadata.build("channel_a", CAP),
    }
    (tmp_path / "a.mp4").write_bytes(b"x")
    review.write_item(staged)
    # also stage one that is NOT approved
    other = dict(staged, item_id="yt_short-channel_c-not-approved")
    review.write_item(other)

    decisions = {
        "social/yt_short-channel_a-sample-1": {"decision": "approved", "id": "yt_short-channel_a-sample-1", "bot": "social", "by": "owner"},
        "social/yt_short-channel_c-not-approved": {"decision": "rejected", "id": "yt_short-channel_c-not-approved", "bot": "social", "by": "owner"},
        "social/some-caption-post": {"decision": "approved", "id": "2026-10-24-caption-channel_a-2", "bot": "social", "by": "owner"},
        "agency/yt_short-fake": {"decision": "approved", "id": "yt_short-does-not-exist", "bot": "agency", "by": "owner"},
    }
    # seed a non-yt_short manual approval + a stale yt_short that should be dropped
    ap = env / "approvals.json"
    ap.write_text(json.dumps({"approved": ["manual-keep-me", "yt_short-stale-old"]}))

    summary = bridge.sync_approvals(decisions=decisions, dry_run=False)
    approved = set(json.loads(ap.read_text())["approved"])
    assert approved == {"manual-keep-me", "yt_short-channel_a-sample-1"}
    assert "yt_short-channel_c-not-approved" not in approved
    assert "yt_short-stale-old" not in approved
    assert "yt_short-does-not-exist" not in approved
    assert "2026-10-24-caption-channel_a-2" not in approved
    assert summary["added"] == ["yt_short-channel_a-sample-1"]
    assert "yt_short-stale-old" in summary["removed"]


def test_bridge_idempotent(env, tmp_path):
    from ytsu import bridge
    it = make_item(tmp_path, "yt_short-channel_b-idem")
    review.write_item(it)
    decisions = {
        "social/yt_short-channel_b-idem": {"decision": "approved", "id": "yt_short-channel_b-idem", "by": "owner"},
    }
    s1 = bridge.sync_approvals(decisions=decisions)
    s2 = bridge.sync_approvals(decisions=decisions)
    assert s1["approved"] == s2["approved"]
    assert s2["added"] == []
    assert s2["removed"] == []


def test_bridge_never_approves_without_explicit_approved(env, tmp_path):
    from ytsu import bridge
    it = make_item(tmp_path, "yt_short-channel_d-pending")
    review.write_item(it)
    decisions = {
        "social/yt_short-channel_d-pending": {"decision": "pending", "id": "yt_short-channel_d-pending"},
        "social/yt_short-channel_d-pending-2": {"id": "yt_short-channel_d-pending"},  # missing decision
    }
    summary = bridge.sync_approvals(decisions=decisions)
    assert summary["approved"] == []
    assert approvals.load() == set()


def test_bridge_decisions_file_and_cli(env, tmp_path):
    from ytsu import bridge, cli
    it = make_item(tmp_path, "yt_short-npp-ok")
    review.write_item(it)
    dump = tmp_path / "decisions.json"
    dump.write_text(json.dumps({
        "decisions": {
            "social/yt_short-npp-ok": {"decision": "Approved", "id": "yt_short-npp-ok", "by": "owner"},  # case-insensitive
        }
    }))
    summary = bridge.sync_approvals(decisions_file=dump, dry_run=True)
    assert summary["matched_approved"] == ["yt_short-npp-ok"]
    assert summary["dry_run"] is True
    assert not (env / "approvals.json").exists() or "yt_short-npp-ok" not in approvals.load()

    rc = cli.main(["sync-approvals", "--decisions-file", str(dump)])
    assert rc == 0
    assert "yt_short-npp-ok" in approvals.load()


def test_bridge_hub_key_without_value_id(env, tmp_path):
    from ytsu import bridge
    it = make_item(tmp_path, "yt_short-channel_e-1")
    review.write_item(it)
    decisions = {
        "social/yt_short-channel_e-1": {"decision": "approved", "bot": "social", "by": "owner"},
    }
    summary = bridge.sync_approvals(decisions=decisions)
    assert "yt_short-channel_e-1" in summary["approved"]


def test_bridge_fetch_sends_bearer_and_browser_ua(env, monkeypatch):
    from ytsu import bridge
    captured = {}

    class FakeResp:
        status = 200
        def read(self):
            return b"{}"
        def getcode(self):
            return 200
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=30):
        captured["url"] = req.full_url
        captured["headers"] = {k.lower(): v for k, v in req.header_items()}
        return FakeResp()

    monkeypatch.setattr(bridge.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("YTSU_REVIEW_DESK_TOKEN", "test-token-not-real")
    out = bridge.fetch_decisions(url="https://review-desk.example.workers.dev/api/decisions")
    assert out == {}
    assert captured["url"].endswith("/api/decisions")
    assert captured["headers"].get("authorization") == "Bearer test-token-not-real"
    ua = captured["headers"].get("user-agent", "")
    assert "Mozilla/5.0" in ua
    assert "Python-urllib" not in ua


def test_auth_prompt_forces_account_picker():
    from ytsu import auth
    assert "select_account" in auth.AUTH_PROMPT
    assert "consent" in auth.AUTH_PROMPT


def test_auth_refuses_wrong_channel(env, tmp_path, monkeypatch, capsys):
    from ytsu import auth
    # Pretend OAuth returned creds
    fake_creds = mock.MagicMock()
    fake_creds.to_json.return_value = json.dumps({"refresh_token": "r-wrong", "token": "t"})

    class FakeFlow:
        @classmethod
        def from_client_secrets_file(cls, *a, **k):
            return cls()
        def run_local_server(self, **kwargs):
            assert kwargs.get("prompt") == auth.AUTH_PROMPT
            assert "select_account" in kwargs.get("prompt", "")
            return fake_creds

    monkeypatch.setattr(config, "CLIENT_SECRET", tmp_path / "client_secret.json")
    (tmp_path / "client_secret.json").write_text("{}")
    monkeypatch.setattr("google_auth_oauthlib.flow.InstalledAppFlow", FakeFlow)

    def fake_mine(creds):
        return {"id": "UCxxxxxxxxxxxxxxxxxxxOTHR", "title": "Some Other Channel", "handle": "@other_channel"}
    monkeypatch.setattr(auth, "_channel_mine", fake_mine)

    with pytest.raises(auth.AuthRefused) as ei:
        auth.run_auth("channel_a")
    msg = str(ei.value)
    assert "Wrong channel: got Some Other Channel" in msg
    assert "@example_channel_a" in msg
    assert tokens.load("channel_a") is None  # must not save


def test_auth_saves_when_channel_matches(env, tmp_path, monkeypatch):
    from ytsu import auth
    fake_creds = mock.MagicMock()
    fake_creds.to_json.return_value = json.dumps({"refresh_token": "r-channel_a", "token": "t"})

    class FakeFlow:
        @classmethod
        def from_client_secrets_file(cls, *a, **k):
            return cls()
        def run_local_server(self, **kwargs):
            assert kwargs.get("prompt") == "select_account consent"
            return fake_creds

    monkeypatch.setattr(config, "CLIENT_SECRET", tmp_path / "client_secret.json")
    (tmp_path / "client_secret.json").write_text("{}")
    monkeypatch.setattr("google_auth_oauthlib.flow.InstalledAppFlow", FakeFlow)
    monkeypatch.setattr(
        auth,
        "_channel_mine",
        lambda creds: {
            "id": "UCxxxxxxxxxxxxxxxxxxxxxA",
            "title": "Example Channel A",
            "handle": "@example_channel_a",
        },
    )
    assert auth.run_auth("channel_a") == "channel_a"
    assert tokens.load("channel_a")["refresh_token"] == "r-channel_a"


def test_cli_auth_mismatch_exits_2(env, tmp_path, monkeypatch):
    from ytsu import auth, cli
    monkeypatch.setattr(config, "CLIENT_SECRET", tmp_path / "client_secret.json")
    (tmp_path / "client_secret.json").write_text("{}")

    def boom(persona, port=0):
        raise auth.AuthRefused("Wrong channel: got Some Other Channel, pick @example_channel_a on the Google picker")
    monkeypatch.setattr(auth, "run_auth", boom)
    # cli imports run_auth inside the branch — patch where cli will import from
    import ytsu.auth as auth_mod
    monkeypatch.setattr(auth_mod, "run_auth", boom)
    assert cli.main(["auth", "channel_a"]) == 2


def test_bridge_requires_owner_by(env, tmp_path):
    from ytsu import bridge
    it = make_item(tmp_path, "yt_short-channel_a-api")
    review.write_item(it)
    # api / missing by must never approve
    for decisions in (
        {"social/yt_short-channel_a-api": {"decision": "approved", "id": "yt_short-channel_a-api", "by": "api"}},
        {"social/yt_short-channel_a-api": {"decision": "approved", "id": "yt_short-channel_a-api"}},
        {"social/yt_short-channel_a-api": "approved"},
    ):
        summary = bridge.sync_approvals(decisions=decisions, dry_run=True)
        assert summary["matched_approved"] == []


def test_bridge_dashboard_card_names_yt_short_ids(env, tmp_path):
    from ytsu import bridge
    ids = [
        "yt_short-channel_d-studio_caption_2026-10-30_01",
        "yt_short-channel_g-caption_g_2026-10-30_01",
        "yt_short-channel_e-channel_e_caption_2026-10-30_01",
    ]
    for iid, persona in zip(ids, ["channel_d", "channel_g", "channel_e"]):
        review.write_item(make_item(tmp_path, iid, persona))
    # KV title truncated mid-id (as live worker does at 200 chars)
    truncated = (
        'Shorts staged for Fri Oct 30 (batches) D, G, E: the uploader '
        'auto-rewrote titles and dropped "$" and "/" from descriptions, so it was NOT '
        'uploaded. Approve the exact IDs yt_short-channel_d-studio_capt'
    )
    assert len(truncated) == 200
    decisions = {
        "dashboard/d-b6e315ac7957": {
            "bot": "dashboard",
            "id": "d-b6e315ac7957",
            "title": truncated,
            "decision": "approved",
            "note": "",
            "by": "owner",
            "bulk": False,
        }
    }
    full_item = (
        "Approve the exact IDs yt_short-channel_d-studio_caption_2026-10-30_01, "
        "yt_short-channel_g-caption_g_2026-10-30_01, "
        "yt_short-channel_e-channel_e_caption_2026-10-30_01 only if OK"
    )
    cards = {"d-b6e315ac7957": full_item}
    summary = bridge.sync_approvals(decisions=decisions, dashboard_cards=cards, dry_run=False)
    assert set(summary["matched_approved"]) == set(ids)
    assert set(approvals.load()) == set(ids)


def test_bridge_ignores_partial_yt_short_token_without_card(env, tmp_path):
    from ytsu import bridge
    iid = "yt_short-channel_d-studio_caption_2026-10-30_01"
    review.write_item(make_item(tmp_path, iid, "channel_d"))
    decisions = {
        "dashboard/d-b6e315ac7957": {
            "bot": "dashboard",
            "id": "d-b6e315ac7957",
            "title": "Approve yt_short-channel_d-studio_capt",  # truncated; not exact
            "decision": "approved",
            "by": "owner",
        }
    }
    summary = bridge.sync_approvals(decisions=decisions, dashboard_cards={}, dry_run=True)
    assert summary["matched_approved"] == []

def test_missing_or_empty_video_file(env, tmp_path):
    it = make_item(tmp_path)
    approve(env, it["item_id"])
    it["video_path"] = ""
    with pytest.raises(uploader.Refused, match="video file missing"):
        uploader.upload(it, youtube=fake_yt(), live=True)
    it["video_path"] = str(tmp_path / "no-such.mp4")
    with pytest.raises(uploader.Refused, match="video file missing"):
        uploader.upload(it, youtube=fake_yt(), live=True)

@mock.patch("googleapiclient.http.MediaFileUpload")
def test_upload_retries_then_succeeds(mfu, env, tmp_path, monkeypatch):
    monkeypatch.setattr(uploader.time, "sleep", lambda s: None)
    it = make_item(tmp_path)
    approve(env, it["item_id"])
    yt = fake_yt()
    req = yt.videos.return_value.insert.return_value
    req.next_chunk.side_effect = [RuntimeError("503 backend"), (None, {"id": "VID999"})]
    c = dedup.connect()
    assert uploader.upload(it, youtube=yt, conn=c, live=True) == "VID999"
    assert req.next_chunk.call_count == 2
    assert dedup.already_uploaded(c, it["item_id"], dedup.file_hash(it["video_path"]))

@mock.patch("googleapiclient.http.MediaFileUpload")
def test_upload_api_error_does_not_record_id(mfu, env, tmp_path, monkeypatch):
    monkeypatch.setattr(uploader.time, "sleep", lambda s: None)
    it = make_item(tmp_path)
    approve(env, it["item_id"])
    yt = fake_yt()
    req = yt.videos.return_value.insert.return_value
    req.next_chunk.side_effect = RuntimeError("503 backend")
    c = dedup.connect()
    with pytest.raises(RuntimeError, match="503"):
        uploader.upload(it, youtube=yt, conn=c, live=True)
    assert req.next_chunk.call_count == 3
    sha = dedup.file_hash(it["video_path"])
    assert not dedup.already_uploaded(c, it["item_id"], sha)

