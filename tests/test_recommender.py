"""Unit tests for the recommendation engine."""
import math
from datetime import datetime

import numpy as np
import pytest

from freehour.recommender import Context, UserProfile
from freehour.recommender import context as rules
from freehour.recommender import metrics
from freehour.recommender.collaborative import MatrixFactorisation
from freehour.recommender.hybrid import CF_MAX_WEIGHT


def ctx(**overrides):
    base = dict(minutes=240, budget=100000, company="friends", energy=0, weather="sunny",
                time_of_day="afternoon", season="autumn", adventurous=0.0)
    base.update(overrides)
    return Context(**base)


@pytest.mark.parametrize("month, season", [
    (1, "winter"), (2, "winter"), (3, "spring"), (4, "spring"),
    (5, "spring"), (6, "summer"), (7, "summer"), (8, "summer"),
    (9, "autumn"), (10, "autumn"), (11, "autumn"), (12, "winter"),
])
def test_default_season_matches_each_calendar_month(month, season):
    assert rules.season_for(month) == season
    assert Context.from_dict({}, now=datetime(2026, month, 15)).season == season


def test_content_based_ranks_matching_tags_first(recommender):
    user = UserProfile(tag_weights={"museums": 1.0, "history": 1.0})
    top = recommender.rank_all(user, mode="content", k=5)
    for aid in top:
        assert {"museums", "history"} & set(recommender.by_id[aid]["tags"])


def test_item_similarity_is_well_formed(recommender):
    s = recommender.cf.similarity
    assert np.all(s >= 0)
    assert np.allclose(np.diag(s), 0)
    assert np.count_nonzero(s, axis=1).max() <= recommender.cf.neighbours


def test_cf_weight_grows_with_ratings_and_is_capped(recommender):
    alphas = []
    for n in (0, 2, 8, 30, 120):
        ratings = {aid: 4 for aid in recommender.features.ids[:n]}
        _, info = recommender.score_all(UserProfile(tag_weights={"tea": 1.0}, ratings=ratings))
        alphas.append(info["alpha"])
    assert alphas[0] == 0
    assert alphas == sorted(alphas)
    assert alphas[-1] <= CF_MAX_WEIGHT


def test_hard_rules_are_respected(recommender):
    user = UserProfile(tag_weights={"nature": 1.0, "hiking": 1.0})
    c = ctx(minutes=60, budget=30, weather="rainy", accessible_only=True)
    result = recommender.recommend(user, c)
    assert result["items"]
    for item in result["items"]:
        a = item["activity"]
        assert a["cost_cny"] <= 30
        assert "rainy" not in a["avoid_weather"]
        assert a["accessible"]
        assert "autumn" in a["seasons"]


def test_relaxation_explains_itself_but_never_breaks_budget(recommender):
    impossible = ctx(minutes=10, budget=0, company="family", weather="rainy", time_of_day="night")
    pool, relaxed = rules.candidates(recommender.activities, impossible, min_results=6)
    assert relaxed, "an extreme context should relax at least one soft rule"
    assert all(a["cost_cny"] == 0 for a in pool)
    assert all("rainy" not in a["avoid_weather"] for a in pool)


def test_diversity_reranking_increases_intra_list_diversity(recommender):
    user = UserProfile(tag_weights={"photography": 1.0})
    plain = recommender.rank_all(user, k=10)
    diverse = recommender.rank_all(user, k=10, diversity=0.5)
    sim, index = recommender.features.similarity, recommender.features.index
    assert metrics.intra_list_diversity(diverse, sim, index) > metrics.intra_list_diversity(plain, sim, index)


def test_personalisation_off_ignores_the_profile(recommender):
    a = UserProfile(tag_weights={"gym": 1.0}, ratings={29: 5}, personalised=False)
    b = UserProfile(tag_weights={"reading": 1.0}, ratings={115: 5}, personalised=False)
    ra = [i["activity"]["id"] for i in recommender.recommend(a, ctx(include_done=True))["items"]]
    rb = [i["activity"]["id"] for i in recommender.recommend(b, ctx(include_done=True))["items"]]
    assert ra == rb
    assert recommender.recommend(a, ctx())["mode"] == "popular"


