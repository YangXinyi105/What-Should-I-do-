"""Integration tests for the REST API, including security and privacy behaviour."""
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest

from freehour import auth, db
from freehour.app import create_app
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
    conn.close()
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
    other = app.test_client()
    other.post("/api/register", headers=HEADERS, json={"username": "other_owner", "password": "test-password"})
    other.post("/api/ratings", headers=HEADERS, json={"activity_id": 3, "rating": 1})
    res = user.get("/api/profile/export")
    assert res.status_code == 200 and "attachment" in res.headers["Content-Disposition"]
    payload = json.loads(res.data)
    assert payload["account"]["username"] == "tester"
    assert {r["activity"] for r in payload["ratings"]} == {"Hubei Provincial Museum", "Hot dry noodle breakfast at Hubu Alley"}
    with closing(db.connect(app.config["DB_PATH"])) as connection:
        secrets = connection.execute("SELECT password_hash, salt FROM users WHERE username = 'tester'").fetchone()
    text = res.data.decode("utf-8")
    assert secrets["password_hash"] not in text and secrets["salt"] not in text
    assert "password_hash" not in payload["account"] and "salt" not in payload["account"]


def test_delete_account_erases_every_trace(app, user):
    conn = db.connect(app.config["DB_PATH"])
    uid = conn.execute("SELECT id FROM users WHERE username = 'tester'").fetchone()["id"]
    conn.close()
    assert user.delete("/api/profile", json={"confirm": "nope"}, headers=HEADERS).status_code == 400
    assert user.delete("/api/profile", json={"confirm": "DELETE"}, headers=HEADERS).get_json() == {"deleted": True}
    conn = db.connect(app.config["DB_PATH"])
    for table in ("users", "user_tags", "ratings", "reactions", "sessions", "login_failures"):
        column = "id" if table == "users" else "user_id"
        assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {column} = ?", (uid,)).fetchone()[0] == 0
    conn.close()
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
    {"context": {"energy": 2.9}}, {"context": {"minutes": 59.9}},
    {"context": {"typo_weather": "rainy"}},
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


def test_registration_requires_opt_in_before_learning_interests(client):
    account = client.post("/api/register", headers=HEADERS,
                          json={"username": "consent_pending", "password": "test-password"}).get_json()["user"]
    assert account["personalised"] is False
    res = client.post("/api/onboarding", headers=HEADERS, json={"consent": False, "tags": ["history"]})
    assert res.status_code == 400
    assert client.get("/api/profile").get_json()["tags"] == []
    accepted = client.post("/api/onboarding", headers=HEADERS, json={"consent": False}).get_json()["user"]
    assert accepted["onboarded"] and accepted["prefs"] == {}


def test_shared_demo_is_reserved_and_survives_delete(client):
    assert client.post("/api/demo", headers=HEADERS).get_json()["user"]["demo"] is True
    assert client.delete("/api/profile", headers=HEADERS, json={"confirm": "DELETE"}).status_code == 403
    assert client.post("/api/register", headers=HEADERS,
                       json={"username": "Demo", "password": "test-password"}).status_code == 409
    assert client.post("/api/demo", headers=HEADERS).status_code == 200


def test_bootstrap_session_and_resource_responses(client):
    assert client.get("/api/meta").get_json()["user"] is None
    login = client.post("/api/demo", base_url="https://localhost", headers=HEADERS)
    assert "Secure" in login.headers["Set-Cookie"]
    meta = client.get("/api/meta", base_url="https://localhost")
    assert meta.get_json()["user"] == login.get_json()["user"]
    assert "no-store" in meta.headers["Cache-Control"]
    for path in ("/static/not-found.js", "/insights/not-found.png", "/insights/regression_1_0_log.json"):
        assert client.get(path).status_code == 404
    assert client.options("/api/recommendations").status_code == 200
    assert client.get("/").status_code == 200


def test_request_limit_returns_json(client):
    payload = {"username": "too_large", "password": "x" * 65536}
    response = client.post("/api/register", json=payload, headers=HEADERS)
    assert response.status_code == 413 and response.get_json()["error"]


