# Changelog

## v4.0 (final release: reversible feedback and database version gate)
- Reversible feedback (Hongkai Zeng): the profile keeps each user's selected tag weights as a baseline and derives
  effective interests from the current likes, dislikes and ratings, clipped once to 0-1. Undo, rating removal and
  repeated clicks now restore the previous profile exactly. Profile, export and recommendation input share one
  calculation; explicitly removed tags stay removed.
- Round-trip regression suite (Qing Haoxiang): 25 tests in `tests/test_feedback.py`, 23 of which fail on the v3.0 code.
- Database version gate (Zhang Yinghe): new databases carry SQLite `user_version = 4`; an existing v3 or unknown
  database is inspected read-only and refused before any write, so stored v3 weights are never counted twice
  (5 tests in `tests/test_db_version.py`).
- Datasheet states vocabulary v1.3 and its SHA-256; Windows launchers check dependencies and return the exit code.
- 155 tests pass; the release run and source hashes are recorded in `docs/VERIFICATION_4.json`.

## v3.0 (interface refresh)
- Interface refresh (Yang Xinyi): the violet and pink palette was replaced by near-black, a teal light source and warm
  amber highlights after Active Theory; selected controls became glass with a teal ring; slower eased transitions.
- Background (Yang Xinyi): calm MotionSites "Misty lake" scene by default, new "Earth at night" scene, pink scene removed;
  the particle field now uses pre-rendered glow sprites and time-based motion, so it stays smooth at 60-144 Hz.
- Navigation: the loader appears only when a page takes longer than 260 ms; stale navigations are ignored.
- Category colours in `tags.json` (version 1.3) contain no violet or magenta.
- Verification (Qing Haoxiang): 125 tests, catalogue check, three-seed evaluation, benchmark and load test,
  browser QA at 360, 768 and 1440 px, and an independent audit of every saved ranking list (`evaluation/results`).

## v2.0 (Sprint 4: hardening)
- Malformed JSON, nested values, non-finite numbers and non-integer ratings return HTTP 400 instead of 500 (Hongkai Zeng).
- Personalisation off now ignores stored interests, dislikes and history in filtering as well as ranking (Hongkai Zeng).
- Strict CSV import and boolean parsing; seeding validates the whole catalogue first and rolls back on failure (Zhang Yinghe).
- Default season fixed for every month; relaxed-duration reasons state the extra time (Hongkai Zeng).
- Evaluation protocol (Qing Haoxiang): three fixed seeds, separate validation seed for the CF cap, isolated cold-start
  users, user-bootstrap 95% intervals, per-user records. Tests grew from 30 to 125; 74 of the new tests failed on v1.0.

## v1.0 (Sprint 3: minimum viable product)
- Accounts with consent, onboarding, context-aware hybrid recommendations with explanations, feedback loop,
  Explore, Profile with export and deletion, How it works and Insights pages, 30 tests in GitHub Actions.
