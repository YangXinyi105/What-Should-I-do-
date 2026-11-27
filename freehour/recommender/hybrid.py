"""Confidence-weighted hybrid recommendation pipeline, MMR diversification, and explanations.

End-to-end online pipeline for one recommendation request (see `docs/ALGORITHM.md`):
  1. Contextual pre-filter : retain available activities fitting budget, weather, time, etc.,
                             progressively relaxing only soft rules if fewer than `n` match.
  2. Candidate relevance   : blend content-based (`CB`), item-based collaborative (`CF`),
                             and interest-aware popularity (`POP`) with a per-candidate weight:
                               rel_i = 0.9 * [w_i * CF_i + (1 - w_i) * CB_i] + 0.1 * POP_i
                               w_i   = 0.3 * (n / (n + 8)) * strength_i * coverage_i
  3. Contextual re-weight  : `final_i = rel_i * (0.75 + 0.25 * soft_context_score_i)`
  4. List diversification  : greedy Maximal Marginal Relevance (Carbonell and Goldstein, 1998)
                             controlled by `ctx.adventurous`, plus an optional category-exploration
                             slot when `adventurous >= 0.5`.
  5. Transparent reasons   : attach plain-language explanations and component score breakdowns
                             to every recommended card (Tintarev and Masthoff, 2007).
"""
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np

from . import content
from . import context as ctx_rules
from .collaborative import ItemCF
from .features import ItemFeatures

# Hyperparameters frozen for live deployment; validation sweeps override `cf_max_weight` per instance.
CF_MAX_WEIGHT = 0.3       # Upper bound on collaborative share inside the 90% personalised blend
CF_HALF_POINT = 8         # Interaction count `n` at which history confidence `n / (n + 8)` reaches 0.5
POP_WEIGHT = 0.1          # Share of overall relevance reserved for the popularity prior
POP_PRIOR = 10            # Pseudo-count strength toward the global mean in Bayesian popularity
MIN_RATINGS_TO_QUOTE = 5  # Minimum rating count required before quoting an activity's average stars
GOOD_AVERAGE = 3.5        # Minimum star average worth surfacing as a positive recommendation reason


def _minmax(values):
    """Rescale finite entries of `values` linearly to `[0, 1]`, preserving `NaN`s (flat -> `0.5`)."""
    out = np.full(values.shape, np.nan)
    ok = ~np.isnan(values)
    if not ok.any():
        return out
    lo, hi = values[ok].min(), values[ok].max()
    out[ok] = 0.5 if hi - lo < 1e-12 else (values[ok] - lo) / (hi - lo)
    return out


@dataclass
class UserProfile:
    """In-memory snapshot of a user's preference signals passed to `FreeHourRecommender`."""

    tag_weights: dict = field(default_factory=dict)   # tag_id -> effective weight in [0, 1]
    ratings: dict = field(default_factory=dict)       # activity_id -> explicit integer 1..5
    feedback: dict = field(default_factory=dict)      # activity_id -> 'like' | 'dislike' | 'save'
    prefs: dict = field(default_factory=dict)         # onboarding preferences: energy, setting, budget
    personalised: bool = True

    def combined_ratings(self):
        """Merge implicit feedback pseudo-ratings with explicit 1..5 ratings (explicit wins on overlap)."""
        merged = {aid: content.IMPLICIT_RATING[action]
                  for aid, action in self.feedback.items() if action in content.IMPLICIT_RATING}
        merged.update(self.ratings)
        return merged


