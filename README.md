# FreeHour - "What should I do?"

FreeHour is a context-aware, explainable recommender for free time. A student tells it **how long they have, their
budget, who they are with, their energy and the weather**, and FreeHour recommends up to six things to do around Wuhan,
explaining every pick. It was built for Thematic Project 1CWK100 (Group 8, brief "What Should I Do?").

| | |
|---|---|
| Domain | 180 leisure activities around Wuhan in 10 categories, described with 61 interest tags |
| Algorithm | Confidence-weighted hybrid using content-based TF-IDF, item-based collaborative filtering and popularity, with context filtering, MMR diversity and natural-language explanations |
| Stack | Python 3.10+, Flask, SQLite, NumPy, scikit-learn; vanilla HTML/CSS/JavaScript (no build step) |
| Verification | Automated application tests, a same-split comparison against the previous hybrid and other baselines over three simulated datasets, and separate local latency and HTTP load measurements |
| Privacy | Personalisation choice during onboarding, personalisation on/off switch, editable interest tags, data export, account deletion |

![Discover page: the situation panel on the left and six explained recommendation cards on the right](docs/images/screens/06-discover-recommendations.jpg)

*Discover: describe your situation on the left and get up to six ideas, each with a match score, reasons and a
"Why this?" breakdown. More screens are in [`docs/PRODUCT_TOUR.md`](docs/PRODUCT_TOUR.md).*

## Quick start

This 4.2.0 review build runs locally. Python 3.12 supports the complete workflow. Python 3.10 supports the app, tests and numerical evaluation. Regenerating PNG charts requires Python 3.11 or later.

