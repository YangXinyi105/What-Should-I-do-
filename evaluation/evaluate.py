"""Reproduce evaluation/PROTOCOL.md: --pilot, full run, or --charts-only."""
import argparse
import copy
import hashlib
import importlib.metadata
import json
import platform
import random
import time
from datetime import datetime, timezone
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from freehour.catalogue import load_activities, load_vocabulary, summary  # noqa: E402
from freehour.recommender import FreeHourRecommender, UserProfile  # noqa: E402
from freehour.recommender import hybrid, metrics as m  # noqa: E402
from freehour.recommender.collaborative import MatrixFactorisation  # noqa: E402
from freehour.synthetic import generate, quiz_tags  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RESULTS = Path(__file__).parent / "results"
K, TEST_SHARE, DEPLOYED_CAP = 10, 0.25, 0.3
SEEDS = (2026, 2027, 2028)
CAPS = (0.0, 0.1, 0.2, 0.3, 0.5, 0.7)
HISTORY_COUNTS = (0, 1, 3, 5, 10, 20)
HYBRID, FIXED = "Hybrid (FreeHour)", "Hybrid (fixed alpha 0.3)"
PALETTE = {"Random": "#8c8c8c", "Popularity": "#555555", "Content-based": "#0072b2",
           "Item-based CF": "#009e73", "Matrix factorisation": "#e69f00",
           HYBRID: "#cc79a7", "Hybrid + diversity": "#d55e00", FIXED: "#332288"}
METHODS = tuple(n for n in PALETTE if n != FIXED)
MEASURES = ("precision@10", "recall@10", "ndcg@10", "hit_rate@10", "diversity", "novelty")


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def environment():
    return {"python": platform.python_version(), "platform": platform.platform(), "processor": platform.processor(),
            "packages": {p: importlib.metadata.version(p) for p in ("numpy", "scikit-learn", "matplotlib", "flask", "pytest")}}


def source_hashes():
    paths = [ROOT / "freehour/synthetic.py", ROOT / "freehour/catalogue.py", Path(__file__), Path(__file__).with_name("PROTOCOL.md")]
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
    assert {(u, i) for u, i, _ in train}.isdisjoint((u, i) for u, rows in query.items() for i, _ in rows)
    return {"seed": seed, "users": users, "ratings": ratings, "train": train, "query": query,
            "support": support, "quiz": quiz, "relevant": relevant, "cohort": cohort}


def dataset_manifest(data):
    return {"data_seed": data["seed"], "split_seed": data["seed"], "quiz_seed": data["seed"],
            "random_baseline_seed": data["seed"] + 20000, "cold_selection_seed": data["seed"] + 30000,
            "ratings": data["ratings"], "train": data["train"], "query": data["query"], "quiz": data["quiz"],
            "cold_user_ids": data["cohort"],
            "cold_support_order": {u: list(data["support"][u].items()) for u in data["cohort"]}}


class EvaluationRecommender(FreeHourRecommender):
    """Audit weights using the production model's content and CF components."""
    cap = DEPLOYED_CAP
    fixed_alpha = None

    def score_all(self, user, mode="hybrid"):
        scores, info = super().score_all(user, mode)
        if mode != "hybrid" or not user.personalised:
            return scores, info
        n = len(user.combined_ratings())
        alpha = self.fixed_alpha if self.fixed_alpha is not None else min(self.cap, n / (n + hybrid.CF_HALF_POINT))
        cb, cf = info["cb"], info["cf"]
        blended = np.where(np.isnan(cf), cb, alpha * cf + (1 - alpha) * cb)
        return (1 - hybrid.POP_WEIGHT) * blended + hybrid.POP_WEIGHT * self.popularity, {**info, "alpha": alpha}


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


def paired_comparison(left, right, repetitions, seed, confidence=0.95):
    users = [u for u in sorted(left) if left[u]["included"] and right[u]["included"]]
    return {key: bootstrap_interval([left[u]["metrics"][key] - right[u]["metrics"][key] for u in users], repetitions, seed, confidence)
            for key in ("precision@10", "ndcg@10")}


