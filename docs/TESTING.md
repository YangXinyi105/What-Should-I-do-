# Testing and quality guide (v4.2.0)

FreeHour is checked at several levels: the activity catalogue is validated, 220 pytest cases and a Playwright browser
regression run in GitHub Actions on three platforms, lint, coverage and dependency audits act as quality gates, and
the recommender is evaluated offline and audited with `--verify`. This guide explains how to run each check locally
and what it covers. The pull-request checklist in `.github/PULL_REQUEST_TEMPLATE.md` and the "Required checks" in
`CONTRIBUTING.md` say which checks a change needs; `evaluation/PROTOCOL.md` describes the evaluation method.

![Quality and verification pipeline: tests, offline evaluation, performance, GitHub Actions and the release checklist](images/diagrams/quality-pipeline.png)

*Figure 1. How the checks fit together, as of `732f64b`. The 220 pytest cases and the Playwright journeys (top left),
the offline evaluation (middle) and the performance benchmark (bottom) all feed GitHub Actions and then the release
checklist (right). PR #11 later added the ruff, coverage and pip-audit gates described in section 3, and PR #12
updated the Actions runtimes. The workflow file is the source of truth for the exact versions.*

The results these checks produced for the release are collected, with screenshots, in
[`EVALUATION_RESULTS.md`](EVALUATION_RESULTS.md).

## 1. Before you start

```bash
python -m pip install -r requirements-dev.txt   # pinned app dependencies + ruff, coverage, pip-audit
python -m pytest -q                             # expected: 220 passed
```

On Windows you can also double-click `运行测试.bat`, which prepares `.venv`, validates the catalogue and runs pytest.

![PowerShell output: 220 passed in 50.80 s](images/testing/pytest-220-passed.png)

*A full run on Windows 11 with Python 3.13.7 (captured on 27 November 2026 at `732f64b`). If other projects have
installed pytest plugins globally, they may print deprecation warnings that have nothing to do with FreeHour. Setting
`$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = "1"` (PowerShell) or `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` (bash) before running
pytest silences them, as shown here.*

Tests never touch `instance/freehour.db`: the `app` fixture in `tests/conftest.py` creates a fresh database in a
temporary folder, so the suite can run while the app is open.

## 2. The automated test suite

| File | Cases | What it protects |
|---|---|---|
| `tests/test_api.py` | 65 | Sign-up and sign-in rules, hashing, lockout that survives restarts, SQL injection, CSRF header, opt-in before learning interests, reserved demo account, cross-tab account checks, request size limit, session expiry, concurrent registration and feedback, busy-database rollback, missing database, export and deletion, security headers, Insights robustness |
| `tests/test_catalogue.py` | 52 | The real catalogue is valid, balanced and uses every tag; the loader and validator reject malformed CSV, spreadsheet BOMs, bad booleans, invalid or duplicate rows and vocabulary errors with clear messages; seeding validates first and rolls back |
| `tests/test_recommender.py` | 44 | Hard rules and honest relaxation, Wuhan-time defaults, content ranking, item similarities, candidate-specific CF confidence (zero for new users, low without neighbours, higher with strong neighbours), co-liked popularity, NaN fallbacks, MMR order, exploration pick, every item explained, displayed match score |
| `tests/test_feedback.py` | 26 | Reversible feedback: like/dislike/save round trips, idempotent repeats, order independence, manual edits and removed tags preserved, rating update and delete restore the baseline, undo removes the row from the export |
| `tests/test_db_version.py` | 15 | v4 marking, refusal of v3, future and foreign databases before any write, parallel first start seeds once, staged `--reset` keeps the original on failure, port reserved before reset, damaged database reported without overwriting |
| `tests/test_evaluation.py` | 14 | Evaluation integrity: cold-start isolation, no hidden-data leakage, identical populations, paired comparisons, reproducible manifests, failed or competing runs never replace the published one, Windows publish retry |
| `tests/test_benchmark.py` | 4 | Failed HTTP runs exit non-zero and keep the last result; malformed responses count as errors; unreadable output is preserved |

Counts include parametrised cases (`python -m pytest --collect-only -q` lists every one).

### Useful commands

```bash
python -m pytest -q                              # whole suite, quiet
python -m pytest tests/test_api.py -q            # one file
python -m pytest -k "relaxation or confidence"   # tests whose names match
python -m pytest -x --lf                         # stop at the first failure, rerun last failures first
python -m coverage run -m pytest -q && python -m coverage report   # coverage gate: at least 75%
```

### Writing a new test

