"""Reproduce evaluation/PROTOCOL.md: --pilot, full run, or --charts-only."""
import argparse
import copy
import hashlib
import importlib.metadata
import importlib.util
import json
import platform
import random
import shutil
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import numpy as np

from evaluation.artifacts import artifact_directory, atomic_json, publication_lock
from freehour.catalogue import load_activities, load_vocabulary, summary, validate
from freehour.recommender import FreeHourRecommender, UserProfile
from freehour.recommender import metrics as m
from freehour.recommender.collaborative import MIN_NEIGHBOUR_SIMILARITY, MatrixFactorisation
from freehour.synthetic import generate, quiz_tags

ROOT = Path(__file__).resolve().parents[1]
RESULTS = Path(__file__).parent / "results"
K, TEST_SHARE, DEPLOYED_CAP = 10, 0.25, 0.3
SEEDS = (2026, 2027, 2028)
CAPS = (0.0, 0.1, 0.2, 0.3, 0.5, 0.7)
HISTORY_COUNTS = (0, 1, 3, 5, 10, 20)
HYBRID, LEGACY = "Hybrid (FreeHour)", "Hybrid (global baseline)"
COMPARISON_METRICS = ("precision@10", "ndcg@10", "coverage", "diversity")
PALETTE = {"Random": "#8c8c8c", "Popularity": "#555555", "Content-based": "#0072b2",
           "Item-based CF": "#009e73", "Matrix factorisation": "#e69f00",
           LEGACY: "#332288", HYBRID: "#cc79a7", "Hybrid + diversity": "#d55e00"}
METHODS = tuple(PALETTE)
MEASURES = ("precision@10", "recall@10", "ndcg@10", "hit_rate@10", "diversity", "novelty")


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def environment():
    versions = {p: importlib.metadata.version(p) for p in ("numpy", "scikit-learn", "flask")}
    for optional in ("matplotlib", "pytest"):
        try:
            versions[optional] = importlib.metadata.version(optional)
        except importlib.metadata.PackageNotFoundError:
            versions[optional] = None
    return {"python": platform.python_version(), "platform": platform.platform(), "processor": platform.processor(),
            "packages": versions}


def source_hashes():
    paths = [Path(__file__).with_name("artifacts.py"), ROOT / "freehour/synthetic.py", ROOT / "freehour/catalogue.py", Path(__file__), Path(__file__).with_name("PROTOCOL.md")]
    paths += sorted((ROOT / "freehour/recommender").glob("*.py"))
    paths += sorted((ROOT / "freehour/data").glob("*"))
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths if p.is_file()}


def split(ratings, rng):
    by_user = {}
    for u, i, r in ratings:
        by_user.setdefault(u, []).append((i, r))
    train, query = [], {}
    for u, rows in by_user.items():
        rows = rows[:]
        rng.shuffle(rows)
        if len(rows) < 15:
            train.extend((u, i, r) for i, r in rows)
            continue
        count = max(4, int(len(rows) * TEST_SHARE))
        query[u] = rows[:count]
        train.extend((u, i, r) for i, r in rows[count:])
    return train, query


def prepare_dataset(activities, vocab, seed, n_users, cold_limit):
    users, ratings = generate(activities, vocab["tags"], n_users=n_users, seed=seed)
    train, query = split(ratings, random.Random(seed))
    support = {}
    for u, i, r in train:
        support.setdefault(u, {})[i] = r
    quiz_rng = np.random.default_rng(seed)
    quiz = {u["index"]: quiz_tags(u, quiz_rng) for u in users}
    eligible = [u for u in query if len(support[u]) >= max(HISTORY_COUNTS)]
    cohort = sorted(random.Random(seed + 30000).sample(eligible, min(cold_limit, len(eligible))))
    relevant = {u: {i for i, r in rows if r >= 4} for u, rows in query.items()}
    if {(u, i) for u, i, _ in train}.intersection((u, i) for u, rows in query.items() for i, _ in rows):
        raise ValueError("Training and held-out data overlap")
    return {"seed": seed, "users": users, "ratings": ratings, "train": train, "query": query,
            "support": support, "quiz": quiz, "relevant": relevant, "cohort": cohort}


def dataset_manifest(data):
    return {"data_seed": data["seed"], "split_seed": data["seed"], "quiz_seed": data["seed"],
            "random_baseline_seed": data["seed"] + 20000, "cold_selection_seed": data["seed"] + 30000,
            "ratings": data["ratings"], "train": data["train"], "query": data["query"], "quiz": data["quiz"],
            "cold_user_ids": data["cohort"],
            "cold_support_order": {u: list(data["support"][u].items()) for u in data["cohort"]}}