def save_records(stream, records, **context):
    for record in records.values():
        stream.write(json.dumps({**context, **record}, allow_nan=False) + "\n")


def cold_training(data):
    heldout = set(data["cohort"])
    background = [(u, i, r) for u, i, r in data["ratings"] if u not in heldout]
    assert not heldout.intersection(u for u, _, _ in background)
    return background


def cold_rank(rec, data, user, n, mode="hybrid"):
    visible = dict(list(data["support"][user].items())[:n])
    assert len(visible) == n
    assert set(visible).isdisjoint(i for i, _ in data["query"][user])
    ranked = rec.rank_all(UserProfile(tag_weights=data["quiz"][user], ratings=visible), exclude=visible, mode=mode, k=K)
    assert set(ranked).isdisjoint(visible)
    return ranked


def run_cold(data, activities, repetitions, stream):
    background = cold_training(data)
    rec = EvaluationRecommender(activities, background)
    fixed = copy.copy(rec)
    fixed.fixed_alpha = DEPLOYED_CAP
    methods = {"Popularity": (rec, "popular"), "Content-based": (rec, "content"), "Item-based CF": (rec, "cf"),
               HYBRID: (rec, "hybrid"), FIXED: (fixed, "hybrid")}
    cold = {"ratings": list(HISTORY_COUNTS), **{name: [] for name in methods}}
    cold.update({"cohort_users": len(data["cohort"]), "evaluated_users": sum(bool(data["relevant"][u]) for u in data["cohort"]),
                 "background_users": len({u for u, _, _ in background}), "background_ratings": len(background),
                 "alpha": [min(DEPLOYED_CAP, n / (n + hybrid.CF_HALF_POINT)) for n in HISTORY_COUNTS],
                 "confidence_intervals": {name: [] for name in methods}, "adaptive_minus_fixed": []})
    for n in HISTORY_COUNTS:
        per_method = {}
        for name, (model, mode) in methods.items():
            lists = {u: cold_rank(model, data, u, n, mode) for u in data["cohort"]}
            aggregate, raw = summarise_lists(lists, data["relevant"], model, repetitions, data["seed"] + 40000)
            cold[name].append(aggregate["precision@10"])
            cold["confidence_intervals"][name].append(aggregate["confidence_intervals"]["precision@10"])
            save_records(stream, raw, phase="cold_start", seed=data["seed"], method=name, visible_ratings=n)
            per_method[name] = raw
        if n >= 5:
            assert all(per_method[HYBRID][u]["recommended"] == per_method[FIXED][u]["recommended"] for u in data["cohort"])
        cold["adaptive_minus_fixed"].append({"visible_ratings": n, **paired_comparison(per_method[HYBRID], per_method[FIXED],
            repetitions, data["seed"] + 50000, confidence=1 - 0.05 / len(HISTORY_COUNTS))})
    return cold


def run_validation(data, activities, repetitions, stream):
    rec = EvaluationRecommender(activities, data["train"])
    candidates = []
    for cap in CAPS:
        rec.cap = cap
        lists = {u: rec.rank_all(UserProfile(tag_weights=data["quiz"][u], ratings=data["support"][u]),
                                exclude=data["support"][u], k=K) for u in data["query"]}
        scores, raw = summarise_lists(lists, data["relevant"], rec, repetitions, data["seed"] + 40000)
        candidates.append({"cap": cap, **scores})
        save_records(stream, raw, phase="validation", seed=data["seed"], cap=cap, method=HYBRID)
    ordering = sorted(candidates, key=lambda row: (-row["ndcg@10"], row["cap"]))
    return {"data_seed": 99, "selection_metric": "ndcg@10", "tie_break": "lower cap", "deployed_cap": DEPLOYED_CAP,
            "ordered_caps": [row["cap"] for row in ordering], "best_validation_cap": ordering[0]["cap"], "candidates": candidates}


