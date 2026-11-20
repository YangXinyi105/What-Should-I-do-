# Handover guide: picking up FreeHour

This guide is for a team that wants to continue FreeHour. Read `README.md` first for setup.

## 1. Get running in ten minutes
1. Install Python 3.10 or newer, then `pip install -r requirements.txt`.
2. `python run.py --reset` and open http://127.0.0.1:5000 (demo account `demo` / `freehour-demo`).
3. `python -m pytest -q` must show 155 passed before you change anything.

New databases carry SQLite `user_version = 4`. The app opens an existing file read-only first and refuses a v3 or unknown database before writing anything, because v3 stored feedback-adjusted weights that v4 would count twice. `--reset` starts a fresh v4 database.

## 2. Where things live
| You want to change... | Look in |
|---|---|
| The activities or tags | `freehour/data/activities.csv`, `freehour/data/tags.json` |
| What the dataset contains and its limits | `docs/DATASHEET.md` |
| Response times and load | `evaluation/benchmark.py` (results in `evaluation/results/benchmark.json`) |
| What is possible in a situation | `freehour/recommender/context.py` (`fits`, `RELAX_ORDER`, `soft_score`) |
| How taste is modelled | `freehour/recommender/content.py`, `collaborative.py` |
| The blend, diversity and explanations | `freehour/recommender/hybrid.py` (`CF_MAX_WEIGHT`, `POP_WEIGHT`, `_reasons`) |
| API endpoints | `freehour/app.py` |
| Screens | `freehour/static/js/app.js` (one `view...` function per page) |
| Look and feel | `freehour/static/css/styles.css` (colour tokens in `:root`, motion layer near the end); third-party widgets in `uiverse.css` |
| Background videos and particles | `freehour/static/js/background.js` (`SCENES`, `PALETTE`) |

## 3. Common tasks
**Add an activity.** Add a row to `activities.csv` (copy a similar row; keep the `id` unique), using only tags from
`tags.json`. Run `python -m freehour.catalogue`; it reports any problem. Then `python run.py --reset`.

**Add a tag.** Add it to a group in `tags.json`, use it in at least one activity, validate, reset the database.

**Tune the algorithm.** Change the constants in `hybrid.py`, run `python -m evaluation.evaluate` and compare
`evaluation/results/metrics.json` with the previous run. Tune on a separate seed (validation) and report the test
seed, as we did, to avoid over-fitting to the test set.

**Replace simulated users with real ones.** Real ratings are stored with `source = 'user'`. Once there are enough
(several thousand), start the app with `create_app(synthetic_users=0)` on a fresh database and re-tune
`CF_MAX_WEIGHT`; collaborative filtering should then deserve more weight.

## 4. Known limitations
- v3 stored feedback-adjusted tag weights, v4 stores the selected baselines; the version gate keeps the two apart, and old databases are exported and rebuilt rather than migrated.
- Collaborative filtering is trained on simulated ratings generated from tag preferences, which favours content-based
  methods. Real interaction data is the most important next step.
- Weather and time of day are entered by the user; there is no weather API or location.
- Prices, opening times and booking rules in the catalogue are approximate and not updated automatically.
- The demo account is shared; anyone can change its data during a demonstration (`--reset` restores it).
- Login throttling is in memory, so it resets when the server restarts; a production system needs a shared store.
- Background videos stream from the MotionSites CDN and need internet; offline the particle animation is shown.
- The star-rating radio buttons follow a reversed DOM order, so arrow-key direction is reversed for keyboard users.

## 5. Suggested next steps (prioritised backlog)
| Priority | Item | Why |
|---|---|---|
| Must | Collect real ratings in a pilot with students; re-run the evaluation | Validates the algorithm on real behaviour |
| Must | Admin page for adding and editing activities (currently CSV) | Non-programmers can maintain the catalogue |
| Should | Weather API and automatic time of day | Less typing, better context |
| Should | Group mode: combine several friends' profiles | Many activities are social |
| Should | A/B test of explanation styles; user-centric evaluation (Pu, Chen and Hu, 2011) | Measures trust and satisfaction, not just accuracy |
| Could | Implicit feedback model (Hu, Koren and Volinsky, 2008) for clicks and saves | Uses more of the signals already collected |
| Could | Mobile app wrapper (PWA) with reminders | Free time often appears on the move |
| Won't (for now) | Payments, bookings, social feed | Out of scope and adds legal risk |

## 6. Decisions we made, and why
| Decision | Reason |
|---|---|
| Leisure activities as the domain | Fits "What should I do?" literally, original, no licensing problems, rich context |
| Our own dataset (CC BY 4.0) | Full control of quality and tags; no scraping or licence issues |
| Python + Flask + SQLite, no front-end build | One language for algorithm and API; markers can run it with only Python |
| Item-based CF rather than matrix factorisation in the live app | Explainable ("because you enjoyed..."), no retraining for new users; MF evaluated as a comparison |
| CF weight capped at 0.3 | Best nDCG@10 on validation seed 99 (0.161, against 0.151 with no CF and 0.141 at 0.7) |
| Safety, money, season and accessibility rules never relaxed | Recommending something unsafe or unaffordable is worse than recommending nothing |
| Personalisation switch and tag manager | Ethical transparency and the user rights in China's 2022 algorithmic recommendation rules |
| Videos streamed, not committed | Respects MotionSites' no-redistribution terms |
