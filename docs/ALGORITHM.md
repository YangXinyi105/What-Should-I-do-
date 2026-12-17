# How FreeHour ranks activities

Owner: Hongkai Zeng (context engine and hybrid), with Zhang Yinghe (content features) and Wang Zijun (collaborative
filtering). Evaluation by Qing Haoxiang (`evaluation/PROTOCOL.md`).

## 1. Context filter (`recommender/context.py`)
Defaults for the season and time of day follow Wuhan local time (UTC+08:00), including when the server runs elsewhere. Explicit user controls override those defaults.

An activity is a candidate only if it fits the user's budget, the weather (outdoor activities avoid rain, heat and
cold as tagged), the season and, when requested, step-free access. These hard rules are never relaxed. Soft rules
are relaxed one at a time, in the order `time_of_day`, `duration` (up to 150% of the time available), `company`,
`setting`, until six candidates remain or all four rules have been tried. Previously shown, disliked and already rated
activities are filtered as applicable before counting candidates. The summary names rules exceeded by eligible activities.

## 2. Content-based score (`recommender/features.py`, `content.py`)
Each activity is a TF-IDF vector of its tags (repeated three times), category (twice), title and description, joined with
one-hot practical attributes (energy, setting, cost band, location, company) weighted 0.35. Rows are L2-normalised.
The user vector combines interest-tag weights, rated activities (each weighted from -1 to +1 around the scale
midpoint of 3, gaining full influence after five ratings), implicit reactions (like 4.5, save 4.0, not for me 1.5)
and the onboarding preferences. The content score is the cosine similarity, clipped to 0-1.

### Current feedback and tag baselines
`app.py` preserves quiz/manual tag weights. For each tag, the effective weight is the baseline plus 0.1 per current like, minus 0.1 per current dislike, plus `(rating - 3) * 0.05` for each current user rating, then clipped once to 0–1. Saved items remain an implicit item signal without changing tag weights. Removed tags stay excluded. Profile, export and recommendation input share this calculation; undo and rating removal remove their current contributions.

## 3. Collaborative score (`recommender/collaborative.py`)
Item-based collaborative filtering (Sarwar et al., 2001): adjusted-cosine similarity over co-rating users, shrunk by
n / (n + 10) for n co-raters, positive similarities only, keeping at most 30 positive neighbours per activity. Similarities tied to 12 decimal places are ordered by activity ID.
The prediction is the user's damped mean plus the similarity-weighted average of their centred ratings. A biased
matrix-factorisation model is implemented for comparison in the evaluation only.

ItemCF is deployed in the live application because its item-item similarity matrix supports immediate predictions for new users without retraining, maintains full catalogue coverage alongside the fallback rules, and provides transparent item-to-item explanations via `best_reason()` ("Because you enjoyed ..."). `MatrixFactorisation` (biased Funk-SVD with 16 latent factors and ridge-regression fold-in for held-out users) is retained as an offline benchmark to evaluate accuracy–explainability and accuracy–coverage trade-offs across the three fixed simulation seeds.

## 4. Confidence-weighted hybrid (`recommender/hybrid.py`)

Content (CB), collaborative predictions (CF) and Bayesian popularity (POP) are separately
min–max normalised over the catalogue. Each distinct known activity with an explicit rating
or mapped reaction counts once in `n`. An explicit rating takes precedence over a reaction.
For candidate `i`, inspect the similarities retained by ItemCF after shrinkage and neighbour
selection. Keep links to the user's rated activities whose similarity is at least 0.15.
Coverage is the number of these links divided by `n`. Strength is their arithmetic mean.
No usable links give zero strength and coverage. Neither tags alone nor catalogue activities
outside the user's history count as neighbours.

    data_confidence = n / (n + 8)
    neighbour_confidence_i = clip(coverage_i * strength_i, 0, 1)
    alpha_i = 0.3 * data_confidence * neighbour_confidence_i
    relevance_i = 0.9 * [alpha_i * CF_i + (1 - alpha_i) * CB_i] + 0.1 * POP_i

The confidence-weighted hybrid adjusts the 10% popularity term. Each pair of distinct items gets a co-like count from training users who rated both at least four. Divide by the geometric mean of their positive-rating counts after adding five to each count. For each activity, average the user interest weights over its tags and add its observed rating minus three when available. Multiply these interests by the co-like matrix, scale supported scores to [0, 1], and blend them into Bayesian popularity with weight `n / (n + 8)`. No history, unsupported items and flat scores retain Bayesian popularity.

A missing CF prediction sets the effective weight to zero and substitutes the content
score before blending. The original ItemCF estimate still uses positive neighbours,
including weak links. The 0.15 threshold governs confidence in that estimate.
For example, four of eight rated activities linked at 0.5 mean similarity give coverage
0.5, neighbourhood confidence 0.25 and an effective CF weight of 0.0375.
The resulting relevance is multiplied by `0.75 + 0.25 * soft_context_fit` before diversity
and exploration. A weight describes the blend used for this item. It does not estimate
the probability that a student will like the item.

The comparison mode `legacy_hybrid` preserves the previous weight
`min(0.3, n / (n + 8))` wherever CF is available. The standalone CF baseline still
fills missing predictions with Bayesian popularity on the 1–5 scale before normalisation.

## 5. Diversity and exploration
Maximal Marginal Relevance (Carbonell and Goldstein, 1998) re-ranks the list; the "surprise me" slider sets the
weight. At high settings one card is an exploration pick from the user's least-explored category.

## 6. Explanations
Each card initially shows up to three reasons. The expanded panel shows the remaining explanations. Reasons include matching interests, the liked activity behind a collaborative prediction,
an aggregate rating once at least five ratings exist and average at least 3.5, and context reasons such as "fits your
2 h" or "stays dry on a rainy day". "Why this?" shows the normalised component scores. The response-level `alpha` is the user-specific ceiling. The card-level `cf_weight` is the actual coefficient and the adjoining fields report both confidence factors and their counts. Personalisation-off cards omit history values by returning null. The match percentage is the context-weighted relevance before diversity and exploration reranking. It is a ranking score. Aggregate ratings can include simulated data.

## 7. Personalisation off
Stored interests, ratings, reactions and history are ignored; the list is ranked by popularity within the context,
and explicit exclusions in the request still apply.