def test_login_limit_survives_restart_and_expires(app, user):
    for _ in range(auth.MAX_FAILURES):
        assert user.post("/api/login", headers=HEADERS,
                         json={"username": "tester", "password": "incorrect"}).status_code == 401
    restarted = create_app(app.config["DB_PATH"]).test_client()
    payload = {"username": "tester", "password": "correct-horse"}
    assert restarted.post("/api/login", headers=HEADERS, json=payload).status_code == 429
    with closing(db.connect(app.config["DB_PATH"])) as c, c:
        c.execute("UPDATE login_failures SET first_failure = first_failure - ?", (auth.LOCKOUT_SECONDS + 1,))
    assert restarted.post("/api/login", headers=HEADERS, json=payload).status_code == 200


def test_worker_sees_ratings_and_account_deletion(app, user):
    second = create_app(app.config["DB_PATH"]).test_client()

    def stats():
        return second.get("/api/activities/3").get_json()["activity"]["stats"]

    original = stats()
    new = user.post("/api/ratings", headers=HEADERS, json={"activity_id": 3, "rating": 5}).get_json()["stats"]
    assert new["ratings"] == original["ratings"] + 1
    assert stats() == new
    updated = user.post("/api/ratings", headers=HEADERS, json={"activity_id": 3, "rating": 1}).get_json()["stats"]
    assert stats() == updated and updated["average"] < new["average"]
    assert user.delete("/api/profile", headers=HEADERS, json={"confirm": "DELETE"}).status_code == 200
    assert stats() == original


def test_concurrent_registration_and_independent_feedback(app):
    first, second = app.test_client(), app.test_client()
    gate = Barrier(2)
    payload = {"username": "parallel_user", "password": "test-password"}

    def register(client):
        gate.wait(timeout=5)
        return client.post("/api/register", headers=HEADERS, json=payload).status_code

    def feedback(client, action):
        gate.wait(timeout=5)
        return client.post("/api/feedback", headers=HEADERS, json={"activity_id": 3, "action": action}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(register, [first, second])) == [201, 409]
        for client in (first, second):
            assert client.post("/api/login", headers=HEADERS, json=payload).status_code == 200
        assert list(pool.map(feedback, [first, second], ["like", "save"])) == [200, 200]
    state = first.get("/api/activities/3").get_json()["activity"]["state"]
    assert state["saved"] and state["reaction"] == "like"


def test_expired_sessions_are_rejected_and_purged(app, client):
    assert client.post("/api/demo", headers=HEADERS).status_code == 200
    with closing(db.connect(app.config["DB_PATH"])) as c, c:
        c.execute("UPDATE sessions SET expires_at = '2000-01-01T00:00:00+00:00'")
    assert client.get("/api/me").status_code == 401
    assert client.post("/api/demo", headers=HEADERS).status_code == 200
    with closing(db.connect(app.config["DB_PATH"])) as c:
        assert c.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1


def test_insights_serves_only_charts_declared_by_current_run(client, tmp_path, monkeypatch):
    import freehour.app as webapp

    monkeypatch.setattr(webapp, "RESULTS_DIR", tmp_path)
    (tmp_path / "algorithms.png").write_bytes(b"test chart")
    metrics = tmp_path / "metrics.json"
    metrics.write_text('{"charts":[]}', encoding="utf-8")
    assert client.get("/api/insights").get_json()["charts"] == []
    assert client.get("/insights/algorithms.png").status_code == 404
    metrics.write_text('{"charts":["algorithms.png"]}', encoding="utf-8")
    assert client.get("/api/insights").get_json()["charts"] == ["algorithms.png"]
    assert client.get("/insights/algorithms.png").data == b"test chart"
    metrics.write_text('{}', encoding="utf-8")  # older runs have no manifest
    assert client.get("/api/insights").get_json()["charts"] == ["algorithms.png"]


def test_previous_tab_cannot_export_mutate_or_log_out_other_account(client):
    first = client.post("/api/demo", headers=HEADERS).get_json()["user"]
    second = client.post("/api/register", headers=HEADERS,
                         json={"username": "new_account", "password": "test-password"}).get_json()["user"]
    assert second["id"] != first["id"]
    stale = {**HEADERS, "X-FreeHour-Account": str(first["id"])}
    for response in (client.get("/api/profile/export", headers=stale),
                     client.get("/api/activities", headers=stale),
                     client.delete("/api/profile", headers=stale, json={"confirm": "DELETE"}),
                     client.post("/api/logout", headers=stale)):
        assert response.status_code == 409 and response.get_json()["code"] == "account_changed"
    assert client.get("/api/me").get_json()["user"]["id"] == second["id"]


