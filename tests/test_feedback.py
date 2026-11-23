"""Feedback must depend on current choices, including at the weight bounds."""
import pytest

from tests.conftest import HEADERS


def tags(user):
    return {row["tag"]: row["weight"] for row in user.get("/api/profile").get_json()["tags"]}


def react(user, action, activity_id=9):
    response = user.post("/api/feedback", headers=HEADERS,
                         json={"activity_id": activity_id, "action": action})
    assert response.status_code == 200
    return response.get_json()["state"]


@pytest.mark.parametrize("baseline", [0.05, 0.5, 0.95, 1.0])
@pytest.mark.parametrize("actions", [
    ("like", "unlike"), ("dislike", "undislike"),
    ("like", "dislike", "undislike"), ("dislike", "like", "unlike"),
])
def test_reaction_round_trip_preserves_selected_baseline(user, baseline, actions):
    user.put("/api/profile/tags", headers=HEADERS, json={"tag": "walking", "weight": baseline})
    before = tags(user)
    for action in actions:
        react(user, action)
    assert tags(user) == before


def test_dislike_undo_does_not_invent_interests(user):
    before = tags(user)
    react(user, "dislike")
    react(user, "undislike")
    assert tags(user) == before


def test_repeated_reactions_and_saves_are_idempotent(user):
    before = tags(user)
    react(user, "like")
    liked = tags(user)
    react(user, "like")
    assert tags(user) == liked
    react(user, "save")
    react(user, "save")
    assert tags(user) == liked
    assert react(user, "unlike")["saved"] is True
    assert tags(user) == before
    react(user, "unsave")
    assert tags(user) == before


def test_overlapping_reactions_are_independent_of_order(app, user):
    activities = [a["id"] for a in app.extensions["freehour"].activities if "walking" in a["tags"]][:3]
    assert len(activities) == 3
    user.put("/api/profile/tags", headers=HEADERS, json={"tag": "walking", "weight": 0.95})
    before = tags(user)
    for aid in activities:
        react(user, "like", aid)
    assert tags(user)["walking"] == 1.0
    for aid in (activities[1], activities[0], activities[2]):
        react(user, "unlike", aid)
    assert tags(user) == before


def test_manual_edit_is_preserved_after_reaction_undo(user):
    react(user, "like")
    user.put("/api/profile/tags", headers=HEADERS, json={"tag": "walking", "weight": 0.65})
    react(user, "unlike")
    assert tags(user)["walking"] == 0.65


def test_removed_tags_stay_removed_through_reactions_and_ratings(user):
    user.delete("/api/profile/tags/walking", headers=HEADERS)
    for action in ("like", "dislike", "undislike", "save", "unsave"):
        react(user, action)
    user.post("/api/ratings", headers=HEADERS, json={"activity_id": 9, "rating": 5})
    user.delete("/api/ratings/9", headers=HEADERS)
    profile = user.get("/api/profile").get_json()
    assert "walking" not in {row["tag"] for row in profile["tags"]}
    assert "walking" in profile["removed_tags"]


@pytest.mark.parametrize("baseline", [0.05, 0.95, 1.0])
def test_rating_update_and_delete_restore_selected_baseline(user, baseline):
    user.put("/api/profile/tags", headers=HEADERS, json={"tag": "walking", "weight": baseline})
    before = tags(user)
    for value in (5, 5, 1, 4):
        assert user.post("/api/ratings", headers=HEADERS,
                         json={"activity_id": 9, "rating": value}).status_code == 200
        assert tags(user)["walking"] == pytest.approx(min(1, max(0, baseline + (value - 3) * 0.05)))
    assert user.delete("/api/ratings/9", headers=HEADERS).status_code == 200
    assert tags(user) == before


def test_profile_and_ranking_use_the_same_current_weights(app, user, monkeypatch):
    user.put("/api/profile/tags", headers=HEADERS, json={"tag": "walking", "weight": 0.5})
    react(user, "like")
    user.post("/api/ratings", headers=HEADERS, json={"activity_id": 9, "rating": 5})
    expected = {tag: weight for tag, weight in tags(user).items() if weight > 0}
    assert expected["walking"] == 0.7

    def capture(profile, context, n, exclude):
        assert profile.tag_weights == expected
        return {"items": []}

    monkeypatch.setattr(app.extensions["freehour"].recommender, "recommend", capture)
    assert user.post("/api/recommendations", headers=HEADERS, json={}).status_code == 200


def test_undoing_last_reaction_removes_it_from_export(user):
    react(user, "like")
    assert react(user, "unlike") == {"reaction": None, "saved": False, "rating": None}
    assert user.get("/api/profile/export").get_json()["reactions"] == []
