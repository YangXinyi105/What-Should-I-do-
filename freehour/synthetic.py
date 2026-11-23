"""Persona-based synthetic users.

A brand-new recommender has no interaction history (the cold-start problem for
the whole system, not just one user). To develop and evaluate collaborative
filtering before real users exist, we simulate students from nine personas.
Each synthetic user mixes a primary persona (70%) with a secondary one (30%),
adds personal noise, and rates activities they are *likely to have tried*
(popular and appealing ones), which reproduces the selection bias and long
tail seen in real rating data. Everything is seeded, so results are repeatable.

These users are clearly marked `is_synthetic` in the database, can never log
in, and are reported as synthetic in the evaluation and the demonstration.
"""
import math

import numpy as np

from .catalogue import cost_band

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

PERSONA_ENERGY = {"Outdoor Explorer": 3, "Fitness Fan": 3, "Social Butterfly": 2,
                  "Community Helper": 2, "Culture Seeker": 2, "Foodie": 1,
                  "Gamer and Techie": 1, "Creative Maker": 1, "Calm and Mindful": 1}


def _sigmoid(x):
    return 1 / (1 + math.exp(-x))


def generate(activities, all_tags, n_users=300, seed=2026, min_ratings=12, max_ratings=45):
    """Return (users, ratings). users: list of dicts; ratings: list of (user_index, activity_id, rating)."""
    if not 0 <= min_ratings <= max_ratings or n_users < 0:
        raise ValueError("Rating bounds and user count must be non-negative and ordered")
    # Sampling distinct activities caps a small catalogue at its actual size.
    min_ratings = min(min_ratings, len(activities))
    max_ratings = min(max_ratings, len(activities))
    if n_users and not activities:
        raise ValueError("Simulated users need a non-empty activity catalogue")
    rng = np.random.default_rng(seed)
    names = list(PERSONAS)

    # Some activities are simply better known or better liked than others.
    exposure = rng.lognormal(mean=0.0, sigma=0.6, size=len(activities))
    quality = rng.normal(0.0, 0.35, size=len(activities))

    users, ratings = [], []
    for u in range(n_users):
        primary, secondary = rng.choice(len(names), size=2, replace=False)
        p_name, s_name = names[primary], names[secondary]
        weights = {}
        for tag in all_tags:
            w = 0.7 * PERSONAS[p_name].get(tag, 0) + 0.3 * PERSONAS[s_name].get(tag, 0)
            weights[tag] = float(np.clip(w + 0.05 + rng.normal(0, 0.08), 0, 1))
        energy_pref = PERSONA_ENERGY[p_name]
        budget_sensitivity = float(rng.uniform(0.1, 0.9))

        affinity = np.zeros(len(activities))
        for k, a in enumerate(activities):
            tag_w = [weights[t] for t in a["tags"]]
            affinity[k] = 0.6 * max(tag_w) + 0.4 * float(np.mean(tag_w))

        latent = (2.4 * affinity
                  + 0.4 * np.array([1 - abs(a["energy"] - energy_pref) / 2 for a in activities])
                  - 0.5 * budget_sensitivity * np.array([cost_band(a["cost_cny"]) / 3 for a in activities])
                  + quality)

        # People rate what they have tried: appealing and well-known activities.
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
    """Simulate the onboarding quiz: a user picks tags they genuinely like (with some noise)."""
    ranked = sorted(user["tag_weights"], key=lambda t: -user["tag_weights"][t])
    if n < 0:
        raise ValueError("Quiz size must be non-negative")
    count = min(n, len(ranked))
    first_count = min(3, count)
    picks = list(rng.choice(ranked[:6], size=first_count, replace=False))
    remaining = ranked[6:15] + [tag for tag in ranked[:6] if tag not in picks] + ranked[15:]
    # Retain the original second-tier sampling on the standard five-tag quiz.
    second_tier = remaining[:max(len(ranked[6:15]), count - first_count)]
    picks.extend(rng.choice(second_tier, size=count - first_count, replace=False))
    return {t: 1.0 for t in picks}