def bootstrap_interval(values, repetitions, seed, confidence=0.95):
    values = np.asarray(values, dtype=float)
    if not len(values):
        raise ValueError("No users available for the requested interval")
    rng = np.random.default_rng(seed)
    means = np.empty(repetitions)
    for first in range(0, repetitions, 500):
        count = min(500, repetitions - first)
        indices = rng.integers(0, len(values), size=(count, len(values)))
        means[first:first + count] = values[indices].mean(axis=1)
    tail = (1 - confidence) / 2
    low, high = np.quantile(means, [tail, 1 - tail])
    return {"mean": float(values.mean()), "low": float(low), "high": float(high),
            "confidence": confidence, "n_users": len(values), "resamples": repetitions, "seed": seed}


def user_result(recommended, relevant, rec):
    return {"precision@10": m.precision_at_k(recommended, relevant, K),
            "recall@10": m.recall_at_k(recommended, relevant, K),
            "ndcg@10": m.ndcg_at_k(recommended, relevant, K), "hit_rate@10": m.hit_rate_at_k(recommended, relevant, K),
            "diversity": m.intra_list_diversity(recommended, rec.features.similarity, rec.features.index),
            "novelty": m.novelty(recommended, rec.interaction_share, rec.features.index)}


def summarise_lists(lists, relevant, rec, repetitions, seed):
    records = {}
    for u, ranked in lists.items():
        if len(ranked) != K or len(set(ranked)) != K:
            raise ValueError(f"Expected {K} distinct recommendations for user {u}")
        included = bool(relevant[u])
        records[u] = {"user_id": u, "included": included, "exclusion_reason": None if included else "no_relevant_query",
                      "relevant_items": sorted(relevant[u]), "recommended": ranked,
                      "metrics": user_result(ranked, relevant[u], rec)}
    accepted = [r for r in records.values() if r["included"]]
    if not accepted:
        raise ValueError("The query sets contain no relevant items")
    out = {key: round(float(np.mean([r["metrics"][key] for r in accepted])), 8) for key in MEASURES}
    out["coverage"] = round(m.catalogue_coverage((r["recommended"] for r in accepted), len(rec.features.ids)), 8)
    out["evaluated_users"], out["excluded_users"] = len(accepted), len(records) - len(accepted)
    out["confidence_intervals"] = {key: bootstrap_interval([r["metrics"][key] for r in accepted], repetitions, seed)
                                   for key in ("precision@10", "ndcg@10")}
    return out, records


def paired_comparison(left, right, repetitions, seed, confidence=0.95, measures=("precision@10", "ndcg@10")):
    users = sorted(u for u in left if left[u]["included"])
    if set(users) != {u for u in right if right[u]["included"]}:
        raise ValueError("Paired estimates require identical evaluated users")
    return {key: bootstrap_interval([left[u]["metrics"][key] - right[u]["metrics"][key] for u in users], repetitions, seed, confidence)
            for key in measures}


def paired_coverage(left, right, item_ids, repetitions, seed):
    """Resample the same users in both arms and recompute each catalogue union."""
    users = sorted(u for u in left if left[u]["included"])
    if not users or set(users) != {u for u in right if right[u]["included"]}:
        raise ValueError("Paired coverage requires identical non-empty user populations")
    ids = {item: index for index, item in enumerate(item_ids)}

    def user_masks(rows):
        masks = np.zeros((len(users), len(ids)), dtype=np.uint8)
        for index, uid in enumerate(users):
            masks[index, [ids[item] for item in rows[uid]["recommended"]]] = 1
        return np.packbits(masks, axis=1)

    def union_count(masks):
        return np.unpackbits(np.bitwise_or.reduce(masks, axis=-2), axis=-1).sum(axis=-1, dtype=int)

    first, second = user_masks(left), user_masks(right)
    estimate = (union_count(first) - union_count(second)) / len(ids)
    rng = np.random.default_rng(seed)
    differences = np.empty(repetitions)
    for start in range(0, repetitions, 200):
        batch = min(200, repetitions - start)
        sample = rng.integers(0, len(users), size=(batch, len(users)))
        differences[start:start + batch] = (union_count(first[sample]) - union_count(second[sample])) / len(ids)
    low, high = np.quantile(differences, [0.025, 0.975])
    return {"mean": float(estimate), "low": float(low), "high": float(high), "confidence": 0.95,
            "n_users": len(users), "resamples": repetitions, "seed": seed}


