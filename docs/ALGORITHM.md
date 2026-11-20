# How FreeHour ranks activities

Owner: Hongkai Zeng (context engine and hybrid), with Zhang Yinghe (content features) and Wang Zijun (collaborative
filtering). Evaluation by Qing Haoxiang (`evaluation/PROTOCOL.md`).

## 1. Context filter (`recommender/context.py`)
An activity is a candidate only if it fits the user's budget, the weather (outdoor activities avoid rain, heat and
cold as tagged), the season and, when requested, step-free access. These hard rules are never relaxed. Soft rules
are relaxed one at a time, in the order `time_of_day`, `duration` (up to 150% of the time available), `company`,
`setting`, until at least six candidates remain; every relaxation is reported to the user.

## 2. Content-based score (`recommender/features.py`, `content.py`)
Each activity is a TF-IDF vector of its tags (repeated three times), category (twice) and description, joined with
one-hot practical attributes (energy, setting, cost band, location, company) weighted 0.35. Rows are L2-normalised.
The user vector combines interest-tag weights, rated activities (each weighted from -1 to +1 around the scale
midpoint of 3, gaining full influence after five ratings), implicit reactions (like 4.5, save 4.0, not for me 1.5)
and the onboarding preferences. The content score is the cosine similarity, clipped to 0-1.

### Current feedback and tag baselines
`app.py` preserves quiz/manual tag weights. For each tag, the effective weight is the baseline plus 0.1 per current like, minus 0.1 per current dislike, plus `(rating - 3) * 0.05` for each current user rating, then clipped once to 0–1. Saved items remain an implicit item signal without changing tag weights. Removed tags stay excluded. Profile, export and recommendation input share this calculation; undo and rating removal remove their current contributions.

## 3. Collaborative score (`recommender/collaborative.py`)
Item-based collaborative filtering (Sarwar et al., 2001): adjusted-cosine similarity over co-rating users, shrunk by
n / (n + 10) for n co-raters, positive similarities only, keeping exactly the 30 most similar activities per activity.
The prediction is the user's damped mean plus the similarity-weighted average of their centred ratings. A biased
matrix-factorisation model is implemented for comparison in the evaluation only.

## 4. Adaptive hybrid (`recommender/hybrid.py`)
Scores are min-max normalised, then

    relevance = 0.9 * [a * CF + (1 - a) * CB] + 0.1 * POP,     a = min(0.3, n / (n + 8))

where n is the number of ratings and reactions and POP is a Bayesian-average popularity. A new user relies on content;
the collaborative weight reaches its cap of 0.3 after four signals. The cap was chosen on validation seed 99 (nDCG@10
0.161 at 0.3, 0.151 without CF, 0.141 at 0.7). The final score multiplies relevance by 0.75 + 0.25 * soft context fit.

## 5. Diversity and exploration
Maximal Marginal Relevance (Carbonell and Goldstein, 1998) re-ranks the list; the "surprise me" slider sets the
weight. At high settings one card is an exploration pick from the user's least-explored category.

## 6. Explanations
Each card lists up to three reasons: matching interests, the liked activity behind a collaborative prediction,
an aggregate rating once at least five ratings exist and average at least 3.5, and context reasons such as "fits your
2 h" or "stays dry on a rainy day". "Why this?" shows the score of every component.

## 7. Personalisation off
Stored interests, ratings, reactions and history are ignored; the list is ranked by popularity within the context,
and explicit exclusions in the request still apply.
