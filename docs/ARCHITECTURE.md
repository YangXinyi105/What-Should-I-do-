# FreeHour architecture overview (v4.2.0)

This document explains how the parts of FreeHour fit together: what runs where, what happens on start-up, how a
request travels through the system and where state is kept. It complements `README.md` (setup and results),
`docs/ALGORITHM.md` (the ranking maths), `HANDOVER.md` (continuing the project) and `CONTRIBUTING.md` (team workflow).

## 1. The big picture

FreeHour is a single local Python process. A threaded Werkzeug server bound to `127.0.0.1` hosts a Flask application
that serves both the static single-page front end and a JSON REST API. The fitted recommender is cached in memory;
SQLite stores everything that must survive a restart.

```
 Browser                                   Python process (python run.py)
 ---------------------------------         -------------------------------------------------------------
 index.html                                Flask app (freehour/app.py, create_app)
 js/app.js        (views, router)  --->      before_request : CSRF header, read snapshot, account-header check
 js/background.js (particles/video)          route handlers : accounts, onboarding, recommendations,
 css/styles.css, css/uiverse.css                              feedback, ratings, profile, insights
                                   <---      after_request  : no-store on /api/, CSP and other security headers
   JSON over HTTP                                 |                          |
   cookie  fh_session (HttpOnly)                  v                          v
   header  X-FreeHour: 1                   Engine (thread-safe cache)  SQLite  instance/freehour.db
   header  X-FreeHour-Account: <id>        FreeHourRecommender         activities, users, user_tags,
                                           snapshot per rating_revision ratings, reactions, sessions,
                                                                       login_failures, rating_revision
```

There is no separate database server and no front-end build step. Python 3.10 or later and the pinned
`requirements.txt` are enough to run the application.

![System architecture: browser single-page app, Flask REST API, recommender package and SQLite on the loopback interface](images/diagrams/system-architecture.png)

*Figure 1. System architecture. Everything inside the dashed box runs on the student's own machine:
`python run.py` binds `127.0.0.1:5000` only. The browser (left) calls the 20 JSON endpoints of `freehour/app.py`
(centre), grouped as accounts, setup, catalogue, recommendation, feedback, profile and privacy, and insights. Every
write must carry `X-FreeHour: 1`. The app asks the recommender package (top right) for scores and keeps all state in
SQLite (right). Along the bottom are the parts that are not on the request path: the optional MotionSites video CDN,
the offline evaluation and benchmark scripts whose `metrics.json` feeds the Insights page, the test suite, and
GitHub Actions.*

## 2. Components

| Component | File(s) | Responsibility |
|---|---|---|
| Launcher | `run.py` | Reserves the port first, optionally rebuilds the database atomically (`--reset`), starts the loopback server, `--open-browser` |
| Windows launchers | `run_app.bat`, `双击启动FreeHour.bat`, `运行测试.bat`, `重置数据并启动.bat` | Create `.venv`, install the pinned requirements, then start the app, run the tests or reset after confirmation |
| Application factory | `freehour/app.py` | Builds the Flask app and the `Engine`, every API route, input validation, transactions, error handlers and security headers |
| Authentication | `freehour/auth.py` | PBKDF2 password hashing, random session tokens stored as hashes, login throttling persisted in SQLite |
| Storage | `freehour/db.py` | Schema, file identification and version gate, first-run seeding, demo account |
| Catalogue | `freehour/catalogue.py`, `freehour/data/` | Loads `activities.csv` and `tags.json`, validates every row, expands shorthands such as `any` and `all` |
| Simulated users | `freehour/synthetic.py` | 300 persona-based users and ratings for collaborative filtering and evaluation |
| Recommender | `freehour/recommender/` | `features`, `content`, `collaborative`, `context`, `hybrid`, `metrics` |
| Front end | `freehour/static/` | One HTML page; `app.js` renders every screen; `background.js` draws the background |
| Evaluation | `evaluation/` | `evaluate.py` (offline comparison and `--verify` audit), `benchmark.py`, `artifacts.py` (atomic publication), `results/` |
| Tests | `tests/` | 220 pytest cases plus `browser_smoke.cjs` (Playwright regression) |

