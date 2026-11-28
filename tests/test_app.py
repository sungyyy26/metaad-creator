import pytest

import app as webapp
import meta_lib


@pytest.fixture
def client(tmp_path, monkeypatch):
    for name in ("DB_PATH", "UPLOADS_DB_PATH", "SCORES_DB_PATH", "SAJU_DB_PATH", "AUDIT_DB_PATH", "ALLOWED_USERS_PATH"):
        monkeypatch.setattr(webapp, name, str(tmp_path / f"{name}.json"))
    monkeypatch.setenv("META_ACCESS_TOKEN", "t")
    return webapp.app.test_client()


def test_index_and_security_headers(client):
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]


def test_csrf_blocks_foreign_origin(client):
    assert client.post("/feedback", data={"message": "x"}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/feedback", data={"message": "x"}).status_code == 200


def test_budget_validation(client):
    bad = [{"adset_id": "me/adaccounts", "new_budget": 5}, {"adset_id": "1", "new_budget": "abc"}, {"adset_id": "1", "new_budget": 1e12}]
    res = client.post("/apply_budget_changes", json={"items": bad}).get_json()["results"]
    assert all(not r["ok"] for r in res)


def test_large_change_needs_confirmation(client, monkeypatch):
    monkeypatch.setattr(meta_lib, "update_adset_budget", lambda *a: None)
    monkeypatch.setattr(meta_lib, "ensure_adset_active", lambda *a: {"status": "ACTIVE"})
    item = {"adset_id": "1", "new_budget": 100, "live_current_budget": 10, "adset_name": "x"}
    r = client.post("/apply_budget_changes", json={"items": [item]})
    assert r.status_code == 409 and r.get_json()["needs_confirm"]
    r = client.post("/apply_budget_changes", json={"items": [item], "confirm_large": True})
    assert r.get_json()["results"][0]["ok"]


def test_budget_rollback(client, monkeypatch):
    calls = []
    monkeypatch.setattr(meta_lib, "update_adset_budget", lambda t, i, b: calls.append((i, b)))
    monkeypatch.setattr(meta_lib, "ensure_adset_active", lambda *a: {"status": "ACTIVE"})
    item = {"adset_id": "42", "new_budget": 12, "live_current_budget": 10, "adset_name": "x"}
    client.post("/apply_budget_changes", json={"items": [item]})
    req = webapp.load_requests()[-1]
    r = client.post(f"/rollback_budget/{req['id']}").get_json()
    assert r["ok"] and calls[-1] == ("42", 10.0)
    assert client.post(f"/rollback_budget/{req['id']}").get_json()["rolled_back"] == 0


def test_audit_log_records_writes(client, monkeypatch):
    monkeypatch.setattr(meta_lib, "update_adset_budget", lambda *a: None)
    monkeypatch.setattr(meta_lib, "ensure_adset_active", lambda *a: {"status": "ACTIVE"})
    client.post("/apply_budget_changes", json={"items": [{"adset_id": "1", "new_budget": 5}]})
    assert any(r["action"] == "apply_budget_changes" for r in webapp._load_json_list(webapp.AUDIT_DB_PATH))


def test_game_score_limits(client):
    assert client.post("/game_score", data={"game": "mole", "score": 9999}).status_code == 400
    assert client.post("/game_score", data={"game": "mole", "score": 20}).status_code == 200
    assert client.post("/game_score", data={"game": "mole", "score": 21}).status_code == 429


def test_meta_path_guard():
    for p in ("../me", "123?x=1", "a b"):
        with pytest.raises(meta_lib.MetaApiError):
            meta_lib.api("GET", p, "t")


def test_viewer_role_blocked(monkeypatch, client):
    monkeypatch.setattr(webapp, "LOGIN_ENABLED", True)
    monkeypatch.setattr(webapp, "FAIL_CLOSED", False)
    monkeypatch.setattr(webapp, "ADMIN_EMAIL", "admin@x.com")
    webapp.upsert_allowed_user({"id": "u1", "email": "v@x.com", "role": "viewer"})
    with client.session_transaction() as s:
        s["user_email"] = "v@x.com"
    assert client.post("/apply_budget_changes", json={"items": []}).status_code == 403
    assert client.post("/budget_lookup", data={}).status_code != 403


def test_unauthenticated_post_not_audited(monkeypatch, client):
    monkeypatch.setattr(webapp, "LOGIN_ENABLED", True)
    monkeypatch.setattr(webapp, "FAIL_CLOSED", False)
    assert client.post("/delete/abc").status_code == 302
    assert webapp._load_json_list(webapp.AUDIT_DB_PATH) == []
