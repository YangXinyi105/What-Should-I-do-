"""Collaborative filtering: "people who enjoyed X also enjoyed Y".

ItemCF follows the item-based approach of Sarwar et al. (2001) and Linden,
Smith and York (2003): similarities between activities are learnt from the
rating matrix, so a new user only needs a few ratings of their own (no
retraining). MatrixFactorisation is a biased Funk-SVD (Koren, Bell and
Volinsky, 2009) kept as a comparison model for the offline evaluation.
"""
import numpy as np

MIN_NEIGHBOUR_SIMILARITY = 0.15


def _rating_matrix(ratings, item_ids):
    """ratings: iterable of (user, item, rating) -> dense matrix with NaN gaps."""
    users = sorted({u for u, _, _ in ratings})
    u_index = {u: k for k, u in enumerate(users)}
    i_index = {i: k for k, i in enumerate(item_ids)}
    m = np.full((len(users), len(item_ids)), np.nan)
    for u, i, r in ratings:
        if i in i_index:
            m[u_index[u], i_index[i]] = r
    return m


def damped_mean(values, global_mean, damping=3.0):
    """User mean pulled towards the global mean when the user has few ratings."""
    values = list(values)
    return (sum(values) + damping * global_mean) / (len(values) + damping)


class ItemCF:
    def __init__(self, neighbours=30, shrinkage=10.0):
        self.neighbours = neighbours
        self.shrinkage = shrinkage

    def fit(self, ratings, item_ids):
        ratings = list(ratings)
        self.item_ids = list(item_ids)
        self.index = {i: k for k, i in enumerate(self.item_ids)}
        m = _rating_matrix(ratings, self.item_ids)
        # Cosine co-occurrence among activities rated at least four by the same user.
        liked = (m >= 4).astype(float)
        scale = np.sqrt(liked.sum(axis=0) + 5)
        self.co_likes = (liked.T @ liked) / np.outer(scale, scale)
        np.fill_diagonal(self.co_likes, 0.0)
        self.global_mean = float(np.nanmean(m)) if ratings else 3.0

        mask = ~np.isnan(m)
        user_means = np.nanmean(np.where(mask, m, np.nan), axis=1, keepdims=True)
        centred = np.where(mask, m - user_means, 0.0)       # adjusted cosine
        sq = centred ** 2
        maskf = mask.astype(float)

        numerator = centred.T @ centred
        # Norms computed only over users who rated both items (co-rated set).
        denominator = np.sqrt(sq.T @ maskf) * np.sqrt(maskf.T @ sq)
        with np.errstate(invalid="ignore", divide="ignore"):
            sim = np.where(denominator > 0, numerator / denominator, 0.0)
        co_counts = maskf.T @ maskf
        sim *= co_counts / (co_counts + self.shrinkage)      # distrust tiny overlaps
        np.fill_diagonal(sim, 0.0)
        sim = np.clip(sim, 0.0, None)                        # positive neighbours only

        # Use activity ID to resolve tied similarities. Tiny BLAS rounding
        # differences should not select a different neighbour at the cutoff.
        if self.neighbours < sim.shape[1]:
            tie_break = np.broadcast_to(self.item_ids, sim.shape)
            top = np.lexsort((tie_break, -np.round(sim, 12)), axis=1)[:, :self.neighbours]
            keep = np.zeros(sim.shape, dtype=bool)
            np.put_along_axis(keep, top, True, axis=1)
            sim = np.where(keep, sim, 0.0)
        self.similarity = sim
        self.counts = maskf.sum(axis=0)
        return self

    def predict(self, user_ratings):
        """Predicted 1-5 rating for every item (NaN where no neighbour was rated)."""
        n = len(self.item_ids)
        r = np.zeros(n)
        rated = np.zeros(n)
        for aid, value in user_ratings.items():
            k = self.index.get(aid)
            if k is not None:
                r[k], rated[k] = value, 1.0
        if not rated.any():
            return np.full(n, np.nan)
        mu = damped_mean(user_ratings.values(), self.global_mean)
        centred = (r - mu) * rated
        numerator = self.similarity @ centred
        denominator = self.similarity @ rated
        with np.errstate(invalid="ignore", divide="ignore"):
            pred = np.where(denominator > 1e-9, mu + numerator / denominator, np.nan)
        return np.clip(pred, 1.0, 5.0)

    def confidence(self, user_ratings, min_sim=MIN_NEIGHBOUR_SIMILARITY, *, return_details=False):
        """Measure candidate-specific support after similarity shrinkage and top-k selection.

        The denominator counts distinct catalogue items with an explicit or implicit
        rating. Only retained neighbours meeting the inclusive threshold contribute.
        Request details to expose the factors used for each candidate's weight.
        """
        rated = [self.index[aid] for aid in user_ratings if aid in self.index]
        links = self.similarity[:, rated]
        valid = (links > 0) & (links >= min_sim)
        count = valid.sum(axis=1)
        strength = np.divide(links.sum(axis=1, where=valid), count,
                             out=np.zeros(len(self.item_ids)), where=count > 0)
        coverage = count / max(1, len(rated))
        confidence = np.clip(strength * coverage, 0.0, 1.0)
        if return_details:
            return {"rated_items": len(rated), "valid_neighbours": count,
                    "neighbour_coverage": coverage, "neighbour_strength": strength,
                    "neighbour_confidence": confidence}
        return confidence

    def best_reason(self, activity_id, user_ratings, min_similarity=0.25):
        """The liked activity that contributed most to this prediction, if it is a strong link."""
        k = self.index.get(activity_id)
        if k is None:
            return None
        mu = damped_mean(user_ratings.values(), self.global_mean)
        best, best_weight = None, 0.0
        for aid, value in user_ratings.items():
            j = self.index.get(aid)
            if j is None or value < 4 or self.similarity[k, j] < min_similarity:
                continue
            weight = self.similarity[k, j] * (value - mu)
            if weight > best_weight:
                best, best_weight = aid, weight
        return best