def save_records(stream, records, **context):
    for record in records.values():
        stream.write(json.dumps({**context, **record}, allow_nan=False) + "\n")


def cold_training(data):
    heldout = set(data["cohort"])
    background = [(u, i, r) for u, i, r in data["ratings"] if u not in heldout]
    return background


def cold_rank(rec, data, user, n, mode="hybrid"):
    visible = dict(list(data["support"][user].items())[:n])
    if len(visible) != n or set(visible).intersection(i for i, _ in data["query"][user]):
        raise ValueError(f"Invalid cold-start support for user {user} at n={n}")
    ranked = rec.rank_all(UserProfile(tag_weights=data["quiz"][user], ratings=visible), exclude=visible, mode=mode, k=K)
    if set(ranked).intersection(visible):
        raise ValueError(f"Visible support reappeared in ranking for user {user} at n={n}")
    return ranked


def run_cold(data, activities, repetitions, stream):
    background = cold_training(data)
    rec = FreeHourRecommender(activities, background)
    methods = {"Popularity": "popular", "Content-based": "content", "Item-based CF": "cf",
               LEGACY: "legacy_hybrid", HYBRID: "hybrid"}
    cold = {"ratings": list(HISTORY_COUNTS), **{name: [] for name in methods}}
    cold.update({"cohort_users": len(data["cohort"]), "evaluated_users": sum(bool(data["relevant"][u]) for u in data["cohort"]),
                 "background_users": len({u for u, _, _ in background}), "background_ratings": len(background),
                 "confidence_intervals": {name: [] for name in methods}, "confidence_minus_global": []})
    for n in HISTORY_COUNTS:
        per_method = {}
        for name, mode in methods.items():
            lists = {u: cold_rank(rec, data, u, n, mode) for u in data["cohort"]}
            aggregate, raw = summarise_lists(lists, data["relevant"], rec, repetitions, data["seed"] + 40000)
            cold[name].append(aggregate["precision@10"])
            cold["confidence_intervals"][name].append(aggregate["confidence_intervals"]["precision@10"])
            save_records(stream, raw, phase="cold_start", seed=data["seed"], method=name, visible_ratings=n)
            per_method[name] = raw
        if n == 0 and any(per_method[HYBRID][u]["recommended"] != per_method[LEGACY][u]["recommended"]
                          for u in data["cohort"]):
            raise ValueError("Hybrids differ without rating evidence")
        cold["confidence_minus_global"].append({"visible_ratings": n, **paired_comparison(per_method[HYBRID], per_method[LEGACY],
            repetitions, data["seed"] + 50000, confidence=1 - 0.05 / len(HISTORY_COUNTS))})
    return cold


def run_validation(data, activities, repetitions, stream):
    rec = FreeHourRecommender(activities, data["train"])
    candidates = []
    for cap in CAPS:
        rec.cf_max_weight = cap
        lists = {u: rec.rank_all(UserProfile(tag_weights=data["quiz"][u], ratings=data["support"][u]),
                                exclude=data["support"][u], k=K) for u in data["query"]}
        scores, raw = summarise_lists(lists, data["relevant"], rec, repetitions, data["seed"] + 40000)
        candidates.append({"cap": cap, **scores})
        save_records(stream, raw, phase="validation", seed=data["seed"], cap=cap, method=HYBRID)
    ordering = sorted(candidates, key=lambda row: (-row["ndcg@10"], row["cap"]))
    return {"data_seed": 99, "selection_metric": "ndcg@10", "tie_break": "lower cap", "deployed_cap": DEPLOYED_CAP,
            "ordered_caps": [row["cap"] for row in ordering], "best_validation_cap": ordering[0]["cap"], "candidates": candidates}


def weight_diagnostics(rec, data):
    """Measure weights over the same unseen candidate items and eligible users as the ranking table."""
    count = positive = 0
    total_weight = legacy_total = 0.0
    for uid, relevant in data["relevant"].items():
        if not relevant:
            continue
        seen = data["support"][uid]
        profile = UserProfile(tag_weights=data["quiz"][uid], ratings=seen)
        _, info = rec.score_all(profile)
        _, legacy = rec.score_all(profile, "legacy_hybrid")
        available = [k for k, aid in enumerate(rec.features.ids) if aid not in seen]
        weights = info["cf_weight"][available]
        count += len(available)
        positive += int(np.count_nonzero(weights))
        total_weight += float(weights.sum())
        # Legacy assigns its global weight only where the CF prediction exists.
        legacy_total += legacy["alpha"] * int(np.isfinite(legacy["cf"][available]).sum())
    return {"user_item_pairs": count, "positive_weight_pairs": positive,
            "positive_weight_fraction": positive / count, "mean_effective_weight": total_weight / count,
            "mean_positive_weight": total_weight / positive if positive else 0.0,
            "legacy_mean_effective_weight": legacy_total / count}


