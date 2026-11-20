"""Regression checks for evaluation information boundaries and aggregation."""
from types import SimpleNamespace

import numpy as np
import pytest

from evaluation.evaluate import (EvaluationRecommender, bootstrap_interval, cold_rank,
                                 cold_training, dataset_manifest, paired_comparison,
                                 prepare_dataset, summarise_lists)
from freehour.recommender import FreeHourRecommender, UserProfile


@pytest.fixture(scope="module")
def evaluation_data(catalogue):
    activities, vocab = catalogue
    return prepare_dataset(activities, vocab, seed=2026, n_users=60, cold_limit=12)


def test_cold_background_excludes_every_target_user(evaluation_data):
    data = evaluation_data
    background = cold_training(data)
    target = set(data["cohort"])
    assert target and target.isdisjoint(u for u, _, _ in background)
    assert len(background) == sum(u not in target for u, _, _ in data["ratings"])
    train_pairs = {(u, i) for u, i, _ in data["train"]}
    assert train_pairs.isdisjoint((u, i) for u, rows in data["query"].items() for i, _ in rows)


def test_hidden_support_does_not_change_candidates():
    class InspectingRanker:
        def rank_all(self, profile, exclude, mode, k):
            assert profile.ratings == {1: 5}
            assert set(exclude) == {1}
            return list(range(2, 2 + k))
    data = {"support": {4: {1: 5, 2: 4, 3: 5}}, "query": {4: [(99, 5)]}, "quiz": {4: {"tea": 1}}}
    assert 2 in cold_rank(InspectingRanker(), data, user=4, n=1)


def test_population_is_the_same_for_accuracy_and_coverage():
    ids = list(range(1, 21))
    rec = SimpleNamespace(features=SimpleNamespace(ids=ids, index={i: i - 1 for i in ids}, similarity=np.eye(20)),
                          interaction_share=np.full(20, 1 / 20))
    result, raw = summarise_lists({1: ids[:10], 2: ids[10:]}, {1: {1}, 2: set()}, rec, 200, 7)
    assert result["coverage"] == 0.5 and result["precision@10"] == 0.1
    assert result["evaluated_users"] == 1 and result["excluded_users"] == 1
    assert raw[2]["exclusion_reason"] == "no_relevant_query"


def test_pairing_preserves_identical_users_and_negative_effects():
    raw = {u: {"included": True, "metrics": {"precision@10": value, "ndcg@10": value}}
           for u, value in enumerate([0.0, 0.3, 1.0])}
    result = paired_comparison(raw, raw, 200, 18)
    assert result["precision@10"]["low"] == result["precision@10"]["high"] == 0
    negative = bootstrap_interval([-0.1, -0.2, -0.3], 200, 18)
    assert negative["high"] < 0
    assert negative == bootstrap_interval([-0.1, -0.2, -0.3], 200, 18)


def test_frozen_manifests_are_reproducible(catalogue, evaluation_data):
    activities, vocab = catalogue
    again = prepare_dataset(activities, vocab, seed=2026, n_users=60, cold_limit=12)
    assert dataset_manifest(again) == dataset_manifest(evaluation_data)


def test_weight_audit_matches_production_and_cap(evaluation_data, catalogue):
    activities, _ = catalogue
    production = FreeHourRecommender(activities, evaluation_data["train"])
    audit = EvaluationRecommender(activities, evaluation_data["train"])
    u = evaluation_data["cohort"][0]
    for n in (0, 1, 3, 5, 20):
        profile = UserProfile(tag_weights=evaluation_data["quiz"][u], ratings=dict(list(evaluation_data["support"][u].items())[:n]))
        expected, _ = production.score_all(profile)
        actual, _ = audit.score_all(profile)
        np.testing.assert_allclose(actual, expected)
        audit.fixed_alpha = 0.3
        fixed, _ = audit.score_all(profile)
        if n >= 5:
            np.testing.assert_array_equal(fixed, actual)
        audit.fixed_alpha = None


def test_http_authentication_failures_are_counted(monkeypatch):
    from evaluation import benchmark
    class RefusingOpener:
        def open(self, request, timeout):
            raise OSError("connection refused")
    monkeypatch.setattr(benchmark.urllib.request, "build_opener", lambda *args: RefusingOpener())
    result = benchmark.load_test("http://127.0.0.1:1", users=3, seconds=0.01)
    assert result["requests"] == 0 and result["errors"] == 3
    assert result["error_counts"] == {"authentication: OSError": 3}