def test_missing_or_unsupported_setup_options_preserve_existing_profile(app, user):
    before = user.get("/api/profile").get_json()
    known = [tag for group in user.get("/api/meta").get_json()["tag_groups"] for tag in group["tags"]]
    cases = ({}, {"consent": True, "tags": ["obsolete-tag"]}, {"consent": True, "tags": known[:16]})
    for payload in cases:
        response = user.post("/api/onboarding", headers=HEADERS, json=payload)
        assert response.status_code == 400 and response.is_json
        assert user.get("/api/profile").get_json() == before


def test_missing_runtime_database_can_be_restored_without_creating_a_blank_copy(app, user, tmp_path):
    from pathlib import Path

    path = Path(app.config["DB_PATH"])
    moved = tmp_path / "disconnected.db"
    path.rename(moved)
    response = user.get("/api/profile")
    assert response.status_code == 503 and response.is_json
    assert not path.exists()
    moved.rename(path)
    assert user.get("/api/profile").get_json()["user"]["username"] == "tester"


def test_busy_commit_rolls_back_and_user_can_retry(app, user, monkeypatch):
    import sqlite3

    connect = sqlite3.connect

    def immediate_timeout(*args, **kwargs):
        kwargs["timeout"] = 0
        return connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", immediate_timeout)
    with closing(db.connect(app.config["DB_PATH"])) as reader:
        # A second reader permits a write in rollback-journal mode but holds up COMMIT.
        reader.execute("BEGIN")
        reader.execute("SELECT COUNT(*) FROM reactions").fetchone()
        payload = {"activity_id": 3, "action": "save"}
        response = user.post("/api/feedback", headers=HEADERS, json=payload)
        assert response.status_code == 503 and response.headers["Retry-After"] == "1"
    assert not user.get("/api/activities/3").get_json()["activity"]["state"]["saved"]
    assert user.post("/api/feedback", headers=HEADERS, json=payload).get_json()["state"]["saved"]


def test_api_wrong_method_keeps_allow_header(client):
    response = client.get("/api/feedback")
    assert response.status_code == 405 and response.is_json
    assert "POST" in response.allow


def test_partial_metrics_survive_alongside_live_stats(client, tmp_path, monkeypatch):
    import freehour.app as webapp

    monkeypatch.setattr(webapp, "RESULTS_DIR", tmp_path)
    rows = [{"name": "Content", "precision@10": 0.25}, {"name": "CF", "coverage": 0}]
    (tmp_path / "metrics.json").write_text(json.dumps({"algorithms": rows}), encoding="utf-8")
    body = client.get("/api/insights").get_json()
    assert body["dataset"]["activities"] == 180
    assert body["evaluation"]["algorithms"] == rows


def test_bad_offline_evaluation_keeps_live_insights_usable(client, tmp_path, monkeypatch):
    import freehour.app as webapp

    monkeypatch.setattr(webapp, "RESULTS_DIR", tmp_path)
    assert client.get("/api/insights").get_json()["evaluation_status"] == "missing"
    for raw in ('{"algorithms":', '{"algorithms":[{"name": "incomplete"}]}',
                '{"metric":NaN}', r'{"note":"\ud800"}',
                '{"artifact_directory":"run-' + 'a' * 32 + '"}'):
        (tmp_path / "metrics.json").write_text(raw, encoding="utf-8")
        result = client.get("/api/insights")
        assert result.status_code == 200
        body = result.get_json()
        assert body["dataset"]["activities"] == 180
        assert body["evaluation"] is None and body["charts"] == []
        assert body["evaluation_status"] == "unavailable"
        assert client.get("/insights/metrics.json").status_code == 404


def test_open_insights_page_loads_charts_from_its_published_run(client, tmp_path, monkeypatch):
    import freehour.app as webapp

    monkeypatch.setattr(webapp, "RESULTS_DIR", tmp_path)
    for n in range(2):
        generation = "run-" + str(n) * 32
        directory = tmp_path / generation
        directory.mkdir()
        metadata = json.dumps({"artifact_directory": generation, "charts": ["algorithms.png"]})
        (directory / "metrics.json").write_text(metadata, encoding="utf-8")
        (directory / "algorithms.png").write_bytes(bytes([n]))
        (tmp_path / "metrics.json").write_text(metadata, encoding="utf-8")
        result = client.get("/api/insights").get_json()
        assert result["evaluation_status"] == "ready"
        if n == 0:
            first_url = result["chart_base"] + result["charts"][0]
    assert client.get(first_url).data == bytes([0])
    assert client.get("/insights/algorithms.png").data == bytes([1])
