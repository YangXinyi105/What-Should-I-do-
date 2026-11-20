"""Integration tests for the REST API, including security and privacy behaviour."""
import json
import pytest

from freehour import db
from tests.conftest import HEADERS


def test_mutating_requests_need_the_csrf_header(client):
    assert client.post("/api/demo").status_code == 403
    assert client.post("/api/demo", headers=HEADERS).status_code == 200


def test_registration_is_validated(client):
    bad = [({"username": "ab", "password": "longenough"}, 400),
           ({"username": "has space", "password": "longenough"}, 400),
           ({"username": "valid_name", "password": "short"}, 400)]
    for payload, status in bad:
        assert client.post("/api/register", json=payload, headers=HEADERS).status_code == status
    assert client.post("/api/register", json={"username": "valid_name", "password": "longenough"}, headers=HEADERS).status_code == 201
    assert client.post("/api/register", json={"username": "valid_name", "password": "longenough"}, headers=HEADERS).status_code == 409


def test_passwords_are_hashed_never_stored_plainly(app, client):
    client.post("/api/register", json={"username": "hashme", "password": "plain-text-secret"}, headers=HEADERS)
    conn = db.connect(app.config["DB_PATH"])
    row = conn.execute("SELECT password_hash, salt FROM users WHERE username = 'hashme'").fetchone()
    assert row["password_hash"] != "plain-text-secret" and len(row["password_hash"]) == 64 and row["salt"]


def test_wrong_password_and_lockout(client):
    client.post("/api/register", json={"username": "locky", "password": "right-password"}, headers=HEADERS)
    for _ in range(5):
        assert client.post("/api/login", json={"username": "locky", "password": "nope"}, headers=HEADERS).status_code == 401
    assert client.post("/api/login", json={"username": "locky", "password": "right-password"}, headers=HEADERS).status_code == 429


def test_sql_injection_does_not_bypass_login(client):
    attack = {"username": "' OR '1'='1", "password": "' OR '1'='1"}
    assert client.post("/api/login", json=attack, headers=HEADERS).status_code == 401


def test_recommendations_require_sign_in(client):
    assert client.post("/api/recommendations", json={}, headers=HEADERS).status_code == 401


def test_onboarded_user_gets_six_explained_recommendations(user):
    res = user.post("/api/recommendations", headers=HEADERS,
                    json={"context": {"minutes": 180, "budget": 150, "company": "friends", "weather": "sunny"}})
    data = res.get_json()
    assert res.status_code == 200 and data["mode"] == "personalised"
    assert len(data["items"]) == 6
    assert all(item["reasons"] and 0 <= item["match"] <= 100 for item in data["items"])


def test_like_learns_tags_but_respects_deleted_tags(user):
    user.delete("/api/profile/tags/architecture", headers=HEADERS)            # the user rejects this tag
    user.post("/api/feedback", json={"activity_id": 9, "action": "like"}, headers=HEADERS)   # bridge: walking, architecture...
    profile = user.get("/api/profile").get_json()
    active = {t["tag"] for t in profile["tags"]}
    assert "walking" in active
    assert "architecture" not in active and "architecture" in profile["removed_tags"]


def test_rating_validation_and_persistence(user):
    for bad in (0, 6, "x", None):
        assert user.post("/api/ratings", json={"activity_id": 1, "rating": bad}, headers=HEADERS).status_code == 400
    ok = user.post("/api/ratings", json={"activity_id": 1, "rating": 4}, headers=HEADERS)
    assert ok.status_code == 200 and ok.get_json()["state"]["rating"] == 4


def test_turning_personalisation_off_switches_to_popular_mode(user):
    user.put("/api/profile/settings", json={"personalised": False}, headers=HEADERS)
    data = user.post("/api/recommendations", json={"context": {}}, headers=HEADERS).get_json()
    assert data["mode"] == "popular"
    assert all("personalisation is off" in item["reasons"][0] for item in data["items"])


def test_export_contains_own_data_but_no_secrets(app, user):
    res = user.get("/api/profile/export")
    assert res.status_code == 200 and "attachment" in res.headers["Content-Disposition"]
    payload = json.loads(res.data)
    assert payload["account"]["username"] == "tester"
    assert {r["activity"] for r in payload["ratings"]} == {"Hubei Provincial Museum", "Hot dry noodle breakfast at Hubu Alley"}
    secrets = db.connect(app.config["DB_PATH"]).execute(
        "SELECT password_hash, salt FROM users WHERE username = 'tester'").fetchone()
    text = res.data.decode("utf-8")
    assert secrets["password_hash"] not in text and secrets["salt"] not in text
    assert "password_hash" not in payload["account"] and "salt" not in payload["account"]


