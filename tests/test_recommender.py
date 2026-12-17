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


def test_known_interest_tags_use_precomputed_feature_vectors(recommender, monkeypatch):
    def unexpected_transform(_documents):
        raise AssertionError("known tags should not be transformed for every request")

    monkeypatch.setattr(recommender.features.vectorizer, "transform", unexpected_transform)
    vector = recommender.features.tag_vector({"nature": 1.0, "walking": 0.5})
    assert np.isfinite(vector).all() and np.linalg.norm(vector) == pytest.approx(1.0)


def test_item_similarity_is_well_formed(recommender):
    # Verify core ItemCF invariants: non-negative shrunk similarities, zero diagonal, and top-k cap.
    s = recommender.cf.similarity
    assert np.all(s >= 0)
    assert np.allclose(np.diag(s), 0)
    assert np.count_nonzero(s, axis=1).max() <= recommender.cf.neighbours


def test_user_cf_ceiling_grows_with_history_and_bounds_candidate_weights(recommender):
    alphas = []
    for n in (0, 2, 8, 30, 120):
        ratings = {aid: 4 for aid in recommender.features.ids[:n]}
        _, info = recommender.score_all(UserProfile(tag_weights={"tea": 1.0}, ratings=ratings))
        assert info["alpha"] == pytest.approx(CF_MAX_WEIGHT * n / (n + 8))
        assert np.all(info["cf_weight"] <= info["alpha"])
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
    for data in ({"energy": 2.9}, {"minutes": 59.9}, {"typo_weather": "rainy"}):
        with pytest.raises(ValueError):
            Context.from_dict(data, strict=True)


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


@pytest.mark.parametrize("source", ["shown", "rated", "disliked"])
def test_relaxation_counts_only_activities_still_available(recommender, source):
    situation = ctx(minutes=60, budget=0, company="solo", weather="rainy", time_of_day="morning")
    exact = [a["id"] for a in recommender.activities if rules.fits(a, situation)]
    assert len(exact) >= 6
    user = UserProfile()
    exclude = []
    if source == "rated":
        user.ratings = dict.fromkeys(exact, 4)
    elif source == "disliked":
        user.feedback = dict.fromkeys(exact, "dislike")
    else:
        exclude = exact

    result = recommender.recommend(user, situation, exclude=exclude)
    assert len(result["items"]) == 6
    assert result["relaxed"]
    for card in result["items"]:
        activity = card["activity"]
        assert activity["id"] not in exact
        assert rules.fits(activity, situation, rules.RELAX_ORDER)


def test_empty_pool_has_no_relaxation_to_report(recommender):
    result = recommender.recommend(UserProfile(), ctx(), exclude=recommender.features.ids)
    assert result["items"] == []
    assert result["relaxed"] == []


def test_displayed_match_uses_context_weighted_ranking_score(recommender):
    user = UserProfile(tag_weights={"museums": 1.0, "art": 0.9})
    situation = ctx(energy=1)
    relevance, _ = recommender.score_all(user)
    for card in recommender.recommend(user, situation)["items"]:
        activity = card["activity"]
        index = recommender.features.index[activity["id"]]
        score = relevance[index] * (0.75 + 0.25 * rules.soft_score(activity, situation))
        assert card["match"] == round(100 * score)


def test_standalone_cf_uses_popularity_for_a_cold_profile(recommender):
    user = UserProfile()
    assert recommender.rank_all(user, mode="cf") == recommender.rank_all(user, mode="popular")
    assert recommender.rank_all(user, k=0) == []


def test_mmr_cached_similarities_preserve_the_greedy_order(recommender):
    positions = [0, 2, 4, 5, 10]
    scores = np.array([0.5, 0.5, 0.4, 0.9, 0.8])
    chosen = []
    while len(chosen) < len(positions):
        def utility(candidate):
            redundancy = max((recommender.features.similarity[positions[candidate], positions[other]]
                              for other in chosen), default=0.0)
            return 0.7 * scores[candidate] / max(scores) - 0.3 * redundancy

        remaining = [i for i in range(len(positions)) if i not in chosen]
        chosen.append(max(remaining, key=utility))
    assert recommender._mmr(positions, scores, 0.7, len(positions)) == chosen


