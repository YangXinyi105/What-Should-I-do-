"""Offline accuracy and beyond-accuracy evaluation metrics (Herlocker et al., 2004; Kaminskas and Bridge, 2016).

Top-k ranking metrics accept `recommended` (ordered sequence of activity IDs) and
`relevant` (set of held-out activity IDs rated >= 4 by the user).
"""
import math

import numpy as np


def precision_at_k(recommended, relevant, k):
    """Fraction of the top-`k` recommended items that belong to `relevant`."""
    return sum(1 for i in recommended[:k] if i in relevant) / k


def recall_at_k(recommended, relevant, k):
    """Fraction of all `relevant` items recovered within the top-`k` recommendations (`0.0` if none exist)."""
    if not relevant:
        return 0.0
    return sum(1 for i in recommended[:k] if i in relevant) / len(relevant)


def ndcg_at_k(recommended, relevant, k):
    """Binary-relevance Normalised Discounted Cumulative Gain at cutoff `k` (Jarvelin and Kekalainen, 2002)."""
    dcg = sum(1 / math.log2(rank + 2) for rank, i in enumerate(recommended[:k]) if i in relevant)
    ideal = sum(1 / math.log2(rank + 2) for rank in range(min(len(relevant), k)))
    return dcg / ideal if ideal else 0.0


def hit_rate_at_k(recommended, relevant, k):
    """Return `1.0` if at least one relevant item appears in the top-`k` list, else `0.0`."""
    return 1.0 if any(i in relevant for i in recommended[:k]) else 0.0


def intra_list_diversity(recommended, similarity, index):
    """Mean pairwise cosine dissimilarity (`1 - similarity[a, b]`) among items in `recommended`."""
    items = [index[i] for i in recommended]
    if len(items) < 2:
        return 0.0
    pairs = [(a, b) for n, a in enumerate(items) for b in items[n + 1:]]
    return float(np.mean([1 - similarity[a, b] for a, b in pairs]))


def novelty(recommended, interaction_share, index):
    """Mean self-information `-log2(p_i)` of recommended items; higher values indicate less mainstream picks."""
    return float(np.mean([-math.log2(interaction_share[index[i]]) for i in recommended]))


def catalogue_coverage(all_lists, n_items):
    """Fraction of the `n_items` catalogue appearing in at least one evaluated user's recommendation list."""
    seen = {i for lst in all_lists for i in lst}
    return len(seen) / n_items


def rmse(pairs):
    """Root-mean-square error over finite `(predicted, actual)` rating pairs (`nan` if empty)."""
    pairs = [(p, a) for p, a in pairs if not math.isnan(p)]
    if not pairs:
        return float("nan")
    return math.sqrt(sum((p - a) ** 2 for p, a in pairs) / len(pairs))