def run_main(data, activities, vocab, repetitions, stream):
    rec = FreeHourRecommender(activities, data["train"])
    mf = MatrixFactorisation(factors=16, epochs=40, seed=42).fit(data["train"], rec.features.ids)
    lists = {name: {} for name in METHODS}
    predictions = {name: [] for name in ("Global mean", "Item mean", "Item-based CF", "Matrix factorisation")}
    item_ratings = {}
    for _, item, rating in data["train"]:
        item_ratings.setdefault(item, []).append(rating)
    global_mean = float(np.mean([r for _, _, r in data["train"]]))
    item_means = {i: float(np.mean(rs)) for i, rs in item_ratings.items()}
    for u, query in data["query"].items():
        seen = data["support"][u]
        profile = UserProfile(tag_weights=data["quiz"][u], ratings=seen)
        available = [i for i in rec.features.ids if i not in seen]
        lists["Random"][u] = random.Random(data["seed"] + 20000 + u).sample(available, K)
        for name, mode in (("Popularity", "popular"), ("Content-based", "content"), ("Item-based CF", "cf"), (LEGACY, "legacy_hybrid"), (HYBRID, "hybrid")):
            lists[name][u] = rec.rank_all(profile, exclude=seen, mode=mode, k=K)
        lists["Hybrid + diversity"][u] = rec.rank_all(profile, exclude=seen, k=K, diversity=0.2)
        mf_pred, cf_pred = mf.predict(seen), rec.cf.predict(seen)
        lists["Matrix factorisation"][u] = sorted(available, key=lambda i: -mf_pred[rec.features.index[i]])[:K]
        user_predictions = {name: [] for name in predictions}
        for i, rating in query:
            k = rec.features.index[i]
            values = {"Global mean": global_mean, "Item mean": item_means.get(i, global_mean),
                      "Item-based CF": cf_pred[k] if not np.isnan(cf_pred[k]) else item_means.get(i, global_mean),
                      "Matrix factorisation": mf_pred[k]}
            for name, value in values.items():
                predictions[name].append((float(value), rating))
                user_predictions[name].append({"item": i, "actual": rating, "prediction": float(value)})
        stream.write(json.dumps({"phase": "rating_prediction", "seed": data["seed"], "user_id": u,
                                 "predictions": user_predictions}, allow_nan=False) + "\n")
    algorithms, per_method = [], {}
    for name in METHODS:
        scores, raw = summarise_lists(lists[name], data["relevant"], rec, repetitions, data["seed"] + 40000)
        algorithms.append({"name": name, **scores})
        save_records(stream, raw, phase="main", seed=data["seed"], method=name)
        per_method[name] = raw
    tradeoff = []
    for weight in (0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6):
        ranked = {u: rec.rank_all(UserProfile(tag_weights=data["quiz"][u], ratings=data["support"][u]),
                                  exclude=data["support"][u], k=K, diversity=weight) for u in data["query"]}
        scores, raw = summarise_lists(ranked, data["relevant"], rec, repetitions, data["seed"] + 40000)
        tradeoff.append({"diversity_weight": weight, **scores})
        save_records(stream, raw, phase="diversity", seed=data["seed"], diversity_weight=weight)
    pair_seed = data["seed"] + 40000
    comparison = paired_comparison(per_method[HYBRID], per_method[LEGACY], repetitions, pair_seed,
                                   measures=("precision@10", "ndcg@10", "diversity"))
    comparison["coverage"] = paired_coverage(per_method[HYBRID], per_method[LEGACY],
                                             rec.features.ids, repetitions, pair_seed)
    test_count = sum(len(rows) for rows in data["query"].values())
    stats = summary(activities, vocab)
    return {"seed": data["seed"], "data": {"activities": stats["activities"], "users": len(data["users"]),
            "ratings": len(data["ratings"]), "train_ratings": len(data["train"]), "test_ratings": test_count,
            "test_users": len(data["query"]), "evaluated_users": algorithms[0]["evaluated_users"],
            "excluded_users": algorithms[0]["excluded_users"], "actual_holdout_fraction": test_count / len(data["ratings"]),
            "density": len(data["ratings"]) / (len(data["users"]) * len(activities)),
            "mean_rating": float(np.mean([r for _, _, r in data["ratings"]]))},
            "algorithms": algorithms, "rmse": {name: round(m.rmse(pairs), 8) for name, pairs in predictions.items()},
            "weight_diagnostics": weight_diagnostics(rec, data),
            "uncertainty": {"confidence_minus_global": comparison, "hybrid_minus_content": paired_comparison(per_method[HYBRID], per_method["Content-based"], repetitions, data["seed"] + 40000)},
            "cold_start": run_cold(data, activities, repetitions, stream), "diversity_tradeoff": tradeoff}


