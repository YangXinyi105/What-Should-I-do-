"""Hybrid content representation of catalogue activities.

Each activity is embedded into a joint vector space `[text_tfidf | STRUCT_WEIGHT * structured]`:
1. Text block: controlled tags (repeated 3x), category key (repeated 2x), title, and
   description vectorised with sublinear TF-IDF (Salton and Buckley, 1988).
2. Structured block: 19 binary indicators encoding practical facets (energy level,
   indoor/outdoor setting, CNY cost band, Wuhan location tier, and social company)
   so activities with similar prose but very different logistics remain distinguishable.

Every item row is L2-normalised to unit length, turning matrix dot products directly
into cosine similarities for both content-based scoring and MMR diversity.
"""
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from ..catalogue import COMPANY, LOCATIONS, SETTINGS, cost_band

STRUCT_WEIGHT = 0.35   # Relative weight of structured practical attributes against TF-IDF text
TAG_REPEAT = 3         # Term-frequency boost for curated interest tags
CATEGORY_REPEAT = 2    # Term-frequency boost for top-level category identifiers


def _normalise_rows(m):
    """L2-normalise each row of 2D array `m`, guarding zero-norm rows against division by zero."""
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    return m / np.maximum(norms, 1e-12)


def _structured(energy=None, setting=None, band=None, location=None, company=()):
    """Encode practical attributes into a fixed 19-dimensional indicator vector.

    Slot layout: energy (3) | setting (3) | cost_band (4) | location (5) | social company (4).
    Shared by both activity feature rows and user onboarding preference vectors.
    """
    v = np.zeros(3 + len(SETTINGS) + 4 + len(LOCATIONS) + len(COMPANY))
    offset = 0
    if energy:
        v[offset + energy - 1] = 1
    offset += 3
    if setting in SETTINGS:
        v[offset + SETTINGS.index(setting)] = 1
    offset += len(SETTINGS)
    if band is not None:
        v[offset + band] = 1
    offset += 4
    if location in LOCATIONS:
        v[offset + LOCATIONS.index(location)] = 1
    offset += len(LOCATIONS)
    for c in company:
        v[offset + COMPANY.index(c)] = 1
    return v


class ItemFeatures:
    """Precomputed TF-IDF + structured feature matrix and pairwise item cosine similarities."""

    def __init__(self, activities):
        self.ids = [a["id"] for a in activities]
        self.index = {aid: i for i, aid in enumerate(self.ids)}
        self.tags = [set(a["tags"]) for a in activities]

        docs = [self._document(a) for a in activities]
        # `token_pattern` keeps hyphenated controlled tags (e.g. `street-food`) as single tokens.
        self.vectorizer = TfidfVectorizer(token_pattern=r"[a-z][a-z\-]+[a-z]",
                                          stop_words="english", sublinear_tf=True)
        text = self.vectorizer.fit_transform(docs).toarray()
        self.n_text = text.shape[1]
        known_tags = sorted(set().union(*self.tags))
        tag_rows = self.vectorizer.transform(known_tags).toarray()
        self.tag_vectors = dict(zip(known_tags, tag_rows))

        struct = np.array([
            _structured(a["energy"], a["setting"], cost_band(a["cost_cny"]),
                        a["location"], a["social"])
            for a in activities
        ])
        self.matrix = _normalise_rows(np.hstack([text, STRUCT_WEIGHT * _normalise_rows(struct)]))
        # Precomputed `(n_items, n_items)` cosine similarity matrix shared by MMR and ILD metrics.
        self.similarity = self.matrix @ self.matrix.T

    @staticmethod
    def _document(a):
        """Build a synthetic text document weighting tags (3x) and category (2x) above prose."""
        words = [" ".join(a["tags"])] * TAG_REPEAT + [a["category"]] * CATEGORY_REPEAT
        words += [a["title"].lower(), a["description"].lower()]
        return " ".join(words)

    def vector(self, activity_id):
        """Return the unit-length feature row corresponding to `activity_id`."""
        return self.matrix[self.index[activity_id]]

    def tag_vector(self, tag_weights):
        """Project weighted user interest tags into the TF-IDF subspace (zero-padded on structured slots)."""
        v = np.zeros(self.matrix.shape[1])
        for tag, weight in tag_weights.items():
            if weight <= 0:
                continue
            t = self.tag_vectors.get(tag)
            if t is None:
                t = self.vectorizer.transform([tag]).toarray()[0]
            v[: self.n_text] += weight * t
        norm = np.linalg.norm(v)
        return v / norm if norm else v

    def preference_vector(self, prefs):
        """Project onboarding preferences (`energy`, `setting`, `budget`) into the structured subspace."""
        band = {"free": 0, "low": 1, "medium": 2}.get(prefs.get("budget"))
        setting = prefs.get("setting") if prefs.get("setting") in ("indoor", "outdoor") else None
        energy = prefs.get("energy") if prefs.get("energy") in (1, 2, 3) else None
        s = _structured(energy, setting, band)
        if not s.any():
            return np.zeros(self.matrix.shape[1])
        v = np.zeros(self.matrix.shape[1])
        v[self.n_text:] = STRUCT_WEIGHT * s / np.linalg.norm(s)
        return v
