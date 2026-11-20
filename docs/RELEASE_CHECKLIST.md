# Release checklist (version 4.0)

Owner: Qing Haoxiang (release manager). Run after the feature freeze (6 December), before the demonstration video is
recorded. Earlier releases: v1.0 (MVP, Sprint 3), v2.0 (hardening, Sprint 4) and v3.0 (interface refresh); see `CHANGELOG.md`.
The v4.0 run is recorded in `docs/VERIFICATION_4.json`.

1. All pull requests for the release are merged into `main` and GitHub Actions is green.
2. Fresh install works: new virtual environment, `pip install -r requirements.txt`, `python run.py --reset`.
3. `python -m freehour.catalogue` reports 180 activities and 0 problems.
4. `python -m pytest -q` reports 155 passed.
5. `python -m evaluation.evaluate` runs; `evaluation/results/metrics.json` matches the numbers in the report.
6. `python -m evaluation.benchmark` and the load test (`--url http://127.0.0.1:5000 --users 20 --seconds 30`)
   stay inside the 200 ms target with 0 errors; commit the updated `benchmark.json`.
7. Browser journey at 360, 768 and 1440 px: register, onboarding, Discover, rating, Explore, Profile, export,
   delete-account dialog; no console errors; no horizontal scrolling; keyboard-only check; reduced-motion check
   (`evaluation/results/browser_qa.json`).
8. `pip-audit` shows no known vulnerable package (see `docs/SECURITY_TEST_PLAN.md`, A06).
9. README, HANDOVER, CREDITS, CHANGELOG and `docs/DATASHEET.md` describe this version.
10. Tag the release: `git tag -a v4.0 -m "FreeHour 4.0"` then `git push origin v4.0`, and create the GitHub release.
11. Record the demonstration video from the `v4.0` tag and share its MMUTube URL with every member.