![Repository map: what lives where, and how to run, test and evaluate FreeHour](images/diagrams/repository-map.png)

*Figure 2. Repository map for a team picking up the project. The highlighted rows are the usual starting points:
`README.md` and `HANDOVER.md` explain the project, and `freehour/app.py` and `freehour/recommender/` hold the code.
The right-hand panels give the commands to run, test and evaluate. This snapshot was taken at `732f64b`. Later
changes added `CONTRIBUTING.md`, `pyproject.toml`, `requirements-dev.txt` and most of the documents in `docs/` that
this file links to.*

## 3. What happens on start-up

1. `run.py` binds `127.0.0.1:<port>` with a placeholder `503` responder **before** touching SQLite, so a busy port
   fails cleanly without side effects.
2. With `--reset`, the database is rebuilt in a temporary folder next to it and moved into place with one rename;
   the original stays untouched if anything fails. A reset is refused while `-journal`, `-wal` or `-shm` files exist.
3. `create_app()` calls `db.init_db()`:
   - An existing file is opened **read-only** first. Its `PRAGMA application_id` (`FHR1`), `PRAGMA user_version`
     (4) and core tables are checked; a v3, future or foreign database is refused before any write.
   - Schema and header pragmas are committed in one transaction, so an interrupted seed still leaves a valid v4 file.
   - Under a `BEGIN IMMEDIATE` lock, the first start validates the catalogue, inserts the 180 activities, generates
     300 simulated users and creates the demo account. Parallel first starts seed only once.
4. The `Engine` reads activities and ratings in one snapshot, fits the `FreeHourRecommender` and records the current
   `rating_revision`. It also verifies the demo password hash, so a private account that happens to be called
   `demo` in an older database is never exposed as the shared demo.
5. The real application replaces the placeholder and the URL is printed (and opened with `--open-browser`).

## 4. Life of a request: `POST /api/recommendations`

```
browser --POST {context, exclude}--> prepare_api_request --> login_required --> body() --> Context.from_dict(strict)
        --> validate exclude IDs --> model() snapshot --> profile(uid) --> recommend(profile, ctx, n=6, exclude)
        --> attach the user's state and community stats --> commit or roll back --> security_headers --> JSON
```

1. **Request preparation.** Every `POST`, `PUT` and `DELETE` under `/api/` must carry `X-FreeHour: 1`, otherwise
   `403`. `GET` requests and the recommendation call start a read transaction, so all queries in the request see
   one consistent SQLite snapshot.
2. **Authentication and transaction.** `login_required` resolves the `fh_session` cookie (stored as a SHA-256 hash).
   If the browser sends `X-FreeHour-Account` and it differs from the session's account, the request is refused with
   `409 account_changed`, so a stale tab cannot act on another account. A successful response commits; an error
   response rolls back.
3. **Input validation.** The body must be a JSON object of at most 64 KiB. `Context.from_dict(..., strict=True)`
   rejects unknown choices and non-finite numbers; default season and time of day use Wuhan time (UTC+8).
4. **Model snapshot.** `Engine.snapshot()` compares the database's `rating_revision` (maintained by triggers on the
   `ratings` table) with the cached model. If ratings changed, collaborative and popularity data are refitted
   before the request is answered, so a new rating takes effect on the next read.
5. **Recommendation.** Disliked, excluded and (unless `include_done`) already-rated activities are removed first;
   `context.candidates()` then applies the hard rules and relaxes soft rules only if fewer than six unseen
   activities fit, reporting only the relaxations a returned item needed. `score_all()` blends content,
   collaborative and interest-aware popularity scores with a **candidate-specific** collaborative weight; the soft
   context score re-weights them; MMR picks a diverse list; each item gets reasons and a score breakdown, including
   the evidence behind its collaborative weight.
6. **Response.** Items are decorated with the user's state and the community rating. API responses are sent with
   `Cache-Control: no-store` plus the security headers.

