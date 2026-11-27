"""Persona-based synthetic interaction generator for cold-system bootstrapping and offline evaluation.

A newly deployed recommender starts with zero collaborative history (system-level
cold start). To develop and benchmark collaborative filtering before real pilot
data exists, we simulate student profiles from nine archetypes:
- Each simulated user blends a primary persona (70%) and a secondary persona (30%)
  plus Gaussian personal noise across all catalogue tags.
- Activities are sampled without replacement using exposure-weighted affinity
  (`exp(1.6 * affinity) * exposure`), reproducing real-world selection bias (MNAR)
  and long-tail popularity skew.
- All random draws derive from an explicit `seed` for deterministic replication.

Simulated accounts are flagged `is_synthetic = 1` in SQLite, have no password
hashes (cannot sign in), and are reported separately from registered accounts.
"""
import math

import numpy as np

from .catalogue import cost_band

# Archetypal student interest profiles mapping controlled tag IDs to [0, 1] baseline affinities.
PERSONAS = {
    "Outdoor Explorer": {"nature": 1.0, "hiking": 1.0, "cycling": 0.9, "photography": 0.8,
                         "lakes": 0.8, "sightseeing": 0.7, "stargazing": 0.6, "adventure": 0.6,
                         "walking": 0.6, "parks": 0.5},
    "Culture Seeker": {"museums": 1.0, "history": 1.0, "architecture": 0.9, "art": 0.8,
                       "local-culture": 0.8, "theatre": 0.7, "music": 0.6, "live-music": 0.5,
                       "sightseeing": 0.5, "reading": 0.4},
    "Gamer and Techie": {"video-games": 1.0, "board-games": 0.9, "coding": 0.9, "tech": 0.9,
                         "puzzles": 0.8, "escape-rooms": 0.7, "film": 0.5, "science": 0.4},
    "Social Butterfly": {"meet-people": 1.0, "karaoke": 0.9, "nightlife": 0.9, "street-food": 0.7,
                         "dining": 0.7, "shopping": 0.6, "dance": 0.6, "board-games": 0.5,
                         "live-music": 0.5},
    "Fitness Fan": {"gym": 1.0, "running": 1.0, "ball-sports": 0.9, "racket-sports": 0.8,
                    "swimming": 0.8, "climbing": 0.7, "yoga": 0.6, "adventure": 0.6,
                    "martial-arts": 0.5, "dance": 0.4},
    "Foodie": {"street-food": 1.0, "dining": 1.0, "cooking": 0.9, "baking": 0.8, "tea": 0.7,
               "coffee": 0.7, "local-culture": 0.6, "shopping": 0.3},
    "Creative Maker": {"crafts": 1.0, "drawing": 1.0, "diy": 0.8, "music-making": 0.8, "art": 0.8,
                       "writing": 0.7, "photography": 0.6, "workshops": 0.6},
    "Calm and Mindful": {"relaxing": 1.0, "meditation": 0.9, "self-care": 0.9, "reading": 0.8,
                         "tea": 0.6, "nature": 0.6, "walking": 0.6, "spa": 0.6, "yoga": 0.5},
    "Community Helper": {"volunteering": 1.0, "environment": 0.9, "animals": 0.9,
                         "gardening": 0.7, "meet-people": 0.6, "languages": 0.5, "nature": 0.4},
}

# Preferred activity energy level per primary persona (1 = chill, 2 = moderate, 3 = active).
PERSONA_ENERGY = {"Outdoor Explorer": 3, "Fitness Fan": 3, "Social Butterfly": 2,
                  "Community Helper": 2, "Culture Seeker": 2, "Foodie": 1,
                  "Gamer and Techie": 1, "Creative Maker": 1, "Calm and Mindful": 1}


def _sigmoid(x):
    """Standard logistic function mapping real-valued latent utility into (0, 1)."""
    return 1 / (1 + math.exp(-x))


