# FreeHour - "What should I do?"

FreeHour is a context-aware, explainable recommender for free time. A student tells it **how long they have, their
budget, who they are with, their energy and the weather**, and FreeHour recommends six things to do around Wuhan,
explaining every pick. It was built for Thematic Project 1CWK100 (Group 8, brief "What Should I Do?").

| | |
|---|---|
| Domain | 180 leisure activities around Wuhan in 10 categories, described with 61 interest tags |
| Algorithm | Adaptive hybrid: content-based TF-IDF + item-based collaborative filtering + popularity, with context filtering, MMR diversity and natural-language explanations |
| Stack | Python 3.10+, Flask, SQLite, NumPy, scikit-learn; vanilla HTML/CSS/JavaScript (no build step) |
| Quality | 155 automated tests (pytest, GitHub Actions); offline evaluation of 7 algorithms over three seeds; median 3.66 ms per recommendation; 6,254 requests from 20 concurrent clients with 0 errors |
| Privacy | Consent at sign-up, personalisation on/off switch, editable interest tags, data export, account deletion |

## Quick start

```bash
pip install -r requirements.txt
python run.py            # http://127.0.0.1:5000   (add --reset to rebuild the database)
```

Sign in with the **demo account** (`demo` / `freehour-demo`) or create your own. The first run creates
`instance/freehour.db`, loads the catalogue and generates 300 simulated users (about one second).

v4 databases carry SQLite `user_version = 4`. A database created by an older version is refused before anything is written, because v3 stored feedback-adjusted weights that v4 would count twice; export it with the version that created it, then start v4 with `python run.py --reset`.

```bash
python -m pytest -q                 # 155 tests
python -m freehour.catalogue        # validate the activity dataset
python -m evaluation.evaluate       # offline evaluation -> evaluation/results/
python -m evaluation.benchmark      # response times -> evaluation/results/benchmark.json
```

## Features

- **Onboarding** with explicit consent, interest tags, three soft preferences and optional quick ratings.
- **Discover**: context controls (time, budget, company, energy, weather, time of day, low-carbon, less screen time,
  step-free only, "surprise me"), six recommendations with a match score, reasons and a "Why this?" score breakdown.
- **Feedback loop**: like, save, "not for me" (with undo) and "done it" star ratings. Interest weights are derived from the current reactions and user ratings over the selected tag baselines, so undo and rating removal restore the corresponding contribution.
- **Explore** all 180 activities with search, category filter and sorting.
- **Profile**: personalisation switch, interest-tag manager (tags learnt from feedback are labelled), saved items,
  ratings, hidden items, JSON data export and permanent account deletion.
- **How it works** (algorithm transparency) and **Insights** (dataset statistics and evaluation results).

## How the recommender works

```
context pre-filter  ->  relevance = 0.9 [a CF + (1-a) CB] + 0.1 POP  ->  x (0.75 + 0.25 context fit)  ->  MMR  ->  explanations
                         a = min(0.3, n / (n + 8)),  n = number of ratings and reactions
```

1. **Context pre-filter** (`recommender/context.py`): budget, weather safety, season and accessibility are hard rules.
   Time of day, duration, company and indoor/outdoor are relaxed one at a time if fewer than six activities fit,
   and the user is told what was relaxed.
2. **Content-based filtering** (`content.py`, `features.py`): activities are TF-IDF vectors of their tags, category and
   description plus one-hot practical attributes; the user vector combines interest tags, rated items and preferences.
3. **Item-based collaborative filtering** (`collaborative.py`): adjusted-cosine similarities over co-rated users, with
   significance shrinkage and the 30 nearest neighbours per activity (Sarwar et al., 2001).
4. **Adaptive hybrid** (`hybrid.py`): new users rely on content; the collaborative weight grows with every rating, capped
   at 0.3 (tuned on a validation dataset).
5. **Diversity**: Maximal Marginal Relevance; the "surprise me" slider sets the trade-off, and at high settings one card is
   an exploration pick from the user's least-explored category.
6. **Explanations**: matching interests, the liked activity that drove a collaborative prediction, community rating and
   context reasons, plus a per-component score breakdown.

A biased matrix-factorisation model (Funk SVD) is implemented as a comparison model for the evaluation. The maths of every step is in `docs/ALGORITHM.md`.

## Evaluation (persona-based simulated users, see `evaluation/PROTOCOL.md`)

The recommender and evaluation code are unchanged since v3.0, so these results describe the released engine; the v4.0 feedback change has its own tests (`docs/VERIFICATION_4.json`).

Three fixed data seeds (2026, 2027, 2028), 300 simulated users each; about a quarter of each test user's ratings held
out; relevant = held-out rating >= 4; K = 10. The collaborative-filtering cap was chosen on a separate validation seed
(99) before the test seeds were run. Columns 2-4 are the mean and range over the three seeds; recall, hit rate and
coverage are from seed 2026 (277 evaluated users).

