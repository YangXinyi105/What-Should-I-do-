"""Content representation of activities.

Each activity becomes a short "document" (tags repeated three times, the
category twice, then the title and description) which is vectorised with
TF-IDF (Salton and Buckley, 1988). We append one-hot structured attributes
(energy, setting, cost band, location, company) so that two activities with
similar words but very different practicalities do not look identical.
Rows are L2-normalised, so a dot product between two rows is their cosine.
"""
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from ..catalogue import COMPANY, LOCATIONS, SETTINGS, cost_band

STRUCT_WEIGHT = 0.35   # how much practical attributes count against words
TAG_REPEAT = 3
CATEGORY_REPEAT = 2


def _normalise_rows(m):
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    return m / np.maximum(norms, 1e-12)


def _structured(energy=None, setting=None, band=None, location=None, company=()):
    """One-hot block shared by activities and by user preferences (19 values)."""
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
    def __init__(self, activities):
        self.ids = [a["id"] for a in activities]
        self.index = {aid: i for i, aid in enumerate(self.ids)}
        self.tags = [set(a["tags"]) for a in activities]

        docs = [self._document(a) for a in activities]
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
        # Item-item content similarity, reused by MMR and by the ILD metric.
        self.similarity = self.matrix @ self.matrix.T

    @staticmethod
    def _document(a):
        words = [" ".join(a["tags"])] * TAG_REPEAT + [a["category"]] * CATEGORY_REPEAT
        words += [a["title"].lower(), a["description"].lower()]
        return " ".join(words)

    def vector(self, activity_id):
        return self.matrix[self.index[activity_id]]

    def tag_vector(self, tag_weights):
        """Project weighted interest tags into the same space as the items."""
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
        """Encode onboarding preferences (energy, setting, budget) as a vector."""
        band = {"free": 0, "low": 1, "medium": 2}.get(prefs.get("budget"))
        setting = prefs.get("setting") if prefs.get("setting") in ("indoor", "outdoor") else None
        energy = prefs.get("energy") if prefs.get("energy") in (1, 2, 3) else None
        s = _structured(energy, setting, band)
        if not s.any():
            return np.zeros(self.matrix.shape[1])
        v = np.zeros(self.matrix.shape[1])
        v[self.n_text:] = STRUCT_WEIGHT * s / np.linalg.norm(s)
        return v