class FreeHourRecommender:
    """Adaptive hybrid recommender combining TF-IDF content, item-based CF, popularity, and context."""

    # Instance-overridable CF cap used during offline validation audits (`evaluation/evaluate.py`).
    cf_max_weight = CF_MAX_WEIGHT

    def __init__(self, activities, ratings, category_labels=None, neighbours=30):
        self.activities = list(activities)
        self.by_id = {a["id"]: a for a in self.activities}
        self.category_labels = category_labels or {}
        self.features = ItemFeatures(self.activities)
        self.neighbours = neighbours
        self.update_ratings(ratings)

    # ------------------------------------------------------------------ model fitting & popularity priors
    def update_ratings(self, ratings):
        """Fit `ItemCF` similarities, Bayesian popularity scores, and novelty interaction shares."""
        ratings = list(ratings)
        ids = self.features.ids
        self.cf = ItemCF(neighbours=self.neighbours).fit(ratings, ids)
        sums, counts = defaultdict(float), defaultdict(int)
        for _, item, r in ratings:
            sums[item] += r
            counts[item] += 1
        mean = self.cf.global_mean
        self.rating_count = np.array([counts[i] for i in ids])
        self.average_rating = np.array([sums[i] / counts[i] if counts[i] else np.nan for i in ids])
        # Bayesian average pulls scarcely rated activities toward `global_mean` before min-max scaling.
        bayes = np.array([(POP_PRIOR * mean + sums[i]) / (POP_PRIOR + counts[i]) for i in ids])
        self.popularity_rating = bayes
        self.popularity = _minmax(bayes)
        total = self.rating_count.sum()
        # Add-one Laplace smoothing guarantees positive probabilities for `-log2(p)` novelty.
        self.interaction_share = (self.rating_count + 1) / (total + len(ids))

    # --------------------------------------------------------------- candidate relevance scoring
    def _interest_popularity(self, tag_weights, combined, confidence):
        """Blend global popularity toward items frequently co-liked alongside the user's interests."""
        if not combined:
            return self.popularity
        interest = np.array([
            sum(tag_weights.get(tag, 0.0) for tag in sorted(tags)) / max(1, len(tags))
            for tags in self.features.tags
        ])
        for aid, rating in combined.items():
            interest[self.cf.index[aid]] += rating - 3.0
        similarity = self.cf.co_likes
        supported = similarity @ (interest != 0) > 0
        if not supported.any():
            return self.popularity
        scores = similarity @ interest
        if np.ptp(scores[supported]) < 1e-12:
            return self.popularity
        local = _minmax(np.where(supported, scores, np.nan))
        return np.where(supported, self.popularity + confidence * (local - self.popularity), self.popularity)

    def score_all(self, user, mode="hybrid"):
        """Compute `[0, 1]` relevance scores for every item (aligned with `self.features.ids`) and diagnostics.

        Supported `mode` values:
        - `'hybrid'`        : deployed candidate-confidence-weighted hybrid + interest-aware popularity.
        - `'legacy_hybrid'` : historical global-alpha hybrid + aggregate popularity (offline ablation baseline).
        - `'content'`       : pure content-based cosine similarity.
        - `'cf'`            : standalone item-based CF with Bayesian popularity fallback for unpredicted items.
        - `'popular'`       : non-personalised Bayesian popularity (also used whenever `not user.personalised`).
        """
        if mode == "popular" or not user.personalised:
            return self.popularity.copy(), {
                "mode": "popular", "alpha": 0.0, "signals": 0, "cb": None, "cf": None}

        combined = {aid: value for aid, value in user.combined_ratings().items() if aid in self.cf.index}
        n_signals = len(combined)
        info = {"mode": "personalised", "alpha": 0.0, "signals": n_signals}

        profile = content.user_vector(self.features, user.tag_weights, combined, user.prefs)
        cb = _minmax(content.content_scores(self.features, profile))
        if profile is None:
            cb = np.zeros(len(self.features.ids))
        predicted = self.cf.predict(combined)
        cf = _minmax(predicted)

        if mode == "content":
            rel = cb
        elif mode == "cf":
            # Substitute Bayesian 1..5 popularity *before* min-max scaling so cold profiles
            # degrade smoothly to popularity order without distorting relative rating gaps.
            rel = _minmax(np.where(np.isnan(predicted), self.popularity_rating, predicted))
        elif mode in ("hybrid", "legacy_hybrid"):
            data_confidence = n_signals / (n_signals + CF_HALF_POINT)
            popularity = self.popularity
            if mode == "legacy_hybrid":
                # Baseline comparison: apply one uniform weight wherever a finite CF prediction exists.
                alpha = min(CF_MAX_WEIGHT, data_confidence)
                weights = np.where(np.isnan(cf), 0.0, alpha)
            else:
                popularity = self._interest_popularity(user.tag_weights, combined, data_confidence)
                evidence = self.cf.confidence(combined, return_details=True)
                alpha = self.cf_max_weight * data_confidence
                weights = np.where(np.isnan(cf), 0.0, alpha * evidence["neighbour_confidence"])
                info.update(evidence)
            info.update(alpha=alpha, data_confidence=data_confidence, cf_weight=weights)
            # Substitute `cb` for `NaN` *before* multiplying (`0.0 * NaN` evaluates to `NaN` in IEEE-754).
            blended = weights * np.where(np.isnan(cf), cb, cf) + (1 - weights) * cb
            info["popularity"] = popularity
            rel = (1 - POP_WEIGHT) * blended + POP_WEIGHT * popularity
        else:
            raise ValueError(f"Unknown scoring mode {mode!r}")
        return rel, {**info, "cb": cb, "cf": cf}

    def rank_all(self, user, exclude=(), mode="hybrid", k=None, diversity=0.0):
        """Return up to `k` non-excluded activity IDs ranked without situational filters (offline evaluation)."""
        rel, _ = self.score_all(user, mode)
        excluded = set(exclude)
        pos = [k_ for k_, aid in enumerate(self.features.ids) if aid not in excluded]
        if k is None:
            k = len(pos)
        elif k <= 0:
            return []
        if diversity > 0:
            chosen = self._mmr(pos, rel[pos], 1.0 - diversity, k)
            return [self.features.ids[pos[c]] for c in chosen]
        # Round to 12 decimals and break ties by ascending `id` for cross-platform determinism.
        order = sorted(pos, key=lambda p: (-round(float(rel[p]), 12), self.features.ids[p]))[:k]
        return [self.features.ids[p] for p in order]

    # -------------------------------------------------------- online contextual recommendation
    def recommend(self, user, ctx, n=6, exclude=()):
        """Run the full contextual filtering, hybrid scoring, MMR diversification, and explanation pipeline."""
        if not user.personalised:
            user = UserProfile(personalised=False)
        disliked = {aid for aid, action in user.feedback.items() if action == "dislike"}
        blocked = set(exclude) | disliked
        if not ctx.include_done:
            blocked |= set(user.ratings)          # Hide already-rated activities unless the user opts in
        # Filter blocked IDs *before* `ctx_rules.candidates` so progressive relaxation triggers
        # whenever the user has fewer than `n` unseen, non-disliked matches left.
        available = [a for a in self.activities if a["id"] not in blocked]
        pool, relaxed = ctx_rules.candidates(available, ctx, min_results=n)
        rel, info = self.score_all(user)
        result = {
            "mode": info["mode"],
            "alpha": info["alpha"],  # User-level CF ceiling `cf_max_weight * n / (n + 8)` prior to neighbour support
            "relaxed": [ctx_rules.RELAX_LABELS[r] for r in relaxed],
            "candidates": len(pool),
            "items": [],
        }
        if not pool:
            return result

        pos = [self.features.index[a["id"]] for a in pool]
        soft = np.array([ctx_rules.soft_score(a, ctx) for a in pool])
        final = rel[pos] * (0.75 + 0.25 * soft)
        diversity_lambda = 1.0 - 0.6 * ctx.adventurous
        chosen = self._mmr(pos, final, diversity_lambda, n)

        # When the "Surprise me" slider is at least halfway (`>= 0.5`), reserve the final card
        # for a high-fit activity from the category the user has interacted with least.
        exploration_pick = None
        if chosen and info["mode"] == "personalised" and ctx.adventurous >= 0.5 and len(pool) > n:
            exploration_pick = self._exploration_pick(pool, soft, chosen, user)
            if exploration_pick is not None:
                chosen = chosen[:-1] + [exploration_pick]

        combined = user.combined_ratings()
        for c in chosen:
            a, k = pool[c], pos[c]
            cf_value = info["cf"][k] if info["cf"] is not None else np.nan
            evidence = {
                field: info[field][k].item() if user.personalised else None
                for field in ("cf_weight", "neighbour_strength", "neighbour_coverage", "neighbour_confidence", "valid_neighbours")
            }
            result["items"].append({
                "activity": a,
                "match": int(round(100 * final[c])),
                "exploration": c == exploration_pick,
                "reasons": self._reasons(a, user, ctx, combined, info, c == exploration_pick),
                "components": {
                    "content": None if info["cb"] is None else round(float(info["cb"][k]), 3),
                    "collaborative": None if np.isnan(cf_value) else round(float(cf_value), 3),
                    "popularity": round(float(info.get("popularity", self.popularity)[k]), 3),
                    "context": round(float(soft[c]), 3),
                    **evidence,
                    "data_confidence": info.get("data_confidence"),
                    "rated_items": info.get("rated_items"),
                },
            })
        return result

    def _mmr(self, pos, scores, lam, n):
        """Select up to `n` pool indices greedily maximising `lam * relevance - (1 - lam) * max_sim`."""
        if not pos or n <= 0:
            return []
        relevance = scores / max(float(np.max(scores)), 1e-9)
        remaining = np.ones(len(pos), dtype=bool)
        max_similarity = np.zeros(len(pos))
        candidates = np.asarray(pos)
        scores = relevance
        chosen = []
        for _ in range(min(n, len(pos))):
            best = int(np.argmax(np.where(remaining, scores, -np.inf)))
            chosen.append(best)
            remaining[best] = False
            # Update running element-wise maximum similarity to the selected set in O(|pos|) per round.
            np.maximum(max_similarity, self.features.similarity[candidates, pos[best]], out=max_similarity)
            scores = lam * relevance - (1 - lam) * max_similarity
        return chosen

    def _exploration_pick(self, pool, soft, chosen, user):
        """Pick an unchosen pool index from the user's least-explored category (anti-filter-bubble slot)."""
        known = defaultdict(int)
        for aid in set(user.ratings) | set(user.feedback):
            if aid in self.by_id:
                known[self.by_id[aid]["category"]] += 1
        chosen_categories = {pool[c]["category"] for c in chosen}
        options = [c for c in range(len(pool))
                   if c not in chosen and pool[c]["category"] not in chosen_categories]
        if not options:
            return None
        least = min(known.get(pool[c]["category"], 0) for c in options)
        options = [c for c in options if known.get(pool[c]["category"], 0) == least]
        return max(options, key=lambda c: self.popularity[self.features.index[pool[c]["id"]]] * soft[c])

    def _reasons(self, a, user, ctx, combined, info, exploration):
        """Assemble ordered explanation bullets combining taste, CF provenance, ratings, and context."""
        out = []
        k = self.features.index[a["id"]]
        if info["mode"] == "popular":
            out.append("Aggregate popularity (personalisation is off)")
        else:
            if exploration:
                label = self.category_labels.get(a["category"], a["category"])
                out.append(f"Something different: you have not explored {label} much yet")
            tags = content.matching_tags(self.features, a["id"], user.tag_weights)
            if tags:
                out.append("Matches your interests: " + ", ".join(f"#{t}" for t in tags))
            if info["cf_weight"][k] > 0:
                because = self.cf.best_reason(a["id"], combined)
                if because is not None and because != a["id"]:
                    out.append(f"Because you enjoyed “{self.by_id[because]['title']}”")
        if self.rating_count[k] >= MIN_RATINGS_TO_QUOTE and self.average_rating[k] >= GOOD_AVERAGE:
            out.append(f"Dataset average {self.average_rating[k]:.1f}★ from {int(self.rating_count[k])} ratings (includes any simulated or demo ratings for this activity)")
        out.extend(ctx_rules.reasons(a, ctx)[:3])
        return out
