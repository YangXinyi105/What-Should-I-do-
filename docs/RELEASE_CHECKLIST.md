# Release checks

Use a clean extraction and a disposable database. The following checks describe how the team can verify a candidate release.

1. Install the pinned requirements in a fresh virtual environment. Start `python run.py` and verify the address printed by the server. Repeat through the Windows launcher on Windows.
2. Run `python -m freehour.catalogue` and `python -m pytest -q`. Verify that both commands exit successfully.
3. Run `python -m evaluation.evaluate`, run `python -m evaluation.evaluate --verify`, and check the Insights table and charts.
4. Run `python -m evaluation.benchmark`. With the test server running in a disposable folder, also run `python -m evaluation.benchmark --url http://127.0.0.1:5000 --users 20 --seconds 30`. Record the environment, p95 latencies and error count in `evaluation/results/benchmark.json`. The project’s local target is 200 ms. Report the workload and percentile. A run with an HTTP or authentication error, or no successful requests, exits with an error and preserves the previous report. Compare timings from the same build and environment.
5. Exercise registration, both onboarding choices, recommendation, feedback, export, sign-out and deletion. Check the shared demo separately. Run the repeatable Chromium and WebKit checks described in HANDOVER.md. Repeat the complete demonstration at a narrow viewport and check keyboard interaction and reduced motion.
6. Review dependency audit results, credits and dataset limitations. Extract the candidate ZIP into an empty folder and test again. Exclude `instance/`, virtual environments, caches and machine-specific logs.
7. If publishing a team release, confirm CI, review the candidate, and record the release tag used in the demonstration. One teammate uploads the video to MMUTube. Each member includes its URL in their individual reflection.
