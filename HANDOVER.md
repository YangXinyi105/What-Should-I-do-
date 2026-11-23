# Handover guide: picking up FreeHour

This guide is for a team that wants to continue FreeHour. Read `README.md` first for setup.

## 1. Get running in ten minutes
1. Follow the Windows launcher or virtual-environment steps in `README.md`.
2. Start `python run.py`, open the displayed address and use the shared demo or register a personal account.
3. Run `python -m freehour.catalogue` and `python -m pytest -q` from the same environment. The catalogue should report zero problems and the test process should exit successfully.

Runtime data lives in `instance/freehour.db`. Before copying or resetting the database, stop every process that is using it. Keep that copy private and outside the distribution folder. When developing against a disposable catalogue, use a separate working directory containing the app source and an empty `instance/`. A pre-v4 database must be read or exported using the original version.

**Check a restore without touching the working folder.** After a clean shutdown, keep the private backup of `instance/freehour.db` outside the source distribution. If SQLite journal or WAL files remain, preserve the whole directory and use SQLite recovery or its backup API before copying a standalone database. Extract the same application version into a different empty folder. Place a copy of the backup at `instance/freehour.db` there, start the copy on a different port, sign in and compare the saved items and ratings with the original profile export. Protect restored copies like the original database.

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
`tags.json`. Run `python -m freehour.catalogue`; it reports any problem. Then start a fresh disposable working copy and verify the imported row in Explore. Existing accounts need a separate data migration before catalogue changes can go live.

**Add a tag.** Add it to a group in `tags.json`, use it in at least one activity, validate and import into a new disposable working copy.

The evaluation records SHA-256 hashes over the shipped bytes. Keep the supplied .gitattributes when moving the source into a new Git repository so line-ending conversion does not invalidate those hashes.

**Evaluate a change to the blend.** The coefficient and similarity threshold in this release follow the specified formula. The evaluation records a coefficient sweep on validation seed 99 and compares the prescribed model with the previous hybrid on seeds 2026–2028. For future tuning, use separate validation data, freeze the parameters before measuring on fresh test data and record the settings in the protocol.

**Plan a real-user pilot.** Starting a fresh database with `create_app(synthetic_users=0)` omits the simulated user population but still creates the shared demo. Existing accounts and ratings stay in their original database. A real-data evaluation requires a consented dataset, a documented import or migration, exclusion of demo data and fresh validation of the blend. The supplied offline evaluation uses the simulator.

**Run browser regressions.** Use a disposable copy of the app with its virtual environment active. Start `python run.py --port 5088`. In a second terminal in the same copy, run `npm ci`, `npx playwright install chromium webkit`, then set `FREEHOUR_BASE_URL=http://127.0.0.1:5088` in the environment and run `npm run test:browser`. The test suite creates and removes sample account data. Node.js 22 is used for this optional test workflow; Python alone runs the app.

## 4. Known limitations
- v3 stored feedback-adjusted tag weights, v4 stores the selected baselines; the version gate keeps the two apart, and old databases are exported and rebuilt rather than migrated.
- Collaborative filtering is trained on simulated ratings generated from tag preferences, which favours content-based
  methods. Real interaction data is the most important next step.
- Weather and time of day are entered by the user; there is no weather API or location.
- Prices, opening times and booking rules in the catalogue are approximate and not updated automatically.
- The demo has a shared profile. Anyone using it can change its preferences and ratings. Use individual accounts for private data and a fresh working copy for a repeatable demo.
- The default background uses local particles. Selecting a video downloads it from the MotionSites CDN.
- The distributed server is a loopback development server. Public operation requires a managed WSGI service, HTTPS, protected backups with tested restoration and operational monitoring.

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
| Leisure activities as the domain | Students can express constraints such as time, budget and company and immediately inspect the result |
| Our own dataset (CC BY 4.0) | The team authors the catalogue and maintains its tags; practical details and provenance are recorded in the datasheet |
| Python + Flask + SQLite, no front-end build | One language for algorithm and API; markers can run it with only Python |
| Item-based CF rather than matrix factorisation in the live app | Each explanation can identify a related item. A new profile uses the existing model and rating changes are reflected on the next model read. MF is evaluated offline |
| Candidate-specific CF weight | 0.30 is the prescribed upper bound. The final weight also depends on user history, the fraction of rated items with retained similarities of at least 0.15 and the mean of those similarities. The former global-weight hybrid is kept as a baseline. |
| Safety, money, season and accessibility rules never relaxed | Recommending something unsafe or unaffordable is worse than recommending nothing |
| Personalisation switch and tag manager | Users can see, edit and disable the preference signals used for their recommendations |
| Videos streamed, not committed | The source distribution contains no video files. A selected online scene still depends on the provider and its usage terms |
