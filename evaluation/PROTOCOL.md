# FreeHour evaluation protocol, revision 5

Revision 5 compares two production scoring modes. The previous global CF weight and the new candidate-specific confidence weight use the same fitted model, split, quiz, seen-item exclusions, K and tie-breaking. The primary comparison ranks unseen candidates before live context, exploration or MMR. The additional diversity row uses MMR weight 0.2 with the new scorer.

For a user with n distinct scored activities the old mode uses min(0.3, n/(n+8)); a missing CF prediction falls back to content. The new weight multiplies 0.3 by n/(n+8), the mean retained neighbour similarity at or above 0.15, and the number of such neighbours divided by n. Both methods use the production CF score. Candidate confidence governs the blend; unavailable CF evidence gives zero CF weight. The multiplicative rule and its constants were fixed before these runs. The three benchmark seeds were already inspected in earlier revisions.

Revision 5 tunes the 10% popularity component on validation seed 99. The explored alternatives included content/category adjustments, an additional co-like scoring term and interest-conditioned popularity. Within the popularity experiment we compared frequency exponents 0.5, 0.75 and 1, ratings alone, quiz alone or both, and history-confidence multipliers 0.25, 0.5, 0.75 and 1. The selected combination used both signals, exponent 0.5 and multiplier 1, retaining full validation coverage. The global hybrid and standalone comparators keep their original popularity term. The same three benchmark seeds are used to compare revisions.

Positive CF neighbours tied at 12 decimal places and ordinary relevance scores tied at that precision use ascending activity ID. MMR retains catalogue order on exact utility ties.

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

The eight methods are Random, Popularity, Content-based, Item-based CF, Matrix
factorisation, the global hybrid baseline, the confidence-weighted FreeHour hybrid and the latter with diversity weight 0.2. Preserve their
hyperparameters. For standalone CF ranking, an item without a predicted rating uses its Bayesian popularity on the original 1–5 scale. A user with no visible ratings therefore gets the popularity order. Revision 2 assigned zero to every undefined score, which ranked catalogue rows by their storage order for cold users. The hybrid retains its content fallback. The separate CF RMSE calculation retains its original item-mean fallback. The deployed CF cap remains 0.3.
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
The primary comparison is confidence-weighted minus global hybrid. For precision, nDCG and intra-list diversity, bootstrap the paired user differences. For catalogue coverage, resample the same eligible users in both arms, recompute the size of each union of top-10 IDs divided by catalogue size, then take the paired difference. The coverage point estimate uses all original eligible users exactly once. Coverage intervals reflect variation in unique recommendations under user resampling and can be asymmetric. Intervals are descriptive, pointwise 95% intervals for each seed and metric. Also retain the comparison with the content-only method. Intervals
describe user variation conditional on the fitted model and simulated dataset.
Report every seed separately and the unweighted three-seed mean and range. The mean of the seed-level differences is descriptive; there is no pooled cross-seed interval. Report the average effective CF weight and the share of eligible unseen user–activity pairs with positive new weight to aid interpretation.

## Validation audit

Generate seed 99 separately. Audit CF caps `[0, 0.1, 0.2, 0.3, 0.5, 0.7]`
on one fixed split, using nDCG@10 for ordering and lower cap to break a tie.
Save all candidates and per-user results. Vary only the confidence-weight coefficient on the validation dataset. Preserve the requested deployment coefficient 0.3 regardless of its validation rank.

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

Compare Popularity, Content-based, Item-based CF, the confidence-weighted hybrid and the previous global hybrid. With zero visible history both hybrids must rank identically. At higher history counts the candidate-specific term depends on the item’s evidence and can differ even after the old global weight reaches its cap. Show pointwise 95% user-bootstrap intervals and paired confidence-minus-global intervals with confidence `1 - 0.05/6` for the six cold-start comparisons.

## Execution and checks

1. `python -m pytest tests/test_evaluation.py -q`
2. `python -m evaluation.evaluate --pilot`
3. Inspect the pilot: 60 users, at most 12 cold users, eight methods, full cap
   grid and 200 bootstrap resamples. Verify disjointness, candidate exclusions,
   list uniqueness/length, population counts, zero-history equality and raw
   aggregation. Rerun the pilot and compare scientific outputs.
4. `python -m evaluation.evaluate` runs the full three-seed protocol and writes
   `results/metrics.json`, manifests, raw JSONL, validation results and charts.
5. The completed run writes its audit to `checks.json` inside the directory named by `results/metrics.json` (`artifact_directory`). Run `python -m evaluation.evaluate --verify` to check source and artifact hashes, ranking exclusions, held-out relevance labels, four ranking metrics per list, the six main per-method means, catalogue coverage and the four requested paired point estimates. Add `--pilot` to verify the pilot.
6. Python 3.10 supports numerical evaluation and verification. A full or pilot run publishes its quantitative results with an empty chart list when plotting is unavailable. Python 3.11 or newer with the project's Matplotlib dependency can run `python -m evaluation.evaluate --charts-only` to rebuild charts from the saved data. The `charts` list in `metrics.json` identifies figures rendered for the current results. Existing results remain available while another run is being computed. Numerical artifacts, rendered charts, their hashes and the audit are built in a temporary directory. A complete run is published by replacing the top-level `metrics.json` once. A competing writer receives a retry message. Older published directories can be removed when their reports and open readers are no longer needed. The pilot has a separate manifest under `results/pilot/`; the performance benchmark stays in `results/benchmark.json`.

The script writes protocol and dataset manifests into staging before model fitting. The audit also compares the public primary-seed results with the saved per-seed results. It
records package versions and SHA-256 hashes of the data and source files.
All measured values, including negative differences, enter the saved results.

## Performance benchmark

`python -m evaluation.benchmark` measures wall-clock latency through the Flask
test client after ten warm-up requests. It times 300 recommendation reads and 60 rating writes. Each write is followed by a separately timed first recommendation read, which refreshes the model when a rating revision has changed. The concurrent HTTP workload uses independent client cookies on the same demo account and requests recommendations without think time. Each request opens a connection, reads the full HTTP response, and validates the JSON payload. Authentication and request errors are counted. Environment, modes, seeds, actual sample counts and latency distributions accompany each result.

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
