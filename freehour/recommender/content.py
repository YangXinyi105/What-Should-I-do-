"""Content-based filtering.

A user's taste is a vector in the item space built from three sources:
1. interest tags (from the onboarding quiz, edited by the user, nudged by feedback);
2. activities they have rated or reacted to (likes pull towards, dislikes push away);
3. practical preferences from onboarding (energy, indoor/outdoor, budget).
The score of an activity is the cosine between the user vector and the item
vector, clipped at zero. This works from the very first visit, which is why it
carries the cold-start case before collaborative filtering has any data.
"""
import numpy as np

# Implicit feedback converted to the 1-5 rating scale (explicit ratings win).
IMPLICIT_RATING = {"like": 4.5, "save": 4.0, "dislike": 1.5}


def user_vector(features, tag_weights, ratings, prefs=None):
    """Build the taste vector. `ratings` maps activity id -> 1..5 (explicit+implicit)."""
    dim = features.matrix.shape[1]
    tag_part = features.tag_vector(tag_weights) if tag_weights else np.zeros(dim)

    item_part = np.zeros(dim)
    for aid, r in ratings.items():
        if aid in features.index:
            item_part += ((r - 3.0) / 2.0) * features.vector(aid)   # -1 .. +1
    norm = np.linalg.norm(item_part)
    if norm:
        # Rated items gain influence as the user rates more (full weight at 5).
        item_part = item_part / norm * min(1.0, len(ratings) / 5.0) * 1.2

    pref_part = features.preference_vector(prefs or {})
    v = tag_part + item_part + pref_part
    norm = np.linalg.norm(v)
    return v / norm if norm else None


def content_scores(features, profile_vector):
    """Cosine similarity of every activity to the user (0..1)."""
    if profile_vector is None:
        return np.zeros(len(features.ids))
    return np.clip(features.matrix @ profile_vector, 0.0, 1.0)


def matching_tags(features, activity_id, tag_weights, limit=2):
    """Tags shared by the user and the activity, strongest first (for explanations)."""
    shared = [t for t in features.tags[features.index[activity_id]] if tag_weights.get(t, 0) > 0]
    return sorted(shared, key=lambda t: (-tag_weights[t], t))[:limit]