![Recommendation pipeline: from one POST request to up to six explained cards](images/diagrams/recommendation-pipeline.png)

*Figure 3. The recommendation pipeline, using the constants from the code. Steps 1-4 build the candidate pool:
activities already shown, hidden or rated are removed, the hard rules (budget, weather, season, step-free) are
never relaxed, and the soft rules are relaxed in a fixed order only while fewer than six candidates fit. Steps 5-7
score each candidate. Content (CB), item-based collaborative filtering (CF) and popularity (POP) are each scaled to
0-1. The CF weight `alpha_i` is computed separately for every candidate from the number of activities the user has
rated or reacted to (`n`), the neighbours with similarity of at least 0.15, and how many of them there are. Steps 8-10
apply the context fit, re-rank with MMR, add an optional exploration pick, and attach the reasons and the "Why
this?" evidence. `docs/ALGORITHM.md` gives the full formulas.*

### Error handling

| Situation | Response |
|---|---|
| Body larger than 64 KiB | `413` |
| Invalid JSON, wrong types, unknown choices | `400` with a readable message |
| SQLite busy or locked | `503` with `Retry-After: 1` |
| Database file missing or unreadable | `503` "Storage is unavailable" (a blank database is never created at runtime) |
| Wrong HTTP method | `405` with the `Allow` header |
| Unknown path | `404` JSON |
| Unexpected exception | `500` generic message; details only in the server log |

## 5. Data model

All tables live in `instance/freehour.db`. Foreign keys are enforced, so deleting a user cascades to every table
that refers to them.

| Table | Key | Columns | Notes |
|---|---|---|---|
| `activities` | `id` | `data` (JSON) | One row per catalogue activity |
| `users` | `id` | `username`, `password_hash`, `salt`, `is_synthetic`, `personalised`, `onboarded`, `prefs` (JSON), `created_at` | New accounts start with `personalised = 0` until they opt in during setup |
| `user_tags` | `user_id, tag` | `weight`, `source` | `quiz` (setup), `manual` (Profile), `feedback` (legacy) or `removed` (never re-added) |
| `ratings` | `user_id, activity_id` | `rating` (1-5), `source`, `created_at` | `synthetic` or `user`; only `user` ratings move tag weights |
| `reactions` | `user_id, activity_id` | `reaction`, `saved`, `updated_at` | A row is deleted when both the reaction and the bookmark are cleared |
| `sessions` | `token_hash` | `user_id`, `expires_at` | SHA-256 of the token; 7-day lifetime; indexed by expiry |
| `login_failures` | `user_id` | `attempts`, `first_failure` | Persistent login throttling: 5 failures lock the account for 5 minutes, across restarts |
| `rating_revision` | `singleton` | `revision` | Counter increased by triggers on every rating insert, update and delete |

The file is identified as FreeHour by `application_id = 'FHR1'` and `user_version = 4`; older or unknown files are
exported with their original version and rebuilt rather than migrated in place.

![Data model: the eight SQLite tables and how they relate](images/diagrams/data-model.png)

*Figure 4. The SQLite schema as an entity diagram. Every user-owned table (`user_tags`, `sessions`,
`login_failures`, `reactions`, `ratings`) refers to `users` with `ON DELETE CASCADE`, so deleting an account removes
every trace in one statement. `activities` stores each catalogue row as JSON. Three triggers on `ratings` increase the
single-row `rating_revision` counter. The engine uses that counter to tell when its cached collaborative model needs
to be refitted. The two boxes at the bottom left summarise account deletion and the one-transaction first start
(180 activities, 300 simulated users, demo account).*

## 6. Where state lives

| State | Location | Lifetime |
|---|---|---|
| Accounts, tags, ratings, reactions, sessions, login failures | SQLite | Until reset or account deletion |
| Item features (TF-IDF) | `Engine` in memory | Built at start-up; immutable |
| Collaborative and popularity data | `Engine` in memory | Refitted lazily when `rating_revision` changes |
| Discover situation | Page memory (`state.ctx`) | Cleared on reload and when the account changes |
| Chosen background scene | Browser `localStorage` | Per browser; default is the local particle scene |

