import json, pytest
from cryptography.fernet import Fernet
from ytsu import config

@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("YTSU_TOKEN_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(config, "TOKEN_DIR", tmp_path / "tokens")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "APPROVALS_PATH", tmp_path / "approvals.json")
    monkeypatch.setattr(config, "REVIEW_DIR", tmp_path / "review")
    return tmp_path

def approve(tmp_path, *ids):
    (tmp_path / "approvals.json").write_text(json.dumps({"approved": list(ids)}))
