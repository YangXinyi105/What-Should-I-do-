"""Regression checks for evaluation information boundaries and aggregation."""
from types import SimpleNamespace

import numpy as np
import pytest

from evaluation.evaluate import (bootstrap_interval, cold_rank,
                                 cold_training, dataset_manifest, paired_comparison, paired_coverage,
                                 prepare_dataset, summarise_lists)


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


def test_coverage_bootstrap_uses_paired_catalogue_unions():
    # Both users in the global arm recommend the same item. The new arm covers two.
    left = {1: {"included": True, "recommended": [10]}, 2: {"included": True, "recommended": [11]}}
    right = {1: {"included": True, "recommended": [10]}, 2: {"included": True, "recommended": [10]}}
    result = paired_coverage(left, right, [10, 11, 12, 13], 1000, 7)
    assert result["mean"] == 0.25 and result["low"] == 0.0 and result["high"] == 0.25
    identical = paired_coverage(left, left, [10, 11, 12, 13], 1000, 7)
    assert identical["low"] == identical["high"] == 0


def test_paired_metrics_require_the_same_population():
    before = {0: {"included": True, "metrics": {"precision@10": 0.2, "ndcg@10": 0.2}}}
    after = {0: {"included": False}}
    with pytest.raises(ValueError, match="identical"):
        paired_comparison(before, after, 10, 7)


def test_http_authentication_failures_are_counted(monkeypatch):
    from evaluation import benchmark
    class RefusingOpener:
        def open(self, request, timeout):
            raise OSError("connection refused")
    monkeypatch.setattr(benchmark.urllib.request, "build_opener", lambda *args: RefusingOpener())
    result = benchmark.load_test("http://127.0.0.1:1", users=3, seconds=0.01)
    assert result["requests"] == 0 and result["errors"] == 3
    assert result["error_counts"] == {"authentication: OSError": 3}


@pytest.mark.parametrize("failure", [OSError("disk full"), KeyboardInterrupt()])
def test_failed_evaluation_preserves_the_last_published_run(tmp_path, monkeypatch, failure):
    from evaluation import evaluate
    from evaluation.artifacts import atomic_json
    manifest = tmp_path / "metrics.json"
    atomic_json(manifest, {"charts": []})
    old = manifest.read_bytes()
    raw = tmp_path / "per_user.jsonl"
    raw.write_bytes(b"previous measurements")

    def interrupted(stage, pilot, chart_issue):
        (stage / raw.name).write_text("partial measurements", encoding="utf-8")
        raise failure

    monkeypatch.setattr(evaluate, "compute_run", interrupted)
    with pytest.raises(type(failure)):
        evaluate.publish_run(tmp_path)
    assert manifest.read_bytes() == old and raw.read_bytes() == b"previous measurements"
    assert {p.name for p in tmp_path.iterdir()} == {"metrics.json", "per_user.jsonl", ".evaluation.lock"}


def test_competing_writer_leaves_the_active_publication_untouched(tmp_path):
    from evaluation.artifacts import atomic_json, publication_lock
    lock = tmp_path / ".test.lock"
    manifest = tmp_path / "metrics.json"
    with publication_lock(lock):
        atomic_json(manifest, {"complete": True})
        with pytest.raises(RuntimeError, match="Another writer"):
            with publication_lock(lock):
                pytest.fail("second writer acquired the same lock")
    with publication_lock(lock):
        with pytest.raises(ValueError):
            atomic_json(manifest, {"invalid": float("nan")})
    assert manifest.read_text(encoding="utf-8").strip() == '{\n  "complete": true\n}'


def test_chart_render_failure_preserves_the_published_metrics(tmp_path, monkeypatch):
    from evaluation import evaluate
    from evaluation.artifacts import atomic_json
    report = {"charts": [], "artifacts": {"chart_data.json": "test-hash"}}
    manifest = tmp_path / "metrics.json"
    atomic_json(manifest, report)
    atomic_json(tmp_path / "chart_data.json", {})
    monkeypatch.setattr(evaluate, "chart_unavailable_reason", lambda: None)
    monkeypatch.setattr(evaluate, "verify_snapshot", lambda *_: {})

    def interrupted(result, chart_data, stage):
        (stage / "algorithms.png").write_bytes(b"partial")
        raise OSError("chart destination unavailable")

    monkeypatch.setattr(evaluate, "chart_outputs", interrupted)
    original = manifest.read_bytes()
    with pytest.raises(OSError, match="chart destination"):
        evaluate.publish_run(tmp_path, charts_only=True)
    assert manifest.read_bytes() == original and not (tmp_path / "algorithms.png").exists()
@pytest.mark.parametrize("failures", [1, 5])
def test_windows_publish_retry(tmp_path, monkeypatch, failures):
    from evaluation import evaluate
    from pathlib import Path

    stage, dest = tmp_path / "stage", tmp_path / "published"
    stage.mkdir()
    rename = Path.rename
    calls = []

    def temporarily_locked(path, target):
        calls.append(target)
        if len(calls) <= failures:
            err = PermissionError("directory is busy")
            err.winerror = 5
            raise err
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", temporarily_locked)
    monkeypatch.setattr(evaluate.time, "sleep", lambda _: None)
    if failures == 5:
        with pytest.raises(PermissionError):
            evaluate.promote_run(stage, dest)
        assert stage.exists() and not dest.exists() and len(calls) == 5
    else:
        evaluate.promote_run(stage, dest)
        assert dest.exists() and len(calls) == 2