Likes, dislikes and saves are read from SQLite whenever the profile is built, so they take effect immediately
without refitting the model.

## 7. Front end

`index.html` loads `app.js`, a hash router over one `view...` function per screen:

| Route | View | Needs sign-in |
|---|---|---|
| `#/login` | `viewLogin` | No |
| `#/onboarding` | `viewOnboarding` (consent, interests, preferences, quick ratings) | Yes |
| `#/discover` | `viewDiscover` (situation panel and up to six recommendations) | Yes |
| `#/explore` | `viewExplore` (search, filter and sort all activities) | Yes |
| `#/profile` | `viewProfile` (privacy controls, tags, saved, ratings, hidden items) | Yes |
| `#/how` | `viewHow` (algorithm transparency) | No |
| `#/insights` | `viewInsights` (dataset statistics and the published evaluation) | No |

The page sends `X-FreeHour-Account` with signed-in requests and reloads its account state after a `409`. User-facing
data is inserted as text. `background.js` starts with a locally rendered particle field; the optional MotionSites
video scenes are streamed from their CDN only when selected in the footer menu (allowed by the Content-Security-Policy).

## 8. Evaluation artefacts

`python -m evaluation.evaluate` writes each run into an immutable `evaluation/results/run-<32 hex>/` directory
(manifests, raw ranked lists, charts) and then switches `evaluation/results/metrics.json` to it atomically. The
Insights page serves only the four whitelisted charts declared by that run, and `/insights/run-<hex>/<chart>` keeps
an already-open page consistent while a newer run is published. `--verify` re-audits the saved lists and hashes.

## 9. Tuning knobs

| Constant | File | Default | Effect |
|---|---|---|---|
| `CF_MAX_WEIGHT` | `recommender/hybrid.py` | 0.3 | Ceiling of the collaborative share inside the personalised blend |
| `CF_HALF_POINT` | `recommender/hybrid.py` | 8 | History factor `n / (n + 8)` |
| `MIN_NEIGHBOUR_SIMILARITY` | `recommender/collaborative.py` | 0.15 | Minimum retained similarity for a "valid neighbour" |
| `POP_WEIGHT`, `POP_PRIOR` | `recommender/hybrid.py` | 0.1, 10 | Popularity share and Bayesian prior strength |
| `MIN_RATINGS_TO_QUOTE`, `GOOD_AVERAGE` | `recommender/hybrid.py` | 5, 3.5 | When a dataset average is quoted as a reason |
| `STRUCT_WEIGHT`, `TAG_REPEAT`, `CATEGORY_REPEAT` | `recommender/features.py` | 0.35, 3, 2 | Shape of the item content vectors |
| `IMPLICIT_RATING` | `recommender/content.py` | like 4.5, save 4.0, dislike 1.5 | Implicit ratings for reactions |
| `RELAX_ORDER` | `recommender/context.py` | time of day, duration, company, setting | Order of soft-rule relaxation |
| `TAG_STEP` | `app.py` | 0.1 | Tag-weight change per like or dislike |
| `ITERATIONS`, `SESSION_DAYS` | `auth.py` | 200,000, 7 | Password hashing work factor, session lifetime |
| `MAX_FAILURES`, `LOCKOUT_SECONDS` | `auth.py` | 5, 300 | Login throttling |

Change a recommender constant only together with a new evaluation run and `--verify`, as `CONTRIBUTING.md` requires.

## 10. Related documents

- `docs/ALGORITHM.md`: the formulas behind every ranking step
- `docs/PRODUCT_TOUR.md`: annotated screenshots of every screen
- `docs/EVALUATION_RESULTS.md`: the published evaluation and benchmark, chart by chart
- `docs/PROJECT_PROCESS.md`: brief, personas, requirements, traceability, pull-request history and lessons
- `docs/DATASHEET.md`: the activity catalogue and simulated ratings
- `docs/SECURITY_TEST_PLAN.md`: security controls and tests
- `evaluation/PROTOCOL.md`: how the offline evaluation is run