| Algorithm | P@10 (mean) | P@10 (range) | nDCG@10 (mean) | Recall@10 | Hit rate@10 | Coverage |
|---|---|---|---|---|---|---|
| Random | 0.028 | 0.024-0.031 | 0.050 | 0.060 | 0.209 | 1.000 |
| Popularity | 0.049 | 0.040-0.056 | 0.088 | 0.111 | 0.347 | 0.100 |
| Content-based | 0.076 | 0.066-0.089 | 0.140 | 0.185 | 0.491 | 0.994 |
| Item-based CF | 0.052 | 0.044-0.058 | 0.089 | 0.113 | 0.350 | 1.000 |
| Matrix factorisation | 0.059 | 0.051-0.064 | 0.108 | 0.137 | 0.422 | 0.789 |
| **Hybrid (FreeHour)** | 0.081 | 0.070-0.096 | 0.149 | 0.191 | 0.509 | 0.967 |
| Hybrid + diversity | 0.080 | 0.068-0.093 | 0.146 | 0.193 | 0.495 | 0.978 |

The hybrid has the highest mean precision and nDCG, about 2.9
times random. Its margin over content-based filtering is small: on seed 2026 the paired difference is
+0.0043 P@10 with a 95% bootstrap interval of -0.0011 to +0.0097. For isolated new users
the hybrid moves from 0.054 (interest tags only) to 0.064 after
20 ratings, and item-based CF from 0.026 to 0.048. A diversity weight of
0.2 costs 0.002 precision.
The simulated ratings come from tag preferences, which favours content-based methods; a pilot with real students is
the first item in `HANDOVER.md`.

## Project structure

```
freehour/
  app.py            Flask app factory and REST API
  auth.py           PBKDF2 password hashing, hashed session tokens, login throttling
  db.py             SQLite schema, seeding, demo account
  catalogue.py      load + validate the activity CSV against the tag vocabulary
  synthetic.py      persona-based simulated users and ratings
  recommender/      features, content, collaborative, context, hybrid, metrics
  data/             activities.csv (180 rows), tags.json (61 tags, 10 categories)
  static/           index.html, css/ (styles.css, uiverse.css), js/ (app.js, background.js)
evaluation/         evaluate.py, benchmark.py and results/ (metrics.json, benchmark.json, charts)
docs/               ALGORITHM.md, DATASHEET.md, SECURITY_TEST_PLAN.md (OWASP Top 10), RELEASE_CHECKLIST.md
tests/              test_catalogue.py, test_recommender.py, test_api.py, test_evaluation.py, test_feedback.py, test_db_version.py
```

## REST API (JSON; state-changing requests need the header `X-FreeHour: 1`)

| Method and path | Purpose |
|---|---|
| `POST /api/register`, `/api/login`, `/api/demo`, `/api/logout` | Accounts and sessions (HttpOnly cookie) |
| `GET /api/me`, `GET /api/meta` | Current user; tag groups, categories, onboarding activities |
| `POST /api/onboarding` | Consent, interest tags, preferences, quick ratings |
| `GET /api/activities`, `GET /api/activities/<id>` | Catalogue with the user's state and community rating |
| `POST /api/recommendations` | `{context, exclude}` -> six explained recommendations |
| `POST /api/feedback` | like / unlike / dislike / undislike / save / unsave |
| `POST /api/ratings`, `DELETE /api/ratings/<id>` | Star ratings |
| `GET /api/profile`, `PUT /api/profile/tags`, `DELETE /api/profile/tags/<tag>`, `PUT /api/profile/settings` | Profile and privacy controls |
| `GET /api/profile/export`, `DELETE /api/profile` | Data portability and erasure |
| `GET /api/insights` | Dataset statistics and evaluation results |

## Security and privacy

Parameterised SQL only; PBKDF2-HMAC-SHA256 (200,000 iterations, per-user salt); session tokens stored as SHA-256
hashes; HttpOnly SameSite=Lax cookies; custom-header CSRF protection; login throttling; Content-Security-Policy and
other security headers; all page text inserted with `textContent` (no XSS). Data minimisation: no real names,
demographics, contacts or location are collected. See the project report for the legal analysis (UK GDPR, PIPL and
China's Provisions on Algorithmic Recommendation).

## Versions

| Version | Sprint | What changed |
|---|---|---|
| v1.0 | Sprint 3 | MVP: accounts, onboarding, context-aware hybrid recommendations with explanations, feedback, privacy controls |
| v2.0 | Sprint 4 | Hardening: input validation, strict catalogue import, personalisation-off fix, 125 tests, three-seed evaluation |
| v3.0 | Release | Interface refresh (teal and amber palette after Active Theory, calmer MotionSites default scene, eased motion) |
| v4.0 | Final release | Reversible feedback (undo restores the profile exactly), database version gate, 155 tests |

See `CHANGELOG.md` for details.

## Team

| Member | Responsibility |
|---|---|
| Hongkai Zeng | Team leader and Scrum Master; REST API, authentication, context engine, hybrid ranking, CI |
| Qing Haoxiang | Quality and evaluation lead; tests, evaluation protocol, security test plan, benchmark, release manager |
| Zhang Yinghe | Data and database lead; catalogue, validator, schema, version gate, simulated users, content features, survey analysis, datasheet |
| Yang Xinyi | UX/UI and front end; v3.0 interface refresh |
| Zhao Xuan | Ethics and privacy; privacy views, README, handover guide, credits; demonstration video |
| Wang Zijun | Item-based collaborative filtering and the matrix-factorisation comparison model |

See `HANDOVER.md` to continue the project and `CREDITS.md` for third-party material.