def chart_unavailable_reason():
    if sys.version_info < (3, 11):
        return "Rendering the evaluation charts requires Python 3.11 or newer."
    if importlib.util.find_spec("matplotlib") is None:
        return "Install the project requirements on Python 3.11+ to render charts with Matplotlib."
    return None


def chart_outputs(result, chart_data, output):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.spines.top": False, "axes.spines.right": False})
    names = [a["name"] for a in result["algorithms"]]
    fig, axes = plt.subplots(2, 2, figsize=(11, 8), sharey=True)
    for ax, (key, title) in zip(axes.flat, (("precision@10", "Precision@10"), ("ndcg@10", "nDCG@10"),
                                         ("coverage", "Catalogue coverage"), ("diversity", "Intra-list diversity"))):
        values = [a[key] for a in result["algorithms"]]
        errors = None
        if key in ("precision@10", "ndcg@10"):
            intervals = [a["confidence_intervals"][key] for a in result["algorithms"]]
            errors = [[max(0, v - ci["low"]) for v, ci in zip(values, intervals)], [max(0, ci["high"] - v) for v, ci in zip(values, intervals)]]
        ax.barh(names, values, color=[PALETTE[n] for n in names], xerr=errors, capsize=2)
        ax.set_title(title)
        upper = max(ci["high"] for ci in intervals) if errors is not None else max(values)
        ax.set_xlim(0, upper * 1.08)
        ax.grid(axis="x", alpha=0.15)
    axes[0, 0].invert_yaxis()
    fig.suptitle(f"Ranking comparison | seed {result['seed']} | {result['data']['evaluated_users']} evaluated users")
    fig.text(0.5, 0.015, "Error bars: 95% user-bootstrap intervals. Coverage and diversity use the same users.", ha="center", fontsize=9)
    fig.tight_layout(rect=(0, 0.04, 1, 0.95))
    fig.savefig(output / "algorithms.png", dpi=300)
    plt.close(fig)
    cold = result["cold_start"]
    fig, ax = plt.subplots(figsize=(9.5, 5.8))
    for name, marker in zip(("Popularity", "Content-based", "Item-based CF", HYBRID, LEGACY), ("s", "^", "v", "o", "x")):
        values, intervals = cold[name], cold["confidence_intervals"][name]
        errors = [[max(0, v - ci["low"]) for v, ci in zip(values, intervals)], [max(0, ci["high"] - v) for v, ci in zip(values, intervals)]]
        ax.errorbar(cold["ratings"], values, yerr=errors, marker=marker, color=PALETTE[name], ls="--" if name == LEGACY else "-",
                    label=name, capsize=2, alpha=0.85)
    ax.set(xlabel="Visible support ratings (+ five onboarding tags)", ylabel="Precision@10", ylim=(0, None))
    fig.suptitle(f"Isolated new users | {cold['evaluated_users']} evaluated users | seed {result['seed']}")
    handles, labels = ax.get_legend_handles_labels()
    fig.legend(handles, labels, frameon=False, fontsize=9, ncol=3, loc="upper center", bbox_to_anchor=(0.5, 0.93))
    ax.grid(alpha=0.15)
    fig.text(0.5, 0.015, "Error bars: pointwise 95% user-bootstrap intervals. Both hybrid methods use the same visible support.", ha="center", fontsize=8.5)
    fig.tight_layout(rect=(0, 0.045, 1, 0.83))
    fig.savefig(output / "cold_start.png", dpi=300)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(8, 5.4))
    for p in result["diversity_tradeoff"]:
        ci = p["confidence_intervals"]["precision@10"]
        ax.errorbar(p["diversity"], p["precision@10"], yerr=[[max(0, p["precision@10"] - ci["low"])], [max(0, ci["high"] - p["precision@10"])]],
                    fmt="o", color=PALETTE["Hybrid + diversity"], capsize=2)
        ax.annotate(f"d={p['diversity_weight']:.1f}", (p["diversity"], p["precision@10"]), xytext=(5, 5), textcoords="offset points", fontsize=9)
    ax.plot([p["diversity"] for p in result["diversity_tradeoff"]], [p["precision@10"] for p in result["diversity_tradeoff"]], color=PALETTE["Hybrid + diversity"])
    ax.set(xlabel="Mean intra-list diversity", ylabel="Precision@10", title="MMR diversity weight and ranking precision", ylim=(0, None))
    ax.grid(alpha=0.15)
    fig.text(0.5, 0.015, "Error bars: 95% user-bootstrap intervals; fixed seed 2026.", ha="center", fontsize=9)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(output / "diversity_tradeoff.png", dpi=300)
    plt.close(fig)
    stats, vocab = chart_data["stats"], chart_data["vocab"]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 5), gridspec_kw={"width_ratios": [1.4, 1]})
    cats = sorted(stats["per_category"], key=lambda c: -stats["per_category"][c])
    ax1.barh([vocab["categories"][c]["label"] for c in cats], [stats["per_category"][c] for c in cats], color="#0072b2")
    ax1.invert_yaxis()
    ax1.set(title=f"{stats['activities']} catalogue activities", xlabel="Activities")
    ax2.bar(range(1, 6), chart_data["rating_counts"], color="#009e73")
    ax2.set(xlabel="Simulated rating", ylabel="Ratings", title=f"{result['data']['ratings']} ratings | seed 2026")
    fig.tight_layout()
    fig.savefig(output / "dataset.png", dpi=300)
    plt.close(fig)