- API tests use the `client` fixture (fresh app) or the `user` fixture (a registered, onboarded user). Send
  `{"X-FreeHour": "1"}` on every `POST`, `PUT` and `DELETE`, or the request is rejected with `403`.
- Name tests after the behaviour they protect (`test_removed_tags_stay_removed_through_reactions_and_ratings`), so a
  failure explains itself.
- When fixing a bug, first write a test that fails on the current code, then fix the code.

## 3. Quality gates

| Check | Command | Gate |
|---|---|---|
| Lint | `python -m ruff check freehour evaluation tests run.py` | Correctness rules `E4`, `E7`, `E9`, `F` (see `pyproject.toml`) |
| Coverage | `python -m coverage run -m pytest -q` then `python -m coverage report` | At least 75% across `freehour` and `evaluation` |
| Dependency audit | `python -m pip_audit -r requirements.txt --progress-spinner off` | No known vulnerable pinned package |
| Evaluation audit | `python -m evaluation.evaluate --verify` | Saved lists, results and hashes are consistent |

## 4. Browser regression

`tests/browser_smoke.cjs` drives Chromium and WebKit through Playwright against a running server. It covers a
stalled start-up that can be retried, late responses that must not overwrite newer results, a retried bookmark that
must stay single, partial evaluation metrics, and explanations that show the live collaborative weights.

```bash
npm ci
npx playwright install chromium webkit
python run.py --port 5088                         # in another terminal
FREEHOUR_BASE_URL=http://127.0.0.1:5088 npm run test:browser
```

On Windows PowerShell, set the variable with `$env:FREEHOUR_BASE_URL = "http://127.0.0.1:5088"` before
`npm run test:browser`. Use a disposable server: the test creates accounts.

## 5. Continuous integration

`.github/workflows/tests.yml` runs on every push to `main` and every pull request:

| Job | Runs |
|---|---|
| Ubuntu, Python 3.10 | Install `requirements.txt`, catalogue check, `pytest` |
| Ubuntu, Python 3.12 | Install `requirements-dev.txt`, catalogue check, ruff, coverage, pip-audit, `evaluate --verify`, Playwright browser regression |
| Windows, Python 3.12 | `run_app.bat test` (the launcher itself, catalogue check and pytest) |

A red cross on a pull request means one of these failed; open the run in the GitHub **Actions** tab to see the
output. `CONTRIBUTING.md` requires every check to pass before merging.

## 6. Catalogue validation

```bash
python -m freehour.catalogue
```

Checks every row of `freehour/data/activities.csv` against `freehour/data/tags.json`: required fields, whole
numbers, `0`/`1` flags, known categories, tags, settings, locations, times, seasons and weather, and unique IDs.
Errors name the row and field. The app also refuses to seed an invalid catalogue.

## 7. Offline evaluation

```bash
python -m evaluation.evaluate                 # full run: validation seed 99 and test seeds 2026, 2027, 2028
python -m evaluation.evaluate --pilot         # quick smoke run on a small sample, in evaluation/results/pilot/
python -m evaluation.evaluate --verify        # audit the published run without recomputing it
python -m evaluation.evaluate --charts-only   # redraw the charts of the published run
```

A run is written to a new `evaluation/results/run-<32 hex>/` directory and published by switching
`evaluation/results/metrics.json` to it atomically; a failed or interrupted run leaves the previous publication in
place. Re-run the evaluation after changing anything in `freehour/recommender/` or `evaluation/`, then run
`--verify`. Regenerating the PNG charts needs Python 3.11 or later (see `README.md`).

## 8. Benchmark and load test

```bash
python -m evaluation.benchmark                                   # in-process timings (about 10 s)
python run.py                                                    # in another terminal, then:
python -m evaluation.benchmark --url http://127.0.0.1:5000 --users 20 --seconds 30
```

Without `--url`, the benchmark uses Flask's test client on a temporary database and separately times warm
recommendation reads, rating writes, and the first recommendation after a write (which refits the collaborative
model). With `--url`, it signs `--users` clients in to the demo account and sends recommendation requests for
`--seconds`. Results, raw samples, environment and source hashes go to `evaluation/results/benchmark.json`
(or `--output`); a failed run keeps the last good result.

## 9. Manual checks before a release

Follow `docs/RELEASE_CHECKLIST.md` and `docs/RELEASE_NOTES_v4.2.0.md`. In short: start from a clean copy, walk
through sign-up, setup, Discover, feedback, Explore, Profile, export and deletion in a browser, check phone, tablet
and desktop widths, and record the CI run and commit used for the release.
