"""Content-based filtering in the shared TF-IDF + structured-attribute item space.

A user's taste profile is constructed as a unit vector combining three signals:
1. Interest tags (selected during onboarding, edited in Profile, and nudged by feedback).
2. Rated or reacted-to activities (positive ratings/likes pull the vector toward similar
   items; low ratings/dislikes push it away).
3. Practical onboarding preferences (usual energy level, indoor/outdoor setting, budget).

Relevance is the cosine similarity between each item's unit vector and the user vector,
clipped to `[0, 1]`. Because this requires zero peer ratings, it carries cold-start
recommendations before collaborative filtering has sufficient evidence.
"""
import numpy as np

# Pseudo-ratings on the 1..5 scale assigned to implicit reactions when no explicit rating exists.
IMPLICIT_RATING = {"like": 4.5, "save": 4.0, "dislike": 1.5}


def user_vector(features, tag_weights, ratings, prefs=None):
    """Construct an L2-normalised user taste vector (or `None` when no positive/history signal exists).

    `ratings` maps `activity_id -> 1..5` (merging explicit star ratings and `IMPLICIT_RATING`s).
    """
    dim = features.matrix.shape[1]
    tag_part = features.tag_vector(tag_weights) if tag_weights else np.zeros(dim)

    # Centre ratings around neutral 3.0 so 5★ contributes +1.0 and 1★ contributes -1.0.
    item_part = np.zeros(dim)
    for aid, r in ratings.items():
        if aid in features.index:
            item_part += ((r - 3.0) / 2.0) * features.vector(aid)
    norm = np.linalg.norm(item_part)
    if norm:
        # Ramp history influence linearly over the first 5 interactions (up to 1.2x tag norm)
        # so a single early click does not overwhelm explicit onboarding tags.
        item_part = item_part / norm * min(1.0, len(ratings) / 5.0) * 1.2

    pref_part = features.preference_vector(prefs or {})
    v = tag_part + item_part + pref_part
    norm = np.linalg.norm(v)
    return v / norm if norm else None


def content_scores(features, profile_vector):
    """Return clipped `[0, 1]` cosine similarities between every catalogue item and `profile_vector`."""
    if profile_vector is None:
        return np.zeros(len(features.ids))
    return np.clip(features.matrix @ profile_vector, 0.0, 1.0)


def matching_tags(features, activity_id, tag_weights, limit=2):
    """Return up to `limit` shared interest tags ordered by descending user weight (for card explanations)."""
    shared = [t for t in features.tags[features.index[activity_id]] if tag_weights.get(t, 0) > 0]
    return sorted(shared, key=lambda t: (-tag_weights[t], t))[:limit]