def test_cf_neighbour_ties_choose_the_same_id_after_catalogue_reordering():
    from freehour.recommender.collaborative import ItemCF

    ratings = [(user, aid, value) for user, values in enumerate([(5, 5, 5, 1), (1, 1, 1, 5)])
               for aid, value in zip((11, 20, 30, 90), values)]
    for item_order in ([11, 20, 30, 90], [30, 90, 20, 11]):
        model = ItemCF(neighbours=1).fit(ratings, item_order)
        positive = np.flatnonzero(model.similarity[model.index[11]])
        assert [model.item_ids[i] for i in positive] == [20]


def test_wuhan_context_uses_local_season_and_hour_across_utc_midnight():
    from datetime import datetime, timezone
    now = datetime(2026, 2, 28, 23, 30, tzinfo=timezone.utc)
    context = Context.from_dict({}, now=now)
    assert (context.season, context.time_of_day) == ("spring", "morning")


def test_zero_requested_cards_cannot_yield_an_exploration_pick(recommender):
    assert recommender.recommend(UserProfile(), Context(adventurous=1), n=0)["items"] == []


def test_new_user_cf_confidence_is_zero(recommender):
    user = UserProfile(tag_weights={"nature": 1})
    scores, info = recommender.score_all(user)
    assert np.count_nonzero(recommender.cf.confidence({})) == 0
    assert info["data_confidence"] == info["rated_items"] == 0
    assert np.all(info["cf_weight"] == 0)
    np.testing.assert_allclose(scores, 0.9 * info["cb"] + 0.1 * recommender.popularity)


def test_no_similar_neighbours_gives_low_cf_weight(recommender, monkeypatch):
    # Weak links can produce a CF estimate but supply no confidence in the blend.
    ids = recommender.features.ids
    sim = np.zeros_like(recommender.cf.similarity)
    sim[1, 0] = np.nextafter(0.15, 0.0)
    monkeypatch.setattr(recommender.cf, "similarity", sim)
    scores, info = recommender.score_all(UserProfile(ratings={ids[0]: 4}))
    assert np.isfinite(info["cf"][1])
    assert info["valid_neighbours"][1] == info["cf_weight"][1] == 0
    assert scores[1] == pytest.approx(0.9 * info["cb"][1] + 0.1 * info["popularity"][1])


def test_co_liked_popularity_uses_history_and_falls_back_without_support(catalogue):
    from freehour.recommender import FreeHourRecommender

    items = catalogue[0][:4]
    a, b, c, d = [item["id"] for item in items]
    model = FreeHourRecommender(items, [(1, a, 5), (1, b, 4), (2, a, 4), (2, b, 5),
                                        (3, a, 5), (3, c, 4), (3, d, 2)])
    user = UserProfile(ratings={a: 5})
    _, warm = model.score_all(user)
    _, legacy = model.score_all(user, "legacy_hybrid")
    np.testing.assert_allclose(legacy["popularity"], model.popularity)
    assert warm["popularity"][1] == pytest.approx(model.popularity[1] + (1 - model.popularity[1]) / 9)
    assert warm["popularity"][2] == pytest.approx(model.popularity[2] * 8 / 9)
    assert warm["popularity"][3] == model.popularity[3]
    model.update_ratings([(1, a, 5)])
    _, refreshed = model.score_all(user)
    np.testing.assert_allclose(refreshed["popularity"], model.popularity)