On Windows, extract the entire ZIP into a writable folder and double-click `双击启动FreeHour.bat`. The launcher creates a local virtual environment and installs the pinned dependencies on first use. On macOS or Linux, run these commands from the directory containing `run.py`:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python run.py
```

Open http://127.0.0.1:5000 or use `python run.py --port 5050` if the default port is busy. Use the demo button for the shared sample account (`demo` / `freehour-demo`) or register a private account. First startup creates `instance/freehour.db`, imports the catalogue and generates 300 simulated users. The ZIP contains no runtime database.

A FreeHour v4 database can be reused. To preserve earlier databases, use the original application to export their data and start this version in a separate folder. Stop every server using the database and take a private backup before using `python run.py --reset`. Reset replaces the current database, including all personal accounts and ratings.

```bash
python -m pytest -q
python -m freehour.catalogue
python -m evaluation.evaluate
python -m evaluation.benchmark
```

## Features

- **Onboarding** with explicit consent, interest tags, three soft preferences and optional quick ratings.
- **Discover**: context controls (time, budget, company, energy, weather, time of day, low-carbon, less screen time,
  step-free only, "surprise me"), up to six recommendations with a match score, reasons and a "Why this?" score breakdown.
- **Feedback loop**: like, save, "not for me" (with undo) and "done it" star ratings. Interest weights are derived from the current reactions and user ratings over the selected tag baselines, so undo and rating removal restore the corresponding contribution.
- **Explore** all 180 activities with search, category filter and sorting.
- **Profile**: personalisation switch, interest-tag manager (tags learnt from feedback are labelled), saved items,
  ratings, hidden items, JSON data export and permanent account deletion.
- **How it works** (algorithm transparency) and **Insights** (dataset statistics and evaluation results).

## How the recommender works

```
n = number of distinct known activities with a rating or reaction
valid neighbours for item i = rated activities with retained ItemCF similarity >= 0.15
alpha[i] = 0.30 * n/(n+8) * mean_valid_similarity[i] * coverage[i]
coverage[i] = number of valid neighbours for i / n if n > 0, else 0
taste[i] = (1 - alpha[i]) * content[i] + alpha[i] * CF[i]
relevance[i] = 0.90 * taste[i] + 0.10 * popularity[i]
```

An item with no valid neighbours, a user with no feedback, or an unavailable CF prediction uses the content score for the taste term. The application next applies context fit and diversity re-ranking. The weight estimates how much to trust the collaborative component for this candidate. It is a heuristic coefficient for combining the two scores.

1. **Context pre-filter** (`recommender/context.py`): budget, weather safety, season and accessibility are hard rules.
   Time of day, duration, company and indoor/outdoor are relaxed one at a time if fewer than six activities fit,
   and the user is told what was relaxed.
2. **Content-based filtering** (`content.py`, `features.py`): activities are TF-IDF vectors of their tags, category and
   description plus one-hot practical attributes; the user vector combines interest tags, rated items and preferences.
3. **Item-based collaborative filtering** (`collaborative.py`): adjusted-cosine similarities over co-rated users, with
   significance shrinkage and the 30 nearest neighbours per activity (Sarwar et al., 2001).
4. **Candidate-specific confidence** (`hybrid.py`) combines the feedback count with the coverage and strength of retained ItemCF neighbours. For example, with 10 rated activities and two useful links of 0.60 and 0.30, the CF weight is 1.5%. The previous hybrid assigned 30% wherever a CF prediction existed.
5. **Diversity**: Maximal Marginal Relevance; the "surprise me" slider sets the trade-off, and at high settings one card can be
   an exploration pick from the user's least-explored category.
6. **Explanations**: matching interests, the liked activity that drove a collaborative prediction, aggregate rating (including simulated ratings) and
   context reasons, plus a per-component score breakdown.

A biased matrix-factorisation model (Funk SVD) is implemented as a comparison model for the evaluation. The maths of every step is in `docs/ALGORITHM.md`.

## Evaluation (persona-based simulated users, see `evaluation/PROTOCOL.md`)

The review build includes a fresh evaluation. The top-level report identifies the immutable run directory that holds its raw lists, split manifests and figures. Reproduce its consistency checks with `python -m evaluation.evaluate --verify`. `evaluation/results/metrics.json` records the environment, source and data hashes, per-seed comparisons and uncertainty estimates. The experiment measures rankings on simulated ratings with no live context filters.

Each of the three fixed seeds (2026, 2027 and 2028) generates 300 users. Hold out about a quarter of each eligible user's ratings and count ratings of four or five stars as relevant. The table gives equal-weight means across the seeds. Each comparison uses the same users, held-out items and candidate set. Both hybrid rows are measured before context or diversity re-ranking. Coverage is the fraction of the catalogue present in at least one evaluated top-ten list. Diversity is the mean pairwise content dissimilarity within those lists.

| Algorithm | Precision@10 | nDCG@10 | Coverage | Diversity |
|---|---:|---:|---:|---:|
| Random | 0.0280 | 0.0498 | 1.0000 | 0.9236 |
| Popularity | 0.0491 | 0.0876 | 0.0963 | 0.9215 |
| Content-based | 0.0764 | 0.1399 | 0.9907 | 0.8313 |
| Item-based CF | 0.0524 | 0.0893 | 1.0000 | 0.9083 |
| Matrix factorisation | 0.0589 | 0.1085 | 0.7944 | 0.9072 |
| Previous hybrid (one weight per user) | 0.0813 | 0.1495 | 0.9722 | 0.8376 |
| **FreeHour (candidate-specific confidence)** | 0.0827 | 0.1503 | 0.9852 | 0.8313 |
| FreeHour + diversity re-ranking | 0.0809 | 0.1481 | 0.9852 | 0.8395 |
| **New minus previous** | +0.0014 | +0.0008 | +0.0130 | -0.0064 |

The tuned hybrid uses co-liked activities to personalise the 10% popularity term. Against the global baseline, Precision@10 rose on seeds 2026 and 2027 and fell slightly on seed 2028. The paired 95% intervals include zero on all three seeds. Compared with the earlier confidence-weighted model, mean Precision@10 increased from 0.0797 and coverage moved from 0.9870 to 0.9852.

Across all evaluated user–unseen-item pairs, the old rule gave CF an average 29.48% share of the content/CF blend. The new rule gave it 0.79%. The shrinkage, neighbour limit and inclusive similarity threshold leave many candidates with low coverage or modest strength. This makes the live score rely much more on content, and each card now explains that choice. The similarity threshold and blend coefficient were specified before this comparison. The synthetic feedback and quiz tags share the generator's preferences, so testing with real interactions remains important.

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
docs/               algorithm, data provenance, security and release checks
tests/              pytest suites and browser_smoke.cjs (optional Playwright regression)
```

## How to check the demo against the team’s product goals

| Product goal | What to do | Visible evidence |
|---|---|---|
| Find a feasible activity in Wuhan | In Discover set 60 minutes, zero budget and rain, then request ideas. | Every result fits the selected budget and the catalogue’s weather rule. The page reports any relaxed soft constraint and can show an empty list. |
| Explain the recommendation | Open the explanation on a recommendation card. | Inspect the actual CF weight alongside the neighbour count, coverage and similarity for that activity. The match percentage is a ranking score before diversity reordering. |
| Let a student correct their profile | With a personal account, save or rate an activity. Review Profile and undo the change. | The displayed state and exported JSON reflect the current choice. Turning personalisation off changes the ranking mode. |
| Evaluate and hand over the product | Open Insights and inspect the published results with the verification command above. | Separate simulated data from registered-account counts and use the seed, sample size and uncertainty alongside the reported metrics. |

The course specification asks for a team demonstration and individual reflection. The table links FreeHour’s implemented product goals to observable checks. Use the assigned project brief, the original requirements analysis and dated team records to establish which goals were required and who delivered them.

## REST API (JSON; state-changing requests need the header `X-FreeHour: 1`)

