# How FreeHour was built: brief, requirements, process and lessons (v4.2.0)

This document records the project side of FreeHour for markers and for a team taking it over: the brief we
answered, who we designed for, the requirements and how each one is evidenced, how the work moved through Git and
GitHub, and what we would do differently. The slides shown here come from the team's final presentation for
Thematic Project 1CWK100, Group 8. Their sources are the project report, `README.md`, `HANDOVER.md`, `CHANGELOG.md`
and the repository history.

## Contents

1. [The brief](#1-the-brief)
2. [Who we designed for](#2-who-we-designed-for)
3. [From goals to evidence](#3-from-goals-to-evidence)
4. [How we worked](#4-how-we-worked)
5. [What worked, what did not, next time](#5-what-worked-what-did-not-next-time)
6. [Known limits](#6-known-limits)
7. [Backlog for the next team](#7-backlog-for-the-next-team)

---

## 1. The brief

![Slide: the brief "8 · What Should I Do?" and its four tasks](images/process/brief.png)

Brief 8, *What Should I Do?*, asked each group to choose something to recommend, then to do four things: research
existing recommendation algorithms, implement one for that domain, create a database large enough to make
recommendation challenging, and build a front end where a user enters data about themselves and receives a
recommendation.

| Brief task | FreeHour's answer | Where to look |
|---|---|---|
| Research existing algorithms | Content-based, item-based CF, matrix factorisation and popularity, compared offline against a hybrid | `docs/ALGORITHM.md`, [`EVALUATION_RESULTS.md`](EVALUATION_RESULTS.md) |
| Implement an algorithm for our domain | A context-aware, confidence-weighted hybrid with explanations | `freehour/recommender/` |
| Create a suitable database | 180 hand-built Wuhan leisure activities, 61 tags in 10 categories, 300 simulated users | `freehour/data/`, `docs/DATASHEET.md` |
| Front end: input → recommendation | A single-page app: set your situation, get up to six explained ideas | `freehour/static/`, [`PRODUCT_TOUR.md`](PRODUCT_TOUR.md) |

---

## 2. Who we designed for

![Slide: three student personas, Mei, Jun and Lina](images/process/personas.png)

Three personas from the project report (Table 13, §3.4) kept design decisions concrete:

| Persona | Situation | Needs from FreeHour | Features that answer it |
|---|---|---|---|
| **Mei, 20**, "busy explorer" | Full timetable, free slots of 1-2 hours, loves photography and the outdoors | Fast, situation-aware ideas near campus that respect rain | Time and weather controls; weather is a hard rule, so an activity is never suggested in weather it lists under "avoid when" |
| **Jun, 21**, "homebody gamer" | Introverted, small budget, often stays in the dorm | Cheap indoor ideas and gentle nudges towards social or active things | Budget hard rule, Free/¥50 filter, "less screen time" switch, Surprise me exploration pick |
| **Lina, 19**, "social first-year" | New to Wuhan, wants to meet people and see the city | Group activities, local culture, and explanations she can trust | "Who with" control, Wuhan-specific catalogue, reasons and "Why this?" on every card |

---

## 3. From goals to evidence

### 3.1 Sixteen user stories, prioritised with MoSCoW

![Slide: 16 user stories in Must, Should, Could and Won't groups with delivery status](images/process/moscow-user-stories.png)

All seven **Must** stories (the MVP), all four **Should** stories and two of three **Could** stories are delivered in
4.2.0. Three stories went to the backlog on purpose.

| ID | As a student, I want to … | Priority | Status |
|---|---|---|---|
| U1 | create an account and sign in securely | Must | ✓ |
| U2 | tell FreeHour my interests during onboarding so suggestions are useful immediately | Must | ✓ |
| U3 | enter my situation (time, budget, company, energy, weather, time of day) | Must | ✓ |
| U4 | receive a handful of recommendations that are possible right now | Must | ✓ |
| U5 | see why each activity was recommended | Must | ✓ |
| U6 | like, save, hide or rate activities so FreeHour learns | Must | ✓ |
| U7 | switch personalisation off and still get useful ideas | Must | ✓ |
| U8 | see and delete the tags that describe me | Should | ✓ |
| U9 | download or delete all my data | Should | ✓ |
| U10 | browse and search every activity | Should | ✓ |
| U11 | be surprised with something outside my usual taste | Should | ✓ |
| U12 | filter for low-carbon, low-screen or step-free activities | Could | ✓ |
| U13 | use FreeHour comfortably on my phone | Could | ✓ |
| U14 | add or edit activities without touching code (administrator) | Could | → backlog |
| U15 | have the weather filled in automatically | Won't (this time) | → backlog |
| U16 | plan an activity together with friends (group recommendations) | Won't (this time) | → backlog |

### 3.2 Non-functional targets

![Slide: six non-functional targets and the evidence for each in FreeHour 4.2.0](images/process/non-functional-targets.png)

| Target | Evidence in 4.2.0 |
|---|---|
| **Response time** under 200 ms per recommendation | Re-run on 4.2.0 (27 Nov 2026, Windows 11, Python 3.13): median 12.16 ms, p95 17.26 ms, 0 errors |
| **Security**: no plain-text passwords, no SQL injection or XSS, invalid input rejected | PBKDF2-HMAC-SHA256 with 200,000 iterations; parameterised SQL; Content-Security-Policy; strict validation (HTTP 400); persistent login throttling |
| **Privacy**: data minimisation, consent, access and erasure | Explicit opt-in consent; no names, demographics, contacts or GPS; JSON export; account deletion |
| **Accessibility**: aim for WCAG 2.2 AA | Keyboard operable; reduced motion respected; step-free filter |
| **Maintainability**: automated tests and documentation | 220 automated tests; README, HANDOVER, ALGORITHM, DATASHEET, PROTOCOL |
| **Portability**: runs anywhere with Python | CI on Ubuntu (Python 3.10, 3.12) and Windows (Python 3.12); no build step |

### 3.3 Traceability: goal → design → screen → test → owner

![Slide: traceability table from goals and targets to design, screens, evidence and owners](images/process/traceability.png)

Each goal can be followed from the design decision to the screen where a user meets it, to the automated test that
protects it, and to the team member responsible. Some examples:

- *Find a feasible activity in Wuhan* → `context.py` hard rules plus relaxing one soft rule at a time → the Discover
  relaxation banner → `test_relaxation_explains_itself_but_never_breaks_budget`.
- *Explain the recommendation* → reasons and per-card components in `hybrid.py` → "Why this?" with the CF share →
  the browser test that checks explanations use the live per-candidate collaborative weights.
- *Let a student correct their profile* → derived interest tags, the personalisation switch, export and delete →
  Profile and the Undo toast → the 26-case round-trip suite in `test_feedback.py`, plus
  `test_export_contains_own_data_but_no_secrets` and `test_delete_account_erases_every_trace`.
- *Phone and keyboard* → responsive CSS and keyboard star rating → mobile screens → Playwright WebKit at 390 × 844.

---

## 4. How we worked

### 4.1 Versions

![Diagram: product version timeline from v1.0 to v4.2.0, mapped onto the GitHub history](images/diagrams/version-timeline.png)

| Version | Milestone | Highlights | Tests |
|---|---|---|---:|
| v1.0 | Sprint 3, MVP | Accounts, onboarding, context-aware hybrid with reasons, feedback, privacy | 30 |
| v2.0 | Sprint 4, hardening | Input validation, strict catalogue import, personalisation-off fix, three-seed evaluation | 125 |
| v3.0 | Interface release | Teal and amber palette based on Attention Restoration Theory, MotionSites scenes, eased motion | 125 |
| v4.0 | Final release | Reversible feedback (Undo restores the profile), database version gate | 155 |
| v4.1 | Local review build | Account and feedback consistency, persistent login throttling, Windows and Linux CI | |
| v4.1.1 | Maintenance review | Failed runs keep the last evaluation and benchmark; repeatable browser checks | |
| **v4.2.0** | **Recommendation update** | Candidate-specific CF confidence; the previous hybrid kept as an offline control | **220** |

Versions 1.0-3.0 were developed before this repository was created. `CHANGELOG.md` records them by sprint, not by
date. The repository starts with commit `1a6540d` (version 4.0.0) on 20 November 2026; v4.1, v4.1.1 and v4.2.0
arrived together through pull request #1.

### 4.2 Branches and pull requests

![git log --graph: each feature branch merged into main through a pull request](images/process/git-graph.png)

*From the initial commit up to release 4.2.0 (PR #7), every change was made on its own branch and merged into
`main` through a pull request. Two later maintenance commits went directly to `main`: `586b927` improved docstrings
and comments, and `68631e9` refreshed the evaluation report after them. PR #11 then wrote the branch-and-review rule
into `CONTRIBUTING.md`.*

![git log --merges: pull requests #1 to #7 with their descriptions](images/process/merged-pull-requests.png)

*The seven pull requests merged on 23 November 2026, with the reason for each in its merge message.*

| PR | Branch | What it changed |
|---|---|---|
| #1 | `codex/revision-v2` | Candidate-specific recommendation weights (the v4.2.0 algorithm) and its evaluation |
| #2 | `codex/robustness-fixes` | Evaluation publication and report-decoding failures handled, including transient Windows errors |
| #3 | `codex/latest-recommendation` | Out-of-order Discover responses can no longer overwrite newer results |
| #4 | `codex/save-retry` | Bookmark retries after a lost response stay single |
| #5 | `codex/partial-insights` | Insights stays usable when the metrics report is only partly filled in |
| #6 | `codex/refresh-evaluation-report` | Regenerated evaluation report; pip cached only on runners that support it |
| #7 | `codex/tune-confidence-hybrid` | Hybrid popularity conditioned on co-liked activities; three-seed evaluation |
| #11 | `codex/engineering-governance-release` | `CONTRIBUTING.md`, CODEOWNERS, pull-request template, `pyproject.toml`, `requirements-dev.txt`, and the ruff, coverage and pip-audit CI gates (30 Nov) |
| #12 | `codex/update-github-actions` | Updated GitHub Actions runtimes (30 Nov) |

The rules for future changes (branch names, pull-request template, non-author review and the CI checks required
before merging) are in [`CONTRIBUTING.md`](../CONTRIBUTING.md).

---

## 5. What worked, what did not, next time

![Slide: retrospective with three columns: what worked, what did not, next time](images/process/lessons.png)

| What worked | What did not | Next time |
|---|---|---|
| A clear owner for every module | v1.0 tests covered only the happy path (30 tests, 125 after the hardening release) | Negative tests from Sprint 0 |
| Decisions backed by evidence | Undo was not exact until v4.0 | Personal accounts and pull-request reviews from the start |
| Automated quality gates (CI on three configurations, 220 tests) | Git history cannot show individual authorship | A real-user pilot early |
| Privacy controls that do exactly what they say | Documents lagged behind the code | A test server before release |
| | No real users or public deployment yet | Re-run the full release checklist for every release |
| | The benchmark was re-run only at the very end (27 Nov), not at every release | |

Two of these lessons are already being acted on in the repository. `CONTRIBUTING.md` (PR #11) now requires
feature branches, pull requests and a review by someone other than the author. This documentation set was written
against the 4.2.0 code, so it no longer lags behind it.

---

## 6. Known limits

![Slide: seven known limits of FreeHour 4.2.0](images/process/limitations.png)

1. Collaborative filtering is trained on **simulated** ratings generated from tag preferences, which favours
   content-based methods. Real interaction data is the most important next step.
2. Weather and time of day are entered by the user. There is no weather API or location.
3. Prices, opening times and booking rules in the catalogue are approximate and are not updated automatically.
4. The demo has a shared profile: anyone using it can change its preferences and ratings.
5. The default background uses local particles. Selecting a video downloads it from the MotionSites CDN.
6. The server is a loopback development server. Public operation needs a managed WSGI service, HTTPS, protected
   backups with tested restoration, and monitoring.
7. The committed `benchmark.json` predates the final 4.2.0 code; the 4.2.0 re-run measured a 12.16 ms median. A
   fresh run should be committed.

---

## 7. Backlog for the next team

![Slide: backlog for the next team in MoSCoW order](images/process/backlog.png)

| Priority | Item | Why |
|---|---|---|
| **Must** | Collect real ratings in a pilot with students and re-run the evaluation | Removes limit 1; the evaluation pipeline and `--verify` are ready for new data |
| **Must** | Admin page for adding and editing activities (currently CSV) | User story U14; the catalogue validator already exists to check each edit |
| Should | Weather API and automatic time of day | User story U15; removes limit 2 |
| Should | Group mode that combines several friends' profiles | User story U16 |
| Should | A/B test of explanation styles; user-centric evaluation (Pu, Chen and Hu, 2011) | Measures whether the explanations build trust |
| Could | Implicit-feedback model (Hu, Koren and Volinsky, 2008) for clicks and saves | Uses likes and bookmarks better than fixed pseudo-ratings |
| Could | Mobile app wrapper (PWA) with reminders | Builds on the responsive layout |
| Won't (for now) | Payments, bookings, social feed | Outside the brief, with large privacy and safety costs |

`HANDOVER.md` §4-5 explains where to start on each item in the code.