def test_strong_neighbours_increase_cf_weight(recommender, monkeypatch):
    # Candidate 2 has the highest CF estimate but only one weak neighbour. Candidate
    # 3 has two credible links. Holding CB and POP fixed isolates the ranking change.
    from freehour.recommender import content

    ids = recommender.features.ids
    sim = np.zeros_like(recommender.cf.similarity)
    sim[2, :2] = [0.14, 0]
    sim[3, :2] = [0.8, 0.2]
    sim[4, 1] = 0.6  # lower observed prediction on the catalogue-wide normalisation scale
    monkeypatch.setattr(recommender.cf, "similarity", sim)
    monkeypatch.setattr(recommender, "popularity", np.full(len(ids), 0.5))
    monkeypatch.setattr(content, "content_scores", lambda features, profile: np.ones(len(ids)))
    user = UserProfile(ratings={ids[0]: 5, ids[1]: 1})
    scores, info = recommender.score_all(user)
    assert info["data_confidence"] == pytest.approx(2 / 10)
    assert info["valid_neighbours"][3] == 2 and info["neighbour_coverage"][3] == 1
    assert info["neighbour_strength"][3] == pytest.approx(0.5)
    assert info["cf_weight"][2] == 0
    assert info["cf_weight"][3] == pytest.approx(0.3 * 0.2 * 0.5)
    assert scores[3] > scores[2]
    candidates = {ids[2], ids[3]}
    exclude = set(ids) - candidates
    assert recommender.rank_all(user, exclude=exclude) == [ids[3], ids[2]]
    assert recommender.rank_all(user, exclude=exclude, mode="legacy_hybrid") == [ids[2], ids[3]]


def test_nan_cf_prediction_falls_back_to_content_score(recommender, monkeypatch):
    ids = recommender.features.ids
    sim = np.zeros_like(recommender.cf.similarity)
    sim[1, 0] = 0.9
    monkeypatch.setattr(recommender.cf, "similarity", sim)
    predicted = np.full(len(ids), 4.0)
    predicted[1] = np.nan
    monkeypatch.setattr(recommender.cf, "predict", lambda ratings: predicted)
    scores, info = recommender.score_all(UserProfile(ratings={ids[0]: 5}))
    assert info["neighbour_confidence"][1] > 0 and info["cf_weight"][1] == 0
    assert scores[1] == pytest.approx(0.9 * info["cb"][1] + 0.1 * info["popularity"][1])
    assert np.isfinite(scores).all()


def test_confidence_counts_threshold_and_each_known_history_item_once(recommender, monkeypatch):
    ids = recommender.features.ids
    user = UserProfile(ratings={ids[0]: 5}, feedback={ids[0]: "dislike", ids[1]: "save", -999: "like"})
    assert user.combined_ratings()[ids[0]] == 5
    sim = np.zeros_like(recommender.cf.similarity)
    sim[2, :2] = [0.15, 0.14]
    monkeypatch.setattr(recommender.cf, "similarity", sim)
    _, info = recommender.score_all(user)
    assert info["signals"] == info["rated_items"] == 2
    assert info["valid_neighbours"][2] == 1
    assert info["neighbour_strength"][2] == pytest.approx(0.15)
    assert info["neighbour_coverage"][2] == 0.5
    assert recommender.cf.confidence(user.combined_ratings())[2] == pytest.approx(0.075)
    assert info["cf_weight"][2] == pytest.approx(0.3 * (2 / 10) * 0.075)
    user.feedback.pop(ids[1])
    _, undone = recommender.score_all(user)
    assert undone["rated_items"] == 1 and undone["neighbour_coverage"][2] == 1.0
    # Removing an unrelated activity lowers the history factor but raises this candidate's weight.
    assert undone["cf_weight"][2] > info["cf_weight"][2]


def test_recommendation_cards_report_effective_weights_and_hide_private_evidence(recommender):
    user = UserProfile(ratings={1: 5, 9: 2}, feedback={44: "like"})
    _, info = recommender.score_all(user)
    fields = ("neighbour_confidence", "neighbour_strength", "neighbour_coverage", "valid_neighbours", "cf_weight")
    result = recommender.recommend(user, ctx())
    assert result["items"]
    assert result["alpha"] == pytest.approx(0.3 * 3 / 11)
    for card in result["items"]:
        k = recommender.features.index[card["activity"]["id"]]
        values = card["components"]
        assert values["popularity"] == round(float(info["popularity"][k]), 3)
        for name in fields:
            assert values[name] == pytest.approx(info[name][k])
        assert values["data_confidence"] == pytest.approx(3 / 11)
        assert values["rated_items"] == 3 and 0 <= values["cf_weight"] <= result["alpha"]

    user.personalised = False
    private = recommender.recommend(user, ctx())
    assert private["mode"] == "popular" and private["alpha"] == 0
    for card in private["items"]:
        assert all(card["components"][name] is None for name in (*fields, "data_confidence", "rated_items"))
