"""Offline evaluation metrics (Herlocker et al., 2004; Kaminskas and Bridge, 2016).

All ranking metrics take `recommended` (ordered list of ids) and `relevant`
(set of ids the user is known to like in the held-out data).
"""
import math

import numpy as np


def precision_at_k(recommended, relevant, k):
    return sum(1 for i in recommended[:k] if i in relevant) / k


def recall_at_k(recommended, relevant, k):
    if not relevant:
        return 0.0
    return sum(1 for i in recommended[:k] if i in relevant) / len(relevant)


def ndcg_at_k(recommended, relevant, k):
    """Binary-relevance nDCG (Jarvelin and Kekalainen, 2002)."""
    dcg = sum(1 / math.log2(rank + 2) for rank, i in enumerate(recommended[:k]) if i in relevant)
    ideal = sum(1 / math.log2(rank + 2) for rank in range(min(len(relevant), k)))
    return dcg / ideal if ideal else 0.0


def hit_rate_at_k(recommended, relevant, k):
    return 1.0 if any(i in relevant for i in recommended[:k]) else 0.0


def intra_list_diversity(recommended, similarity, index):
    """Average pairwise dissimilarity (1 - cosine) inside one list."""
    items = [index[i] for i in recommended]
    if len(items) < 2:
        return 0.0
    pairs = [(a, b) for n, a in enumerate(items) for b in items[n + 1:]]
    return float(np.mean([1 - similarity[a, b] for a, b in pairs]))


def novelty(recommended, interaction_share, index):
    """Mean self-information -log2(p) of recommended items; higher = less mainstream."""
    return float(np.mean([-math.log2(interaction_share[index[i]]) for i in recommended]))


def catalogue_coverage(all_lists, n_items):
    """Share of the catalogue that appears in at least one recommendation list."""
    seen = {i for lst in all_lists for i in lst}
    return len(seen) / n_items


def rmse(pairs):
    """pairs: iterable of (predicted, actual)."""
    pairs = [(p, a) for p, a in pairs if not math.isnan(p)]
    if not pairs:
        return float("nan")
    return math.sqrt(sum((p - a) ** 2 for p, a in pairs) / len(pairs))
