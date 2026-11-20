# FreeHour evaluation protocol, version 2

Protocol fixed before the version 2 runs on 4 November 2026.

## Data and task

The catalogue contains team-authored activities. `freehour.synthetic.generate`
creates ratings from nine personas, tag affinity, energy, cost, item quality,
exposure and noise. The onboarding quiz selects five tags from each simulated
user's preferences. This shared tag mechanism favours content methods. The
evaluation measures ranking within this simulation and the existing catalogue.

Primary benchmark seed: **2026**, inspected during the version 1 review.
Fixed replication seeds: **2027 and 2028**. Validation data seed: **99**.
Each full run uses 300 users. No result-dependent seed or parameter changes.
Data, split and quiz generators are separate objects; the split and quiz each
use the data seed. Random baseline seed = data seed + 20000; cold-user selection
seed = data seed + 30000; bootstrap seed = data seed + 40000. Matrix
factorisation uses seed 42, 16 factors and 40 epochs.

For users with at least 15 ratings, shuffle their ratings and reserve
`max(4, floor(0.25 * number_of_ratings))` as a query set. Other ratings train
the main comparison. Rank the full catalogue excluding the user's training
items. A relevant item has query rating >= 4. Other candidate items have zero
observed relevance. Save actual split sizes and fractions.

The seven methods are Random, Popularity, Content-based, Item-based CF, Matrix
factorisation, Hybrid and Hybrid with diversity weight 0.2. Preserve their
existing implementations and hyperparameters. The deployed CF cap remains 0.3.
TF-IDF uses the known catalogue; learned rating statistics use training ratings.

## Population, metrics and uncertainty

Accuracy, diversity, novelty and catalogue coverage use the same users: those
with a query set containing at least one relevant item. Retain excluded users
in the raw records with the reason `no_relevant_query`. Report total, eligible,
evaluated and excluded counts. K = 10; precision has denominator 10. Recall,
binary nDCG, hit rate, pairwise content dissimilarity, interaction self-information
and catalogue coverage use `freehour/recommender/metrics.py`.

Store each user's support/query items, recommendations and metrics. RMSE uses
every held-out rating, with all predictions saved. Bootstrap whole users with
replacement 10000 times. Report percentile 95% intervals for P@10 and nDCG@10.
The prespecified main paired comparison is Hybrid minus Content-based. Intervals
describe user variation conditional on the fitted model and simulated dataset.
Report every seed separately and the three-seed mean and range.

## Validation audit

Generate seed 99 separately. Audit CF caps `[0, 0.1, 0.2, 0.3, 0.5, 0.7]`
on one fixed split, using nDCG@10 for ordering and lower cap to break a tie.
Save all candidates and per-user results. Keep deployment at cap 0.3 and report
its rank and difference from 0.7. This audit does not select a new deployment
parameter from the previously inspected benchmark.

## New-user experiment

From users with at least 20 support ratings, sample at most 150 with the fixed
cold-user seed. Freeze their IDs, support order and query sets in the manifest
before fitting any model. The cold background model uses all ratings from
the other users. No cold-user rating contributes to CF, popularity, means or
interaction frequencies.

Reveal the first n support ratings for n in `[0, 1, 3, 5, 10, 20]`, keeping the
same five quiz tags and query set. Only the visible n items are excluded from
the recommendation candidates. Hidden support items remain candidates. The
background model stays fixed; only the target user's profile gains information.

Compare Popularity, Content-based, Item-based CF, adaptive Hybrid and Hybrid
with fixed alpha 0.3. The adaptive alpha is `min(0.3, n/(n+8))`; its cap is
reached at four ratings. Both hybrids must have identical rankings at n >= 5.
The no-CF-prediction fallback is identical in both methods. Show pointwise 95%
user-bootstrap intervals and paired Adaptive-minus-Fixed intervals with
confidence `1 - 0.05/6` for the six planned comparisons (Bonferroni correction).

## Execution and checks

1. `python -m pytest tests/test_evaluation.py -q`
2. `python -m evaluation.evaluate --pilot`
3. Inspect the pilot: 60 users, at most 12 cold users, seven methods, full cap
   grid and 200 bootstrap resamples. Verify disjointness, candidate exclusions,
   list uniqueness/length, population counts, fixed/adaptive equality and raw
   aggregation. Rerun the pilot and compare scientific outputs.
4. `python -m evaluation.evaluate` runs the full three-seed protocol and writes
   `results/metrics.json`, manifests, raw JSONL, validation results and charts.
5. `python -m evaluation.evaluate --charts-only` rebuilds charts from saved data.

The script writes protocol and dataset manifests before model fitting. It
records package versions and SHA-256 hashes of the data and source files.
All measured values, including negative differences, enter the saved results.

## Performance benchmark

`python -m evaluation.benchmark` measures wall-clock latency through the Flask
test client after ten warm-up requests. The HTTP workload uses concurrent
clients with independent cookies and the same demo account, requests only
recommendations, and applies no think time. Authentication, worker and HTTP
errors are counted. Environment, modes, seeds and actual sample counts accompany
each result. The final integrated HTTP run is performed after application QA.

## Sources

- Herlocker et al. (2004), *Evaluating Collaborative Filtering Recommender
  Systems*. https://doi.org/10.1145/963770.963772
- Volkovs, Yu and Poutanen (2017), *DropoutNet: Addressing Cold Start in
  Recommender Systems*. https://papers.neurips.cc/paper/7081-dropoutnet-addressing-cold-start-in-recommender-systems.pdf
- Ji et al. (2023), *A Critical Study on Data Leakage in Recommender System
  Offline Evaluation*. https://doi.org/10.1145/3569930
- Ferrari Dacrema, Cremonesi and Jannach (2019), *Are We Really Making Much
  Progress? A Worrying Analysis of Recent Neural Recommendation Approaches*.
  https://doi.org/10.1145/3298689.3347058