| Method and path | Purpose |
|---|---|
| `POST /api/register`, `/api/login`, `/api/demo`, `/api/logout` | Accounts and sessions (HttpOnly cookie) |
| `GET /api/me`, `GET /api/meta` | Current user, tag groups, categories and onboarding activities |
| `POST /api/onboarding` | Consent, interest tags, preferences, quick ratings |
| `GET /api/activities`, `GET /api/activities/<id>` | Catalogue with the user's state and community rating |
| `POST /api/recommendations` | `{context, exclude}` -> up to six explained recommendations |
| `POST /api/feedback` | like / unlike / dislike / undislike / save / unsave |
| `POST /api/ratings`, `DELETE /api/ratings/<id>` | Star ratings |
| `GET /api/profile`, `PUT /api/profile/tags`, `DELETE /api/profile/tags/<tag>`, `PUT /api/profile/settings` | Profile and privacy controls |
| `GET /api/profile/export`, `DELETE /api/profile` | Data portability and erasure |
| `GET /api/insights` | Dataset statistics and evaluation results |

The browser sends `X-FreeHour-Account` on signed-in requests to bind the action to the account displayed in the tab. A mismatched session returns HTTP 409 and the page refreshes its account state.

## Security and privacy

The API uses parameterised SQL, salted PBKDF2-HMAC-SHA256 password hashes, hashed session tokens, HttpOnly and SameSite=Lax session cookies, login throttling and a custom header for state-changing requests. The interface inserts user-facing data as text. Users can decline personalisation, export their profile and delete their personal account. The shared demo is visible to other demo users. Optional video scenes contact a third-party CDN when selected. See `docs/SECURITY_TEST_PLAN.md` for controls and outstanding operational work. The supplied server binds to the loopback interface for local use.

## Versions

| Version | Sprint | What changed |
|---|---|---|
| v1.0 | Sprint 3 | MVP: accounts, onboarding, context-aware hybrid recommendations with explanations, feedback, privacy controls |
| v2.0 | Sprint 4 | Hardening: input validation, strict catalogue import, personalisation-off fix, 125 tests, three-seed evaluation |
| v3.0 | Release | Interface refresh (teal and amber palette after Active Theory, calmer MotionSites default scene, eased motion) |
| v4.0 | Final release | Reversible feedback (undo restores the profile exactly), database version gate, 155 tests |
| v4.1 | Local review build | Account and feedback consistency, recommendation correctness, browser and packaging fixes |
| v4.1.1 | Maintenance review | Recoverable errors, atomic evidence updates, safer data handling and repeatable browser checks |
| v4.2.0 | Recommendation update | Candidate-specific CF confidence and a head-to-head comparison with the previous hybrid |

See `CHANGELOG.md` for details.

## Documentation

| Document | What it covers |
|---|---|
| `docs/USER_GUIDE.md` | How to use every screen |
| `docs/PRODUCT_TOUR.md` | Annotated screenshots of every screen, including the collaborative-filtering evidence |
| `docs/EVALUATION_RESULTS.md` | The published evaluation, cold-start, diversity and benchmark results explained chart by chart |
| `docs/PROJECT_PROCESS.md` | Brief, personas, MoSCoW user stories, traceability, pull-request history, lessons and backlog |
| `docs/ARCHITECTURE.md` | Components, start-up, request flow, data model and tuning constants |
| `docs/API.md` | REST API reference with request and response examples |
| `docs/ALGORITHM.md` | The ranking formulas |
| `docs/TESTING.md` | Test suite, quality gates, CI, browser regression, evaluation and benchmark |
| `docs/DATASHEET.md` | The activity dataset and simulated ratings |
| `docs/SECURITY_TEST_PLAN.md`, `docs/RELEASE_CHECKLIST.md` | Security tests and release steps |
| `docs/zh-CN/README.md` | 中文快速上手说明 (Chinese quick-start guide) |

## Team

| Member | Responsibility |
|---|---|
| Hongkai Zeng | Team leader and Scrum Master; REST API, authentication, context engine, hybrid ranking, CI |
| Qing Haoxiang | Quality and evaluation lead; tests, evaluation protocol, security test plan, benchmark, release manager |
| Zhang Yinghe | Data and database lead; catalogue, validator, schema, version gate, simulated users, content features, survey analysis, datasheet |
| Yang Xinyi | UX/UI and front end; v3.0 interface refresh |
| Zhao Xuan | Ethics and privacy; privacy views, README, handover guide, credits; demonstration video |
| Wang Zijun | Item-based collaborative filtering and the matrix-factorisation comparison model |

See `CONTRIBUTING.md` for the team workflow, `docs/RELEASE_NOTES_v4.2.0.md` for the final release summary,
`HANDOVER.md` to continue the project and `CREDITS.md` for third-party material.