def publish_charts(result, chart_data, output):
    # The caller supplies an unpublished directory. A render failure leaves the live run intact.
    chart_outputs(result, chart_data, output)
    result["charts"] = sorted(p.name for p in output.glob("*.png"))
    result["chart_environment"] = {"python": platform.python_version(),
                                   "matplotlib": importlib.metadata.version("matplotlib")}
    for name in result["charts"]:
        result["artifacts"][name] = hashlib.sha256((output / name).read_bytes()).hexdigest()


def read_report(root):
    with (root / "metrics.json").open(encoding="utf-8") as stream:
        report = json.load(stream)
    return report, artifact_directory(root, report)


def verify_results(root):
    """Check the same published snapshot throughout, even if another run completes."""
    report, output = read_report(root)
    return verify_snapshot(report, output)


def verify_snapshot(report, output):
    """Audit saved lists against frozen splits and reproduce the reported main means."""
    protocol = json.loads((output / "protocol.json").read_text(encoding="utf-8"))
    if protocol != report["protocol"] or protocol["source_sha256"] != source_hashes():
        raise ValueError("Evaluation sources or protocol differ from this run")
    for name, digest in report["artifacts"].items():
        if not isinstance(name, str) or name != Path(name).name or name in (".", ".."):
            raise ValueError("Invalid evaluation artifact filename")
        if hashlib.sha256((output / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Artifact hash mismatch: {name}")

    if not report["replicates"] or any(report[key] != value for key, value in report["replicates"][0].items()):
        raise ValueError("Published primary-seed metrics disagree with their replicate")
    for run in report["replicates"]:
        with (output / f"metrics_{run['seed']}.json").open(encoding="utf-8") as stream:
            if json.load(stream) != run:
                raise ValueError(f"Saved replicate disagrees with seed {run['seed']}")
    manifests = {}
    for seed in [protocol["validation_seed"], protocol["primary_seed"], *protocol["replication_seeds"]]:
        manifest = json.loads((output / f"manifest_{seed}.json").read_text(encoding="utf-8"))
        seen = {}
        for uid, aid, _ in manifest["train"]:
            seen.setdefault(str(uid), set()).add(aid)
        manifests[seed] = (manifest, seen)

    main, covered = {}, {}
    measures = {"precision@10": m.precision_at_k, "recall@10": m.recall_at_k,
                "ndcg@10": m.ndcg_at_k, "hit_rate@10": m.hit_rate_at_k}
    ranking_count = 0
    with (output / "per_user.jsonl").open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            row = json.loads(line)
            if row["phase"] == "rating_prediction":
                continue
            manifest, seen = manifests[row["seed"]]
            uid, ranked = str(row["user_id"]), row["recommended"]
            relevant = {aid for aid, rating in manifest["query"][uid] if rating >= 4}
            excluded = seen[uid]
            if row["phase"] == "cold_start":
                support = manifest["cold_support_order"][uid][:row["visible_ratings"]]
                excluded = {aid for aid, _ in support}
            if (len(ranked) != K or len(set(ranked)) != K or excluded.intersection(ranked)
                    or set(row["relevant_items"]) != relevant or row["included"] != bool(relevant)):
                raise ValueError(f"Ranking disagrees with its split at raw line {line_number}")
            for metric, calculate in measures.items():
                if not np.isclose(calculate(ranked, relevant, K), row["metrics"][metric], rtol=0, atol=1e-12):
                    raise ValueError(f"{metric} disagrees with ranked items at raw line {line_number}")
            if row["phase"] == "main" and relevant:
                bucket = main.setdefault((row["seed"], row["method"]), {})
                if uid in bucket:
                    raise ValueError(f"Duplicate main user at raw line {line_number}")
                bucket[uid] = row["metrics"]
                covered.setdefault((row["seed"], row["method"]), set()).update(ranked)
            ranking_count += 1
    mean_count = coverage_count = pair_count = 0
    for run in report["replicates"]:
        for algorithm in run["algorithms"]:
            users = main[run["seed"], algorithm["name"]]
            if len(users) != algorithm["evaluated_users"]:
                raise ValueError("Main comparison population count differs from raw records")
            for metric in MEASURES:
                mean = np.mean([record[metric] for record in users.values()])
                if not np.isclose(mean, algorithm[metric], rtol=0, atol=5.1e-9):
                    raise ValueError(f"Main aggregate mismatch in {algorithm['name']} {metric}")
                mean_count += 1
            coverage = len(covered[run["seed"], algorithm["name"]]) / run["data"]["activities"]
            if not np.isclose(coverage, algorithm["coverage"], rtol=0, atol=5.1e-9):
                raise ValueError(f"Catalogue coverage mismatch in {algorithm['name']}")
            coverage_count += 1
        by_name = {a["name"]: a for a in run["algorithms"]}
        for key in COMPARISON_METRICS:
            difference = by_name[HYBRID][key] - by_name[LEGACY][key]
            if not np.isclose(difference, run["uncertainty"]["confidence_minus_global"][key]["mean"], rtol=0, atol=1.1e-8):
                raise ValueError(f"Paired estimate disagrees with method scores for {key}")
            pair_count += 1
    return {"catalogue_coverage_checks": coverage_count, "paired_estimate_checks": pair_count,
            "ranking_lists_checked": ranking_count, "main_mean_checks": mean_count,
            "source_hashes_match": True, "artifact_hashes_match": True, "passed": True}


def compute_run(output, pilot, chart_issue):
    started = time.perf_counter()
    n_users, cold_limit, repetitions = (60, 12, 200) if pilot else (300, 150, 10000)
    seeds = (2026,) if pilot else SEEDS
    activities, vocab = load_activities(), load_vocabulary()
    issues = validate(activities, vocab)
    if issues:
        raise ValueError("Invalid activity catalogue: " + "; ".join(issues))
    protocol = {"version": 4, "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "mode": "pilot" if pilot else "full",
                "primary_seed": 2026, "primary_status": "previously inspected benchmark", "replication_seeds": list(seeds[1:]),
                "validation_seed": 99, "primary_comparison": "confidence-weighted minus global hybrid before context and MMR",
                "neighbour_similarity_floor": MIN_NEIGHBOUR_SIMILARITY, "validation_caps": list(CAPS), "deployed_cap": DEPLOYED_CAP, "users_per_seed": n_users,
                "cold_user_limit": cold_limit, "k": K, "history_counts": list(HISTORY_COUNTS), "bootstrap_resamples": repetitions,
                "metric_population": "query users with at least one rating >= 4; identical population for coverage",
                "source": "freehour/synthetic.py: nine personas, tag affinity, energy, cost, quality, exposure and noise",
                "shared_features": "ratings and onboarding tags share the generator's tag preferences",
                "details": "evaluation/PROTOCOL.md", "source_sha256": source_hashes(), "environment": environment()}
    write_json(output / "protocol.json", protocol)
    datasets = {seed: prepare_dataset(activities, vocab, seed, n_users, cold_limit) for seed in (99, *seeds)}
    for seed, data in datasets.items():
        write_json(output / f"manifest_{seed}.json", dataset_manifest(data))
    with (output / "per_user.jsonl").open("w", encoding="utf-8") as stream:
        validation = run_validation(datasets[99], activities, repetitions, stream)
        write_json(output / "validation.json", validation)
        print("Validation audit:", [(r["cap"], r["ndcg@10"]) for r in validation["candidates"]], flush=True)
        replications = []
        for seed in seeds:
            run = run_main(datasets[seed], activities, vocab, repetitions, stream)
            write_json(output / f"metrics_{seed}.json", run)
            replications.append(run)
            print(f"Seed {seed}: N={run['data']['evaluated_users']}; P@10=" + str({r["name"]: r["precision@10"] for r in run["algorithms"]}), flush=True)
    result = copy.deepcopy(replications[0])
    result.update({"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "note": f"Persona-generated ratings; seed 2026; K=10; {result['data']['evaluated_users']} evaluated users.",
                   "protocol": protocol, "validation": validation, "replicates": replications, "runtime_seconds": round(time.perf_counter() - started, 2)})
    result["seed_summary"] = [{"name": name, **{key: {"mean": float(np.mean([next(r for r in run["algorithms"] if r["name"] == name)[key] for run in replications])),
        "min": min(next(r for r in run["algorithms"] if r["name"] == name)[key] for run in replications),
        "max": max(next(r for r in run["algorithms"] if r["name"] == name)[key] for run in replications)}
        for key in COMPARISON_METRICS}} for name in METHODS]
    result["confidence_minus_global_mean"] = {
        key: float(np.mean([run["uncertainty"]["confidence_minus_global"][key]["mean"] for run in replications]))
        for key in COMPARISON_METRICS
    }
    chart_data = {"stats": summary(activities, vocab), "vocab": vocab,
                  "rating_counts": np.bincount([r for _, _, r in datasets[2026]["ratings"]], minlength=6)[1:].tolist()}
    write_json(output / "chart_data.json", chart_data)
    result["artifacts"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(output.iterdir())}
    result["charts"] = []
    if chart_issue:
        print(f"Saving numerical results without charts. {chart_issue}", flush=True)
    else:
        publish_charts(result, chart_data, output)
    return result


def promote_run(stage, complete):
    """Allow short-lived Windows file handles to close before publishing."""
    for attempt in range(5):
        try:
            stage.rename(complete)
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == 4:
                raise
            time.sleep(0.1 * 2 ** attempt)


def publish_run(root, pilot=False, charts_only=False):
    chart_issue = chart_unavailable_reason()
    if charts_only and chart_issue:
        raise ValueError(chart_issue)
    with publication_lock(root / ".evaluation.lock"), tempfile.TemporaryDirectory(dir=root) as scratch:
        stage = Path(scratch) / "artifacts"
        stage.mkdir()
        if charts_only:
            result, previous = read_report(root)
            verify_snapshot(result, previous)
            # Preserve recorded numeric evidence. PNGs and audit metadata are rebuilt together.
            for name in list(result["artifacts"]):
                if name in result["charts"]:
                    del result["artifacts"][name]
                else:
                    shutil.copyfile(previous / name, stage / name)
            with (stage / "chart_data.json").open(encoding="utf-8") as stream:
                publish_charts(result, json.load(stream), stage)
        else:
            result = compute_run(stage, pilot, chart_issue)
        checks = verify_snapshot(result, stage)
        write_json(stage / "checks.json", checks)
        run_name = "run-" + uuid4().hex
        result["artifact_directory"] = run_name
        write_json(stage / "metrics.json", result)
        complete = root / run_name
        promote_run(stage, complete)
        try:
            # This is the commit point. Readers that opened the previous manifest keep its directory.
            atomic_json(root / "metrics.json", result)
        except OSError:
            shutil.rmtree(complete)
            raise
    print(f"Published {len(result['replicates'])} seed(s); checked {checks['ranking_lists_checked']} lists.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", action="store_true")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--charts-only", action="store_true")
    actions.add_argument("--verify", action="store_true", help="audit saved item lists, results and hashes")
    args = parser.parse_args()
    root = RESULTS / "pilot" if args.pilot else RESULTS
    try:
        if args.verify:
            print(json.dumps(verify_results(root), indent=2))
        else:
            publish_run(root, args.pilot, args.charts_only)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"Evaluation failed: {exc}\n")


if __name__ == "__main__":
    main()
