"""Context-aware, explainable hybrid recommendation engine for FreeHour.

Submodules:
- `features`      : TF-IDF text + structured practical-attribute item representations.
- `content`       : Cold-start-ready content-based taste profiles and cosine scoring.
- `collaborative` : Item-based k-NN collaborative filtering (live) and biased Funk-SVD (offline baseline).
- `context`       : Hard situational pre-filtering, progressive soft relaxation, and comfort re-weighting.
- `hybrid`        : Candidate-level confidence-weighted blending, greedy MMR diversity, and explanations.
- `metrics`       : Ranking, beyond-accuracy, and rating-prediction metrics shared by tests and evaluation.
"""
from .context import Context
from .hybrid import FreeHourRecommender, UserProfile

__all__ = ["Context", "FreeHourRecommender", "UserProfile"]
