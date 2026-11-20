"""Recommendation engine for FreeHour.

features       - turns activities into content vectors (TF-IDF + attributes)
content        - content-based filtering from interest tags and ratings
collaborative  - item-based collaborative filtering and matrix factorisation
context        - hard filters, progressive relaxation and soft context scores
hybrid         - the adaptive hybrid, MMR diversity and explanations
metrics        - offline evaluation metrics shared by tests and evaluation
"""
from .context import Context
from .hybrid import FreeHourRecommender, UserProfile

__all__ = ["Context", "FreeHourRecommender", "UserProfile"]