def test_delete_account_erases_every_trace(app, user):
    conn = db.connect(app.config["DB_PATH"])
    uid = conn.execute("SELECT id FROM users WHERE username = 'tester'").fetchone()["id"]
    assert user.delete("/api/profile", json={"confirm": "nope"}, headers=HEADERS).status_code == 400
    assert user.delete("/api/profile", json={"confirm": "DELETE"}, headers=HEADERS).get_json() == {"deleted": True}
    conn = db.connect(app.config["DB_PATH"])
    for table in ("users", "user_tags", "ratings", "reactions", "sessions"):
        column = "id" if table == "users" else "user_id"
        assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {column} = ?", (uid,)).fetchone()[0] == 0
    assert user.get("/api/me").status_code == 401


def test_security_headers_are_sent(client):
    res = client.get("/api/meta")
    assert "default-src 'self'" in res.headers["Content-Security-Policy"]
    assert res.headers["X-Frame-Options"] == "DENY"
    assert res.headers["X-Content-Type-Options"] == "nosniff"


def test_session_cookie_is_http_only(client):
    res = client.post("/api/demo", headers=HEADERS)
    cookie = res.headers.get("Set-Cookie", "")
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie


@pytest.mark.parametrize("payload", [
    {"context": ["bad"]}, {"context": "bad"},
    {"context": {"minutes": "1e309"}}, {"context": {"budget": "NaN"}},
    {"context": {"energy": []}}, {"context": {"adventurous": float("inf")}},
    {"context": {"accessible_only": "false"}}, {"context": {"company": {}}},
    {"exclude": None}, {"exclude": {}}, {"exclude": [[1]]}, {"exclude": [True]},
])
def test_recommendations_reject_invalid_nested_inputs(user, payload):
    res = user.post("/api/recommendations", headers=HEADERS, json=payload)
    assert res.status_code == 400
    assert isinstance(res.get_json()["error"], str)


def test_optional_context_and_finite_bounds_remain_supported(user):
    default = user.post("/api/recommendations", headers=HEADERS, json={"context": None})
    assert default.status_code == 200
    res = user.post("/api/recommendations", headers=HEADERS,
                    json={"context": {"minutes": 1e300, "budget": -100, "adventurous": 20}})
    assert res.status_code == 200
    assert res.get_json()["context"]["minutes"] == 1440
    assert res.get_json()["context"]["budget"] == 0
    assert res.get_json()["context"]["adventurous"] == 1


@pytest.mark.parametrize("payload", [
    {"tags": None}, {"tags": [["museums"]]}, {"prefs": []}, {"ratings": None},
    {"consent": "false"}, {"prefs": {"energy": True}},
    {"ratings": {"1": 3.9}}, {"ratings": {"1": True}},
])
def test_onboarding_rejects_invalid_data_before_writing(user, payload):
    before = user.get("/api/profile").get_json()
    res = user.post("/api/onboarding", headers=HEADERS, json=payload)
    assert res.status_code == 400
    assert user.get("/api/profile").get_json() == before


def test_duplicate_onboarding_tags_are_saved_once(user):
    res = user.post("/api/onboarding", headers=HEADERS,
                    json={"consent": True, "tags": ["museums", "history", "museums"]})
    assert res.status_code == 200
    selected = [t["tag"] for t in user.get("/api/profile").get_json()["tags"] if t["source"] == "quiz"]
    assert selected == ["history", "museums"]


@pytest.mark.parametrize("value", [3.9, True, float("inf"), float("nan"), [], {}])
def test_rating_rejects_non_integer_values(user, value):
    res = user.post("/api/ratings", headers=HEADERS, json={"activity_id": 1, "rating": value})
    assert res.status_code == 400
    assert all(r["activity"]["id"] != 1 for r in user.get("/api/profile").get_json()["rated"])