def generate(activities, all_tags, n_users=300, seed=2026, min_ratings=12, max_ratings=45):
    """Simulate `n_users` persona profiles and their integer 1..5 rating tuples.

    Returns `(users, ratings)` where `users` is a list of profile metadata dicts
    and `ratings` is a list of `(user_index, activity_id, rating)` tuples.
    """
    if not 0 <= min_ratings <= max_ratings or n_users < 0:
        raise ValueError("Rating bounds and user count must be non-negative and ordered")
    # Clamp per-user sample bounds to the catalogue size when sampling without replacement.
    min_ratings = min(min_ratings, len(activities))
    max_ratings = min(max_ratings, len(activities))
    if n_users and not activities:
        raise ValueError("Simulated users need a non-empty activity catalogue")
    rng = np.random.default_rng(seed)
    names = list(PERSONAS)

    # Item-level visibility (`exposure`) and intrinsic satisfaction offset (`quality`)
    # shared across all users in this seed, creating realistic popularity skew.
    exposure = rng.lognormal(mean=0.0, sigma=0.6, size=len(activities))
    quality = rng.normal(0.0, 0.35, size=len(activities))

    users, ratings = [], []
    for u in range(n_users):
        # Mix two distinct personas (70% primary, 30% secondary) plus idiosyncratic tag noise.
        primary, secondary = rng.choice(len(names), size=2, replace=False)
        p_name, s_name = names[primary], names[secondary]
        weights = {}
        for tag in all_tags:
            w = 0.7 * PERSONAS[p_name].get(tag, 0) + 0.3 * PERSONAS[s_name].get(tag, 0)
            weights[tag] = float(np.clip(w + 0.05 + rng.normal(0, 0.08), 0, 1))
        energy_pref = PERSONA_ENERGY[p_name]
        budget_sensitivity = float(rng.uniform(0.1, 0.9))

        # Activity affinity emphasizes the single best-matching tag (60%) alongside overall tag overlap (40%).
        affinity = np.zeros(len(activities))
        for k, a in enumerate(activities):
            tag_w = [weights[t] for t in a["tags"]]
            affinity[k] = 0.6 * max(tag_w) + 0.4 * float(np.mean(tag_w))

        # Latent satisfaction combines tag affinity, energy alignment, cost penalty, and intrinsic item quality.
        latent = (2.4 * affinity
                  + 0.4 * np.array([1 - abs(a["energy"] - energy_pref) / 2 for a in activities])
                  - 0.5 * budget_sensitivity * np.array([cost_band(a["cost_cny"]) / 3 for a in activities])
                  + quality)

        # Selection bias: users disproportionately try activities that are both appealing and well-known.
        p_try = np.exp(1.6 * affinity) * exposure
        p_try /= p_try.sum()
        n_rated = int(rng.integers(min_ratings, max_ratings + 1))
        tried = rng.choice(len(activities), size=n_rated, replace=False, p=p_try)
        for k in tried:
            z = latent[k] + rng.normal(0, 0.45)
            value = 1 + 4 * _sigmoid(2.2 * (z - 0.55))
            ratings.append((u, activities[k]["id"], int(np.clip(round(value), 1, 5))))

        users.append({
            "index": u,
            "username": f"synthetic_{u:03d}",
            "persona": p_name,
            "secondary": s_name,
            "tag_weights": weights,
            "energy": energy_pref,
        })
    return users, ratings


def quiz_tags(user, rng, n=5):
    """Simulate onboarding tag selection: draw mostly from top-ranked true affinities with realistic noise."""
    ranked = sorted(user["tag_weights"], key=lambda t: -user["tag_weights"][t])
    if n < 0:
        raise ValueError("Quiz size must be non-negative")
    count = min(n, len(ranked))
    first_count = min(3, count)
    # Pick up to 3 tags from the user's top 6 affinities, then draw the remainder from the runner-up tier.
    picks = list(rng.choice(ranked[:6], size=first_count, replace=False))
    remaining = ranked[6:15] + [tag for tag in ranked[:6] if tag not in picks] + ranked[15:]
    # Preserve the original second-tier pool size on the standard 5-tag onboarding quiz.
    second_tier = remaining[:max(len(ranked[6:15]), count - first_count)]
    picks.extend(rng.choice(second_tier, size=count - first_count, replace=False))
    return {t: 1.0 for t in picks}