class MatrixFactorisation:
    """Biased matrix factorisation trained with stochastic gradient descent."""

    def __init__(self, factors=16, epochs=40, lr=0.01, reg=0.05, seed=42):
        self.factors, self.epochs, self.lr, self.reg = factors, epochs, lr, reg
        self.rng = np.random.default_rng(seed)

    def fit(self, ratings, item_ids):
        ratings = list(ratings)
        self.item_ids = list(item_ids)
        self.index = {i: k for k, i in enumerate(self.item_ids)}
        users = sorted({u for u, _, _ in ratings})
        u_index = {u: k for k, u in enumerate(users)}
        data = np.array([(u_index[u], self.index[i], r) for u, i, r in ratings if i in self.index])
        self.mu = float(data[:, 2].mean())
        n_users, n_items = len(users), len(self.item_ids)
        self.bu = np.zeros(n_users)
        self.bi = np.zeros(n_items)
        self.P = self.rng.normal(0, 0.1, (n_users, self.factors))
        self.Q = self.rng.normal(0, 0.1, (n_items, self.factors))
        for _ in range(self.epochs):
            for idx in self.rng.permutation(len(data)):
                u, i, r = int(data[idx, 0]), int(data[idx, 1]), data[idx, 2]
                err = r - (self.mu + self.bu[u] + self.bi[i] + self.P[u] @ self.Q[i])
                self.bu[u] += self.lr * (err - self.reg * self.bu[u])
                self.bi[i] += self.lr * (err - self.reg * self.bi[i])
                pu = self.P[u].copy()
                self.P[u] += self.lr * (err * self.Q[i] - self.reg * pu)
                self.Q[i] += self.lr * (err * pu - self.reg * self.Q[i])
        return self

    def predict(self, user_ratings, reg=1.0):
        """Fold a (possibly new) user in by ridge regression, then score all items."""
        n = len(self.item_ids)
        rows = [(self.index[a], r) for a, r in user_ratings.items() if a in self.index]
        if not rows:
            return np.full(n, np.nan)
        idx = np.array([k for k, _ in rows])
        y = np.array([r for _, r in rows]) - self.mu - self.bi[idx]
        A = np.hstack([np.ones((len(idx), 1)), self.Q[idx]])     # [bias | factors]
        penalty = reg * np.eye(A.shape[1])
        penalty[0, 0] = reg * 0.1
        w = np.linalg.solve(A.T @ A + penalty, A.T @ y)
        pred = self.mu + self.bi + w[0] + self.Q @ w[1:]
        return np.clip(pred, 1.0, 5.0)