def run_main(data, activities, vocab, repetitions, stream):
    rec = EvaluationRecommender(activities, data["train"])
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
        for name, mode in (("Popularity", "popular"), ("Content-based", "content"), ("Item-based CF", "cf"), (HYBRID, "hybrid")):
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
    test_count = sum(len(rows) for rows in data["query"].values())
    stats = summary(activities, vocab)
    return {"seed": data["seed"], "data": {"activities": stats["activities"], "users": len(data["users"]),
            "ratings": len(data["ratings"]), "train_ratings": len(data["train"]), "test_ratings": test_count,
            "test_users": len(data["query"]), "evaluated_users": algorithms[0]["evaluated_users"],
            "excluded_users": algorithms[0]["excluded_users"], "actual_holdout_fraction": test_count / len(data["ratings"]),
            "density": len(data["ratings"]) / (len(data["users"]) * len(activities)),
            "mean_rating": float(np.mean([r for _, _, r in data["ratings"]]))},
            "algorithms": algorithms, "rmse": {name: round(m.rmse(pairs), 8) for name, pairs in predictions.items()},
            "uncertainty": {"hybrid_minus_content": paired_comparison(per_method[HYBRID], per_method["Content-based"], repetitions, data["seed"] + 40000)},
            "cold_start": run_cold(data, activities, repetitions, stream), "diversity_tradeoff": tradeoff}


def chart_outputs(result, chart_data, output):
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
    for name, marker in zip(("Popularity", "Content-based", "Item-based CF", HYBRID, FIXED), ("s", "^", "v", "o", "x")):
        values, intervals = cold[name], cold["confidence_intervals"][name]
        errors = [[max(0, v - ci["low"]) for v, ci in zip(values, intervals)], [max(0, ci["high"] - v) for v, ci in zip(values, intervals)]]
        ax.errorbar(cold["ratings"], values, yerr=errors, marker=marker, color=PALETTE[name], ls="--" if name == FIXED else "-",
                    label=name, capsize=2, alpha=0.85)
    ax.set(xlabel="Visible support ratings (+ five onboarding tags)", ylabel="Precision@10", ylim=(0, None))
    fig.suptitle(f"Isolated new users | {cold['evaluated_users']} evaluated users | seed {result['seed']}")
    handles, labels = ax.get_legend_handles_labels()
    fig.legend(handles, labels, frameon=False, fontsize=9, ncol=3, loc="upper center", bbox_to_anchor=(0.5, 0.93))
    ax.grid(alpha=0.15)
    fig.text(0.5, 0.015, "Error bars: pointwise 95% user-bootstrap intervals. Adaptive alpha reaches 0.3 at four ratings.", ha="center", fontsize=8.5)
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument("--charts-only", action="store_true")
    args = parser.parse_args()
    output = RESULTS / "pilot" if args.pilot else RESULTS
    output.mkdir(parents=True, exist_ok=True)
    if args.charts_only:
        chart_outputs(json.loads((output / "metrics.json").read_text(encoding="utf-8")), json.loads((output / "chart_data.json").read_text(encoding="utf-8")), output)
        return
    started = time.perf_counter()
    n_users, cold_limit, repetitions = (60, 12, 200) if args.pilot else (300, 150, 10000)
    seeds = (2026,) if args.pilot else SEEDS
    activities, vocab = load_activities(), load_vocabulary()
    protocol = {"version": 2, "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "mode": "pilot" if args.pilot else "full",
                "primary_seed": 2026, "primary_status": "previously inspected benchmark", "replication_seeds": list(seeds[1:]),
                "validation_seed": 99, "validation_caps": list(CAPS), "deployed_cap": DEPLOYED_CAP, "users_per_seed": n_users,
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
        for key in ("precision@10", "ndcg@10")}} for name in METHODS]
    result["artifacts"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in [output / "per_user.jsonl", output / "validation.json",
                            *(output / f"manifest_{seed}.json" for seed in (99, *seeds))]}
    chart_data = {"stats": summary(activities, vocab), "vocab": vocab, "rating_counts": np.bincount([r for _, _, r in datasets[2026]["ratings"]], minlength=6)[1:].tolist()}
    write_json(output / "metrics.json", result)
    write_json(output / "chart_data.json", chart_data)
    chart_outputs(result, chart_data, output)
    print(f"Saved {len(replications)} benchmark seeds in {result['runtime_seconds']} s: {output}", flush=True)


if __name__ == "__main__":
    main()
