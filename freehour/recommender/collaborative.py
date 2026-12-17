"""Collaborative filtering models: "people who enjoyed X also enjoyed Y".

- `ItemCF` (deployed live): item-based k-NN collaborative filtering following
  Sarwar et al. (2001) and Linden, Smith and York (2003), augmented with overlap
  shrinkage (Koren, 2010) and candidate-level support confidence. Because item-item
  similarities depend only on the rating matrix, a new user receives personalised
  CF predictions and item-to-item explanations immediately without retraining.
- `MatrixFactorisation` (offline benchmark): biased Funk-SVD (Koren, Bell and
  Volinsky, 2009) with ridge-regression fold-in for held-out users.
"""
import numpy as np

# Minimum shrunk adjusted-cosine similarity required for a neighbour to count toward CF confidence.
MIN_NEIGHBOUR_SIMILARITY = 0.15


def _rating_matrix(ratings, item_ids):
    """Convert `(user_id, item_id, rating)` rows into a dense `(n_users, n_items)` matrix with `NaN` gaps."""
    users = sorted({u for u, _, _ in ratings})
    u_index = {u: k for k, u in enumerate(users)}
    i_index = {i: k for k, i in enumerate(item_ids)}
    m = np.full((len(users), len(item_ids)), np.nan)
    for u, i, r in ratings:
        if i in i_index:
            m[u_index[u], i_index[i]] = r
    return m


def damped_mean(values, global_mean, damping=3.0):
    """Compute a user's mean rating shrunk toward `global_mean` when they have few ratings."""
    values = list(values)
    return (sum(values) + damping * global_mean) / (len(values) + damping)


class ItemCF:
    """Shrunk adjusted-cosine item-based k-NN recommender with candidate-specific support metrics."""

    def __init__(self, neighbours=30, shrinkage=10.0):
        self.neighbours = neighbours
        self.shrinkage = shrinkage

    def fit(self, ratings, item_ids):
        """Learn item-item `co_likes` and top-k shrunk adjusted-cosine `similarity` matrices."""
        ratings = list(ratings)
        self.item_ids = list(item_ids)
        self.index = {i: k for k, i in enumerate(self.item_ids)}
        m = _rating_matrix(ratings, self.item_ids)
        # Smoothed binary co-like cosine (`rating >= 4`), reused to personalise the popularity prior.
        liked = (m >= 4).astype(float)
        scale = np.sqrt(liked.sum(axis=0) + 5)
        self.co_likes = (liked.T @ liked) / np.outer(scale, scale)
        np.fill_diagonal(self.co_likes, 0.0)
        self.global_mean = float(np.nanmean(m)) if ratings else 3.0

        # Adjusted cosine: subtract each user's mean rating to remove lenient/harsh rater bias.
        mask = ~np.isnan(m)
        user_means = np.nanmean(np.where(mask, m, np.nan), axis=1, keepdims=True)
        centred = np.where(mask, m - user_means, 0.0)
        sq = centred ** 2
        maskf = mask.astype(float)

        numerator = centred.T @ centred
        # Restrict L2 norms strictly to users who co-rated *both* items `(i, j)`.
        denominator = np.sqrt(sq.T @ maskf) * np.sqrt(maskf.T @ sq)
        with np.errstate(invalid="ignore", divide="ignore"):
            sim = np.where(denominator > 0, numerator / denominator, 0.0)
        co_counts = maskf.T @ maskf
        # Shrink similarities with tiny co-rater counts toward zero and keep only positive links.
        # Prevents sparse item pairs with only 1-2 co-raters from dominating top-k neighbourhoods.
        sim *= co_counts / (co_counts + self.shrinkage)
        np.fill_diagonal(sim, 0.0)
        sim = np.clip(sim, 0.0, None)

        # Retain at most `neighbours` strongest links per target item; round to 12 decimals and
        # break ties by ascending `item_id` so BLAS floating-point order never alters selection.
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
        """Predict 1..5 ratings for all items from `{activity_id: rating}`, or `NaN` where unsupported."""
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
        """Compute per-candidate neighbour support `strength * coverage` in `[0, 1]`.

        For each candidate item `i`:
        - `valid_neighbours` counts rated history items `j` whose retained `similarity[i, j] >= min_sim`.
        - `neighbour_coverage` is `valid_neighbours / len(rated_items)` (fraction of user history supporting `i`).
        - `neighbour_strength` is the mean similarity across those valid neighbours.
        Pass `return_details=True` to obtain the full diagnostic dict surfaced in card explanations.
        """
        rated = [self.index[aid] for aid in user_ratings if aid in self.index]
        links = self.similarity[:, rated]
        # Use an inclusive similarity floor (>= 0.15) so weak links cannot inflate CF confidence.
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
        """Return the liked (`>= 4`) history item ID contributing most strongly to `activity_id`, or `None`."""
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
    """Biased matrix factorisation (`mu + b_u + b_i + p_u . q_i`) trained via stochastic gradient descent."""

    def __init__(self, factors=16, epochs=40, lr=0.01, reg=0.05, seed=42):
        self.factors, self.epochs, self.lr, self.reg = factors, epochs, lr, reg
        self.rng = np.random.default_rng(seed)

    def fit(self, ratings, item_ids):
        """Learn global mean, user/item biases, and latent factor matrices on `(user, item, rating)` triples."""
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
                # Biased Funk-SVD residual: observed rating minus global, user, item, and latent terms.
                u, i, r = int(data[idx, 0]), int(data[idx, 1]), data[idx, 2]
                err = r - (self.mu + self.bu[u] + self.bi[i] + self.P[u] @ self.Q[i])
                self.bu[u] += self.lr * (err - self.reg * self.bu[u])
                self.bi[i] += self.lr * (err - self.reg * self.bi[i])
                # Snapshot `P[u]` before updating so `Q[i]` uses the pre-step user vector.
                pu = self.P[u].copy()
                self.P[u] += self.lr * (err * self.Q[i] - self.reg * pu)
                self.Q[i] += self.lr * (err * pu - self.reg * self.Q[i])
        return self

    def predict(self, user_ratings, reg=1.0):
        """Fold a user's observed ratings into the fixed item space `Q` via ridge regression and score all items."""
        n = len(self.item_ids)
        rows = [(self.index[a], r) for a, r in user_ratings.items() if a in self.index]
        if not rows:
            return np.full(n, np.nan)
        idx = np.array([k for k, _ in rows])
        y = np.array([r for _, r in rows]) - self.mu - self.bi[idx]
        A = np.hstack([np.ones((len(idx), 1)), self.Q[idx]])     # Design matrix: [user_bias_col | item_factors]
        penalty = reg * np.eye(A.shape[1])
        penalty[0, 0] = reg * 0.1                                # Regularise scalar user bias more lightly than latent factors
        w = np.linalg.solve(A.T @ A + penalty, A.T @ y)
        pred = self.mu + self.bi + w[0] + self.Q @ w[1:]
        return np.clip(pred, 1.0, 5.0)