def test_nonpersonalised_api_uses_context_without_history_filters(app, user):
    user.put("/api/profile/settings", headers=HEADERS, json={"personalised": False})
    body = {"context": {"minutes": 240, "budget": 150, "company": "friends",
                        "weather": "sunny", "time_of_day": "afternoon", "season": "autumn"}}
    first = user.post("/api/recommendations", headers=HEADERS, json=body).get_json()
    first_ids = [i["activity"]["id"] for i in first["items"]]
    user.post("/api/feedback", headers=HEADERS, json={"activity_id": first_ids[0], "action": "dislike"})
    same = user.post("/api/recommendations", headers=HEADERS, json=body).get_json()
    assert [i["activity"]["id"] for i in same["items"]] == first_ids
    other = app.test_client()
    other.post("/api/register", headers=HEADERS, json={"username": "other_user", "password": "test-password"})
    other.put("/api/profile/settings", headers=HEADERS, json={"personalised": False})
    other_result = other.post("/api/recommendations", headers=HEADERS, json=body).get_json()
    assert [i["activity"]["id"] for i in other_result["items"]] == first_ids
    explicit = user.post("/api/recommendations", headers=HEADERS,
                         json={**body, "exclude": [first_ids[0]]}).get_json()
    assert first_ids[0] not in [i["activity"]["id"] for i in explicit["items"]]


def test_mutating_json_must_be_an_object(user):
    for raw in ("null", "[]", '{"broken":'):
        res = user.put("/api/profile/settings", headers=HEADERS, data=raw, content_type="application/json")
        assert res.status_code == 400 and res.get_json()["error"]
    assert user.put("/api/profile/settings", headers=HEADERS, json={"personalised": "false"}).status_code == 400


def test_profile_tags_reject_nonfinite_weights_and_nested_tags(user):
    for payload in ({"tag": []}, {"tag": "museums", "weight": "NaN"},
                    {"tag": "museums", "weight": "1e309"}, {"tag": "museums", "weight": True}):
        assert user.put("/api/profile/tags", headers=HEADERS, json=payload).status_code == 400


def test_insights_separates_demo_and_registered_account_activity(app, client):
    fresh = client.get("/api/insights").get_json()["dataset"]
    assert fresh["real_users"] == 0 and fresh["real_ratings"] == 0
    assert fresh["demo_users"] == 1 and fresh["demo_ratings"] == 8
    conn = db.connect(app.config["DB_PATH"])
    demo_sources = conn.execute(
        "SELECT DISTINCT r.source FROM ratings r JOIN users u ON u.id = r.user_id WHERE u.username = ?",
        (db.DEMO_USERNAME,)).fetchall()
    conn.close()
    assert [row["source"] for row in demo_sources] == ["synthetic"]
    client.post("/api/demo", headers=HEADERS)
    assert client.post("/api/ratings", headers=HEADERS, json={"activity_id": 3, "rating": 5}).status_code == 200
    after_demo = client.get("/api/insights").get_json()["dataset"]
    assert after_demo["real_users"] == 0 and after_demo["real_ratings"] == 0
    assert after_demo["demo_ratings"] == 9
    assert client.post("/api/register", headers=HEADERS,
                       json={"username": "insights_user", "password": "test-password"}).status_code == 201
    assert client.post("/api/ratings", headers=HEADERS, json={"activity_id": 3, "rating": 4}).status_code == 200
    after_registration = client.get("/api/insights").get_json()["dataset"]
    assert after_registration["real_users"] == 1 and after_registration["real_ratings"] == 1
    assert after_registration["demo_ratings"] == 9


def test_recommendations_honour_the_61st_explicit_exclusion(app, user):
    context = {"minutes": 1440, "budget": 100000, "company": "friends", "weather": "sunny",
               "time_of_day": "afternoon", "season": "autumn", "include_done": True, "adventurous": 0}
    initial = user.post("/api/recommendations", headers=HEADERS, json={"context": context}).get_json()
    target = initial["items"][0]["activity"]["id"]
    ids = list(app.extensions["freehour"].by_id)
    excluded = [aid for aid in ids if aid != target][:60] + [target]
    result = user.post("/api/recommendations", headers=HEADERS,
                       json={"context": context, "exclude": excluded}).get_json()
    assert not {item["activity"]["id"] for item in result["items"]}.intersection(excluded)


def test_recommendations_can_exclude_the_entire_catalogue(app, user):
    ids = list(app.extensions["freehour"].by_id)
    assert len(ids) > 60
    result = user.post("/api/recommendations", headers=HEADERS,
                       json={"context": {"minutes": 1440, "include_done": True}, "exclude": ids})
    assert result.status_code == 200 and result.get_json()["items"] == []
