# FreeHour evaluation results explained (v4.2.0)

This document explains the published offline evaluation, the performance measurements and the repository checks:
what was measured, how to read each chart and table, and what the numbers do and do not show. The method is defined
in [`../evaluation/PROTOCOL.md`](../evaluation/PROTOCOL.md). The commands for re-running everything are in
[`TESTING.md`](TESTING.md#7-offline-evaluation).

All figures and numbers come from the run currently published by `evaluation/results/metrics.json`:
**`run-410da0ba27ef49409717a1cf3c01797b`**, generated on 2026-11-27 with protocol version 5, which took 61.6 s. On this
branch, `python -m evaluation.evaluate --verify` reports `"passed": true` with source and artifact hashes matching.

## Contents

1. [How the evaluation works](#1-how-the-evaluation-works)
2. [Headline results over three seeds](#2-headline-results-over-three-seeds)
3. [Seed 2026 in detail](#3-seed-2026-in-detail)
4. [How much does collaborative filtering contribute?](#4-how-much-does-collaborative-filtering-contribute)
5. [Cold start: new users](#5-cold-start-new-users)
6. [Diversity versus precision](#6-diversity-versus-precision)
7. [Choosing the collaborative cap](#7-choosing-the-collaborative-cap)
8. [The dataset behind the evaluation](#8-the-dataset-behind-the-evaluation)
9. [Rating-prediction error](#9-rating-prediction-error)
10. [Response time](#10-response-time)
11. [Repository checks](#11-repository-checks)
12. [What the results do not show](#12-what-the-results-do-not-show)

---

## 1. How the evaluation works

FreeHour has no real users yet, so the recommender is evaluated **offline** on persona-based simulated users from
`freehour/synthetic.py`. Nine personas differ in tag affinity, energy, cost, quality preference, exposure and noise.

| Setting | Value |
|---|---|
| Seeds | 2026 (primary), 2027 and 2028 (replications); seed 99 for validation only |
| Users per seed | 300 simulated users |
| Hold-out | About a quarter of each eligible user's ratings, at least 4 (seed 2026: 1,965 of 8,505 ratings, 23.1 %) |
| Relevant item | A held-out rating of 4 or 5 stars |
| Evaluated users | Users with at least one relevant held-out item (seed 2026: 277 of 280 test users) |
| List length | K = 10 |
| Uncertainty | 95 % user-bootstrap intervals, 10,000 resamples; paired comparisons use the same users and items |
| What is measured | Rankings **before** the live context filters, so algorithms are compared on taste alone |

Eight methods are compared on identical data:

| Method | What it is |
|---|---|
| Random | Random order; the floor |
| Popularity | Bayesian-average rating |
| Content-based | TF-IDF taste vector, cosine similarity |
| Item-based CF | Adjusted-cosine item neighbours; falls back to popularity when an item has no rated neighbours |
| Matrix factorisation | Biased Funk SVD; a comparison model only, not used in the app |
| Hybrid (global baseline) | The **previous** hybrid: one collaborative weight (30 %) wherever a CF prediction exists |
| **Hybrid (FreeHour)** | The **v4.2.0** hybrid: a collaborative weight computed separately for each candidate |
| Hybrid + diversity | FreeHour followed by MMR re-ranking with diversity weight 0.2 |

**How to read the metrics.** *Precision@10* is the share of the ten recommendations that were relevant held-out
items. *Recall@10* is the share of a user's relevant held-out items that appear in the ten. *nDCG@10* also rewards
putting them near the top. *Hit rate@10* is the share of users with at least one hit. *Coverage* is the fraction of
the 180 activities that appear in at least one user's top ten. *Diversity* is the mean pairwise content
dissimilarity within a list. *Novelty* is the mean self-information of recommended items, where higher means less
popular. Absolute precision is low for every method because each user has only a few relevant held-out items among
roughly 150 unseen activities. The comparison **between** methods is what matters.

---

## 2. Headline results over three seeds

Equal-weight means over seeds 2026, 2027 and 2028 (`seed_summary` in `metrics.json`). The same values are in the
`README.md` evaluation table.

| Algorithm | Precision@10 | nDCG@10 | Coverage | Diversity |
|---|---:|---:|---:|---:|
| Random | 0.0280 | 0.0498 | 1.0000 | 0.9236 |
| Popularity | 0.0491 | 0.0876 | 0.0963 | 0.9215 |
| Content-based | 0.0764 | 0.1399 | 0.9907 | 0.8313 |
| Item-based CF | 0.0524 | 0.0893 | 1.0000 | 0.9083 |
| Matrix factorisation | 0.0589 | 0.1085 | 0.7944 | 0.9072 |
| Hybrid (global baseline) | 0.0813 | 0.1495 | 0.9722 | 0.8376 |
| **Hybrid (FreeHour)** | **0.0827** | **0.1503** | 0.9852 | 0.8313 |
| Hybrid + diversity | 0.0809 | 0.1481 | 0.9852 | 0.8395 |
| *FreeHour minus global baseline* | *+0.0014* | *+0.0008* | *+0.0130* | *−0.0064* |

What this shows:

- **Every hybrid beats every single method** on precision and nDCG. Content-based filtering is the strongest single
  signal, which is expected because the simulated ratings are generated from tag preferences (see
  [section 12](#12-what-the-results-do-not-show)).
- **Popularity** recommends almost the same ten activities to everyone. Its coverage is only 9.6 % of the catalogue.
- **FreeHour versus the previous hybrid.** Precision@10 rose on seeds 2026 and 2027 and fell slightly on 2028. The
  paired 95 % intervals include zero on all three seeds, so the ranking accuracy is best described as **equal**,
  not better. The clear gains are elsewhere: coverage is higher, and every card can explain its collaborative weight.

Paired differences, FreeHour minus global baseline, with 95 % intervals:

| Seed | Precision@10 | nDCG@10 | Coverage | Diversity |
|---|---|---|---|---|
| 2026 | +0.0007 [−0.0043, +0.0058] | +0.0048 [−0.0049, +0.0151] | +0.0278 [+0.0167, +0.0444] | −0.0062 [−0.0083, −0.0041] |
| 2027 | +0.0038 [−0.0023, +0.0098] | +0.0016 [−0.0077, +0.0107] | +0.0111 [0.0000, +0.0333] | −0.0070 [−0.0091, −0.0049] |
| 2028 | −0.0004 [−0.0056, +0.0048] | −0.0039 [−0.0136, +0.0058] | 0.0000 [−0.0056, +0.0278] | −0.0059 [−0.0080, −0.0039] |

---

## 3. Seed 2026 in detail

![Four bar charts for seed 2026: Precision@10, nDCG@10, catalogue coverage and intra-list diversity for the eight methods](../evaluation/results/run-410da0ba27ef49409717a1cf3c01797b/algorithms.png)

*Ranking comparison on seed 2026 (277 evaluated users). The black whiskers are 95 % user-bootstrap intervals. The
top row shows accuracy: the three hybrids (purple, pink, orange) and content-based (blue) form the leading group,
and their intervals overlap. The bottom row shows breadth: popularity's coverage bar is almost empty, while the
hybrids keep coverage close to 1 at the cost of slightly lower diversity than random or CF.*

The same seed with all seven metrics, as the Insights page shows it (★ marks the best value in each column):

| Algorithm | Precision@10 | Recall@10 | nDCG@10 | Hit rate@10 | Coverage | Diversity | Novelty |
|---|---:|---:|---:|---:|---:|---:|---:|
| Random | 0.024 | 0.060 | 0.041 | 0.209 | ★ 1.000 | ★ 0.924 | 7.794 |
| Popularity | 0.040 | 0.111 | 0.070 | 0.347 | 0.100 | 0.916 | 7.596 |
| Content-based | 0.066 | 0.185 | 0.126 | 0.491 | 0.994 | 0.831 | ★ 7.827 |
| Item-based CF | 0.046 | 0.115 | 0.078 | 0.357 | ★ 1.000 | 0.908 | 7.649 |
| Matrix factorisation | 0.051 | 0.137 | 0.093 | 0.422 | 0.789 | 0.909 | 7.655 |
| Hybrid (global baseline) | 0.070 | 0.193 | 0.131 | 0.509 | 0.967 | 0.836 | 7.765 |
| **Hybrid (FreeHour)** | ★ 0.071 | ★ 0.203 | ★ 0.136 | ★ 0.523 | 0.994 | 0.830 | 7.749 |
| Hybrid + diversity | 0.069 | 0.197 | 0.132 | 0.513 | 0.994 | 0.839 | 7.741 |

On seed 2026, more than half of the evaluated users (52.3 %) find at least one activity they rated 4-5★ among
FreeHour's top ten. Against content-based alone, the hybrid's advantage on this seed is significant: Precision@10
+0.0054 [+0.0025, +0.0087] and nDCG@10 +0.0101 [+0.0054, +0.0152].

![Screenshot of the Insights page showing the same table and the chart thumbnails](images/screens/18-insights-evaluation.jpg)

*The Insights page renders the same table from `metrics.json`, so a marker can check the published numbers inside
the running app.*

---

## 4. How much does collaborative filtering contribute?

The v4.2.0 change is about **how much the collaborative score is trusted**. The previous hybrid gave CF a 30 %
share wherever a prediction existed. FreeHour computes, for each candidate *i*:

```
alpha_i = 0.30 × n/(n + 8) × strength_i × coverage_i
```

Here `n` is the number of activities the user has rated or reacted to, `strength_i` is the mean similarity of the
user's activities that are neighbours of *i* with similarity ≥ 0.15, and `coverage_i` is the fraction of the `n`
activities that are such neighbours.

Weight given to CF inside the content/CF blend, over every evaluated user and unseen item:

| Seed | User-item pairs | Pairs with CF weight > 0 | Mean CF weight, FreeHour | Mean of positive weights | Mean CF weight, previous rule |
|---|---:|---:|---:|---:|---:|
| 2026 | 43,620 | 41,373 (94.85 %) | **0.0075** (0.75 %) | 0.0080 | **0.2942** (29.42 %) |
| 2027 | 41,359 | 39,069 (94.46 %) | **0.0078** (0.78 %) | 0.0083 | **0.2950** (29.50 %) |
| 2028 | 42,136 | 40,498 (96.11 %) | **0.0082** (0.82 %) | 0.0086 | **0.2952** (29.52 %) |

**Reading the table.** CF still contributes to about 95 % of candidates, but with a mean weight of about 0.8 %
instead of about 29.5 %. The shrinkage `n/(n + 8)`, the 30-neighbour limit and the 0.15 similarity threshold leave
most candidates with low coverage or modest strength. The live score therefore relies much more on content.

Ranking accuracy stayed level (section 2), so the earlier 29.5 % share was not buying accuracy. Lowering it makes
the system more honest about how little it knows from simulated peers. Each card shows its own share in "Why this?";
the demo account example in `PRODUCT_TOUR.md` works through one: 1.08 % from 2 of 12 neighbours.

---

## 5. Cold start: new users

![Precision@10 against the number of visible ratings for isolated new users, five methods, with error bars](../evaluation/results/run-410da0ba27ef49409717a1cf3c01797b/cold_start.png)

*150 isolated new users (149 evaluated) are added on top of 150 background users with 3,224 ratings. Each new user
starts with five onboarding tags and reveals 0, 1, 3, 5, 10 or 20 ratings. The whiskers are pointwise 95 % intervals.*

| Visible ratings | Popularity | Content-based | Item-based CF | Hybrid (global baseline) | Hybrid (FreeHour) |
|---:|---:|---:|---:|---:|---:|
| 0 | 0.0490 | 0.0503 | 0.0490 | 0.0544 | 0.0544 |
| 1 | 0.0490 | 0.0537 | 0.0430 | 0.0550 | 0.0544 |
| 3 | 0.0503 | 0.0544 | 0.0369 | 0.0510 | 0.0530 |
| 5 | 0.0517 | 0.0523 | 0.0315 | 0.0503 | 0.0544 |
| 10 | 0.0517 | 0.0544 | 0.0262 | 0.0591 | 0.0530 |
| 20 | 0.0564 | 0.0604 | 0.0456 | 0.0631 | 0.0644 |

What this shows:

- **Pure item-based CF gets worse** as a new user reveals their first 1-10 ratings (0.049 → 0.026). A handful of
  ratings produces noisy neighbour predictions. This is the classic cold-start problem and the reason FreeHour
  does not trust CF early.
- **The hybrids do not show that dip.** At every step they stay within about 0.006 of content-based and
  popularity, and all their intervals overlap, because the content signal carries new users. With 0 visible ratings
  the two hybrids are identical: there is no rating history, so neither uses CF.
- The two hybrids differ by less than their error bars at every point. At 20 visible ratings FreeHour has the highest
  value (0.0644).

---

## 6. Diversity versus precision

![Precision@10 against mean intra-list diversity for MMR diversity weights 0.0 to 0.6](../evaluation/results/run-410da0ba27ef49409717a1cf3c01797b/diversity_tradeoff.png)

*Each point is the FreeHour hybrid re-ranked with Maximal Marginal Relevance at diversity weight `d`, on seed 2026.
Moving right means more varied lists. Moving down means fewer held-out hits.*

| Diversity weight `d` | Precision@10 | nDCG@10 | Diversity | Coverage |
|---:|---:|---:|---:|---:|
| 0.0 | 0.0711 | 0.1356 | 0.8296 | 0.9944 |
| 0.1 | 0.0700 | 0.1341 | 0.8335 | 1.0000 |
| **0.2** | **0.0686** | **0.1323** | **0.8390** | 0.9944 |
| 0.3 | 0.0664 | 0.1278 | 0.8440 | 0.9944 |
| 0.4 | 0.0635 | 0.1230 | 0.8530 | 1.0000 |
| 0.5 | 0.0643 | 0.1238 | 0.8653 | 1.0000 |
| 0.6 | 0.0614 | 0.1209 | 0.8843 | 1.0000 |

Variety costs a little accuracy, about 0.0016 Precision@10 for each 0.1 of diversity weight, and the intervals
overlap throughout. The "Hybrid + diversity" row uses `d = 0.2`. In the app, the **Familiar ↔ Surprise me** slider
lets each student choose their own point on this curve, from λ = 1.0 (familiar) down to λ = 0.4 (surprise).

---

## 7. Choosing the collaborative cap

The 0.30 in the weight formula is a cap: the most CF can ever contribute. It was checked on a separate
**validation seed (99)**, never used in the main comparison:

| Cap | 0.0 | 0.1 | 0.2 | **0.3 (deployed)** | 0.5 | 0.7 |
|---|---:|---:|---:|---:|---:|---:|
| Precision@10 | 0.0863 | 0.0867 | 0.0871 | 0.0871 | 0.0871 | 0.0871 |
| nDCG@10 | 0.1573 | 0.1578 | 0.1581 | 0.1576 | 0.1577 | 0.1586 |

All six caps are within 0.0013 nDCG of each other, because the confidence terms already keep the effective weight
small. The best validation score was at 0.7, but the differences are far smaller than the bootstrap intervals
(about ±0.02). The team therefore **kept the pre-specified 0.30**. The cap and the 0.15 similarity threshold were
fixed before the comparison, as `README.md` and the protocol record.

---

## 8. The dataset behind the evaluation

![Left: activities per category for the 180-activity catalogue. Right: distribution of the 8,505 simulated ratings by star](../evaluation/results/run-410da0ba27ef49409717a1cf3c01797b/dataset.png)

*Left: the catalogue is balanced across the ten categories (14-20 activities each). Right: the simulated ratings for
seed 2026 (8,505 ratings, density 15.75 %, mean 3.47★) lean towards 4 and 5 stars. The live Insights page shows
8,518 ratings because it also counts the demo account's and registered users' ratings.*

The catalogue is checked by `python -m freehour.catalogue`, and its provenance is described in
[`DATASHEET.md`](DATASHEET.md).

---

## 9. Rating-prediction error

RMSE on held-out ratings (lower is better). This measures predicting star values, which the app does not show, so it
is a secondary check on the collaborative models:

| Seed | Global mean | Item mean | Item-based CF | Matrix factorisation |
|---|---:|---:|---:|---:|
| 2026 | 1.2211 | 1.1181 | 1.1704 | 1.1327 |
| 2027 | 1.2374 | 1.1219 | 1.1610 | 1.0826 |
| 2028 | 1.2385 | 1.1292 | 1.1628 | 1.0953 |

Matrix factorisation predicts stars best on two of three seeds, but it ranks worse than every hybrid (section 2) and
cannot explain itself. That is why it stays a comparison model.

---

## 10. Response time

The non-functional target is **under 200 ms per recommendation**. Two measurements exist.

**Published `evaluation/results/benchmark.json`** (recorded 2026-11-20 on macOS arm64, Python 3.12.13):

| In-process (Flask test client) | Requests | Median ms | p95 ms | Max ms |
|---|---:|---:|---:|---:|
| Recommendation request | 300 | 3.22 | 4.54 | 60.71 |
| Rating write | 60 | 1.64 | 1.87 | 2.34 |
| First recommendation after a rating (model refit) | 60 | 18.12 | 20.03 | 20.68 |

| HTTP load test, local server | Duration | Requests | Errors | Throughput | Median ms | p95 ms | Max ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| 20 concurrent clients, no think time | 30.05 s | 6,512 | 0 | 216.7 /s | 91.33 | 115.50 | 195.93 |

This file predates the final 4.2.0 code: 15 of its 18 recorded source hashes match. The team therefore **re-ran** the
in-process benchmark on the release commit:

![PowerShell output of python -m evaluation.benchmark on 4.2.0: recommendation median 12.16 ms, p95 17.26 ms, 0 errors](images/testing/benchmark-rerun.png)

*Re-run on 27 November 2026 on Windows 11 with Python 3.13.7 (Flask 3.1.3, NumPy 2.4.4, scikit-learn 1.8.0):
recommendation median **12.16 ms**, p95 17.26 ms; rating write median 18.2 ms; first read after a rating (model
refit) median 68.89 ms, p95 88.95 ms; 0 errors.*

Both measurements are well under the 200 ms target, even the refit after a rating and the 20-client HTTP load. The two
runs used different machines, operating systems and Python versions, so their numbers should not be compared
directly. The team's retrospective lists one lesson here: the benchmark was re-run only at the end, and a fresh
`benchmark.json` should be committed with each release (see [`PROJECT_PROCESS.md`](PROJECT_PROCESS.md)).

---

## 11. Repository checks

![PowerShell output: the catalogue check reports 0 problems and evaluate --verify reports passed: true](images/testing/catalogue-and-verify.png)

*Two checks a marker can run in a few seconds. `python -m freehour.catalogue` validated 180 activities, 10
categories and 61 tags with 0 problems and no unused tags. `python -m evaluation.evaluate --verify` re-checked the
published run without recomputing it: 24 catalogue-coverage checks, 12 paired estimates, 27,408 saved ranking lists
and 144 mean values, with source and artifact hashes matching. The screenshot is from `732f64b`; the same command on
this branch reports the same counts and `"passed": true`.*

`--verify` proves that the published numbers come from the published code and data. If anyone edits
`metrics.json`, a ranking list or a hashed source file without re-running the evaluation, the audit fails.

---

## 12. What the results do not show

- **The users are simulated.** Ratings and onboarding tags come from the same generator, which favours
  content-based methods. The comparison is fair between methods but says little about real students. A pilot with
  real ratings is the first **Must** item in the backlog.
- **No live context.** The offline lists are ranked before the situation filters, MMR and exploration that students
  see. Context rules are tested in `tests/test_recommender.py` instead.
- **Small differences.** The FreeHour and previous-hybrid accuracy figures differ by less than their intervals. The
  argument for v4.2.0 is transparency and coverage at equal accuracy, not higher accuracy.
- **One machine per benchmark.** Response times depend on hardware. Both runs meet the target with a wide margin,
  but they are not a capacity plan for public hosting.