def test_nonpersonalised_results_ignore_history_preferences_and_dislikes(recommender):
    context = ctx(adventurous=0.8)
    expected = recommender.recommend(UserProfile(personalised=False), context)
    ids = [item["activity"]["id"] for item in expected["items"]]
    different = UserProfile(tag_weights={"museums": 1.0}, ratings={ids[0]: 5},
                            feedback={ids[1]: "dislike", ids[2]: "like"},
                            prefs={"energy": 3, "setting": "outdoor", "budget": "free"},
                            personalised=False)
    assert recommender.recommend(different, context) == expected
    _, info = recommender.score_all(different)
    assert info["signals"] == 0 and info["alpha"] == 0
    explicit = recommender.recommend(different, context, exclude=[ids[0]])
    assert ids[0] not in [item["activity"]["id"] for item in explicit["items"]]
    free = recommender.recommend(different, ctx(budget=0, weather="rainy"))
    assert free["items"]
    assert all(item["activity"]["cost_cny"] == 0 for item in free["items"])
    assert all("rainy" not in item["activity"]["avoid_weather"] for item in free["items"])


def test_relaxed_duration_reason_names_the_extra_time():
    activity = {"duration_min": 45, "cost_cny": 0, "setting": "indoor", "social": ["family"],
                "eco": True, "accessible": True}
    reason = rules.reasons(activity, ctx(minutes=30))[0]
    assert reason == "Needs 15 min extra (takes about 45 min); time limit relaxed"
    assert rules.reasons(activity, ctx(minutes=60))[0] == "Fits your 1 h (takes about 45 min)"


def test_context_defaults_are_safe_for_nested_null_and_nonfinite_values():
    for data in ([1], "bad", None):
        assert Context.from_dict(data).minutes == 120
    for value in (None, [], {}, float("inf"), "1e309", "NaN", True):
        result = Context.from_dict({"minutes": value, "adventurous": value})
        assert result.minutes == 120 and result.adventurous == 0.3
    assert Context.from_dict({"accessible_only": "false"}).accessible_only is False
    with pytest.raises(ValueError):
        Context.from_dict({"minutes": "1e309"}, strict=True)


def test_disliked_and_done_activities_are_not_suggested(recommender):
    user = UserProfile(tag_weights={"street-food": 1.0}, ratings={61: 5}, feedback={66: "dislike"})
    ids = {i["activity"]["id"] for i in recommender.recommend(user, ctx(), n=20)["items"]}
    assert 66 not in ids and 61 not in ids
    ids_with_done = {i["activity"]["id"] for i in recommender.recommend(user, ctx(include_done=True), n=40)["items"]}
    assert 66 not in ids_with_done


def test_every_recommendation_is_explained(recommender):
    user = UserProfile(tag_weights={"art": 1.0, "crafts": 1.0}, ratings={149: 5, 43: 4})
    result = recommender.recommend(user, ctx(adventurous=0.8))
    assert len(result["items"]) == 6
    assert all(item["reasons"] for item in result["items"])
    explorers = [i for i in result["items"] if i["exploration"]]
    assert len(explorers) <= 1
    for item in explorers:
        assert item["reasons"][0].startswith("Something different")


def test_context_from_untrusted_input_falls_back_to_safe_defaults():
    c = Context.from_dict({"minutes": "abc", "company": "<script>", "weather": 42, "adventurous": "x", "budget": -5})
    assert c.minutes == 120 and c.company == "solo" and c.weather == "sunny"
    assert c.adventurous == 0.3 and c.budget == 0


def test_metric_functions_on_a_toy_example():
    recommended, relevant = [1, 2, 3, 4], {2, 4, 9}
    assert metrics.precision_at_k(recommended, relevant, 4) == 0.5
    assert math.isclose(metrics.recall_at_k(recommended, relevant, 4), 2 / 3)
    assert 0 < metrics.ndcg_at_k(recommended, relevant, 4) < 1
    assert metrics.ndcg_at_k([2, 4, 9], relevant, 3) == 1.0
    assert metrics.hit_rate_at_k([5, 6], relevant, 2) == 0.0


def test_matrix_factorisation_learns_something(catalogue):
    activities, vocab = catalogue
    from freehour.synthetic import generate
    _, ratings = generate(activities, vocab["tags"], n_users=80, seed=3)
    ids = [a["id"] for a in activities]
    mf = MatrixFactorisation(epochs=15).fit(ratings, ids)
    user_ratings = {aid: r for u, aid, r in ratings if u == 0}
    pred = mf.predict(user_ratings)
    assert np.all((pred >= 1) & (pred <= 5))
    mean = np.mean([r for _, _, r in ratings])
    fitted = metrics.rmse([(pred[ids.index(a)], r) for a, r in user_ratings.items()])
    baseline = metrics.rmse([(mean, r) for r in user_ratings.values()])
    assert fitted < baseline
