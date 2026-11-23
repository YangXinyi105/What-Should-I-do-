"""The FreeHour hybrid recommender.

Pipeline for one request (see docs/ALGORITHM.md for the maths):
  1. context pre-filter  - keep activities that fit time, budget, weather ...
  2. relevance           - confidence-weighted hybrid with one weight per candidate:
                           rel = 0.9 * [a_i*CF + (1-a_i)*CB] + 0.1 * POP
                           a_i = 0.3 * n/(n+8) * strength_i * coverage_i
  3. context re-weight   - final = rel * (0.75 + 0.25 * soft_context_score)
  4. diversity           - Maximal Marginal Relevance (Carbonell and Goldstein, 1998);
                           the "surprise me" slider controls the trade-off.
  5. explanations        - every card says *why* it was chosen (Tintarev and Masthoff, 2007).
"""
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np

from . import content
from . import context as ctx_rules
from .collaborative import ItemCF
from .features import ItemFeatures

# The deployed cap stays fixed while evaluation audits alternatives on held-out users.
CF_MAX_WEIGHT = 0.3
CF_HALF_POINT = 8
POP_WEIGHT = 0.1
POP_PRIOR = 10            # strength of the Bayesian average used for popularity
MIN_RATINGS_TO_QUOTE = 5  # only quote an average rating once it means something
GOOD_AVERAGE = 3.5        # ...and only when it is actually a reason to go


def _minmax(values):
    """Scale to 0..1, ignoring NaN; a flat vector becomes all 0.5."""
    out = np.full(values.shape, np.nan)
    ok = ~np.isnan(values)
    if not ok.any():
        return out
    lo, hi = values[ok].min(), values[ok].max()
    out[ok] = 0.5 if hi - lo < 1e-12 else (values[ok] - lo) / (hi - lo)
    return out


@dataclass
class UserProfile:
    tag_weights: dict = field(default_factory=dict)   # tag -> weight (0..1)
    ratings: dict = field(default_factory=dict)       # activity id -> explicit 1..5
    feedback: dict = field(default_factory=dict)      # activity id -> like/dislike/save
    prefs: dict = field(default_factory=dict)         # energy, setting, budget
    personalised: bool = True

    def combined_ratings(self):
        """Explicit ratings plus implicit feedback mapped onto the rating scale."""
        merged = {aid: content.IMPLICIT_RATING[action]
                  for aid, action in self.feedback.items() if action in content.IMPLICIT_RATING}
        merged.update(self.ratings)
        return merged


class FreeHourRecommender:
    # The validation audit can change this cap on a separate fitted instance.
    cf_max_weight = CF_MAX_WEIGHT

    def __init__(self, activities, ratings, category_labels=None, neighbours=30):
        self.activities = list(activities)
        self.by_id = {a["id"]: a for a in self.activities}
        self.category_labels = category_labels or {}
        self.features = ItemFeatures(self.activities)
        self.neighbours = neighbours
        self.update_ratings(ratings)

    # ------------------------------------------------------------------ data
    def update_ratings(self, ratings):
        """(Re)learn item similarities and popularity from (user, item, rating) rows."""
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
        bayes = np.array([(POP_PRIOR * mean + sums[i]) / (POP_PRIOR + counts[i]) for i in ids])
        self.popularity_rating = bayes
        self.popularity = _minmax(bayes)
        total = self.rating_count.sum()
        self.interaction_share = (self.rating_count + 1) / (total + len(ids))  # for novelty

    # --------------------------------------------------------------- scoring
    def _interest_popularity(self, tag_weights, combined, confidence):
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
        """Relevance of every activity for this user (array aligned with features.ids).

        The default hybrid uses candidate-specific evidence. Legacy hybrid and
        single-component modes serve as comparisons under the same evaluation split.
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
            # Missing neighbours supply no rating evidence. Fill on the original
            # 1–5 scale so a cold profile gets a popularity ranking.
            rel = _minmax(np.where(np.isnan(predicted), self.popularity_rating, predicted))
        elif mode in ("hybrid", "legacy_hybrid"):
            data_confidence = n_signals / (n_signals + CF_HALF_POINT)
            popularity = self.popularity
            if mode == "legacy_hybrid":
                # Reproduce the previous, uniform weight wherever a CF estimate exists.
                alpha = min(CF_MAX_WEIGHT, data_confidence)
                weights = np.where(np.isnan(cf), 0.0, alpha)
            else:
                popularity = self._interest_popularity(user.tag_weights, combined, data_confidence)
                evidence = self.cf.confidence(combined, return_details=True)
                alpha = self.cf_max_weight * data_confidence
                weights = np.where(np.isnan(cf), 0.0, alpha * evidence["neighbour_confidence"])
                info.update(evidence)
            info.update(alpha=alpha, data_confidence=data_confidence, cf_weight=weights)
            # Replace a missing estimate before multiplication: 0 * NaN is still NaN.
            blended = weights * np.where(np.isnan(cf), cb, cf) + (1 - weights) * cb
            info["popularity"] = popularity
            rel = (1 - POP_WEIGHT) * blended + POP_WEIGHT * popularity
        else:
            raise ValueError(f"Unknown scoring mode {mode!r}")
        return rel, {**info, "cb": cb, "cf": cf}

    def rank_all(self, user, exclude=(), mode="hybrid", k=None, diversity=0.0):
        """Activity ids ordered by relevance with no context (used for evaluation)."""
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
        order = sorted(pos, key=lambda p: (-round(float(rel[p]), 12), self.features.ids[p]))[:k]
        return [self.features.ids[p] for p in order]

    # -------------------------------------------------------- recommendation
    def recommend(self, user, ctx, n=6, exclude=()):
        if not user.personalised:
            user = UserProfile(personalised=False)
        disliked = {aid for aid, action in user.feedback.items() if action == "dislike"}
        blocked = set(exclude) | disliked
        if not ctx.include_done:
            blocked |= set(user.ratings)          # suggest something new by default
        # Count only activities the user can still see when relaxing the context.
        available = [a for a in self.activities if a["id"] not in blocked]
        pool, relaxed = ctx_rules.candidates(available, ctx, min_results=n)
        rel, info = self.score_all(user)
        result = {
            "mode": info["mode"],
            "alpha": info["alpha"],  # user-level ceiling before candidate evidence is applied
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
        """Greedy MMR: lam*relevance - (1-lam)*max similarity to what is already chosen."""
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
            # MMR needs only the closest selected neighbour, retained across rounds.
            np.maximum(max_similarity, self.features.similarity[candidates, pos[best]], out=max_similarity)
            scores = lam * relevance - (1 - lam) * max_similarity
        return chosen

    def _exploration_pick(self, pool, soft, chosen, user):
        """One card from the category this user has explored least (anti filter bubble)."""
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
