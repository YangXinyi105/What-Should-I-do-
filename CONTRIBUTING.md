# Contributing to FreeHour

FreeHour uses a lightweight pull-request workflow so that every change remains attributable, reviewable and
reproducible. The Trello card is the planning record; the pull request is the implementation and verification record.

## Workflow

1. Select or create a Trello card with an owner, acceptance criteria, Sprint and due date.
2. Create a focused branch from the latest `main`. Use `feature/`, `fix/`, `test/`, `docs/` or `codex/` followed by a
   short description.
3. Commit coherent changes with an imperative subject, for example `Add bookmark retry regression test`.
4. Open a pull request using the repository template and link the Trello card or dated meeting decision.
5. Obtain a review from a team member other than the author. Resolve every blocking comment.
6. Merge only when the branch is conflict-free and every required GitHub Actions check passes.

Do not push feature work directly to `main`. The private classroom repository cannot enforce branch protection on the
current GitHub plan, so the team applies this rule manually and records the reviewer in the pull request.

## Required checks

Run the relevant checks locally before requesting review:

```bash
python -m pip install -r requirements-dev.txt
python -m freehour.catalogue
python -m ruff check freehour evaluation tests run.py
python -m coverage run -m pytest -q
python -m coverage report
python -m pip_audit -r requirements.txt --progress-spinner off
python -m evaluation.evaluate --verify
```

Frontend changes must also pass `npm ci` and `npm run test:browser` against a disposable local server. Changes to the
recommendation or evaluation code must regenerate the evaluation report and pass `--verify` before merge.

## Definition of Done

A change is done when its acceptance criteria are satisfied, automated tests cover the important behaviour, quality
checks pass, documentation is updated, a non-author has reviewed it, and the Trello card links to the merged PR and
verification evidence.

Never commit accounts, runtime databases, API keys, meeting identifiers or other personal data. Record use of external
assets and AI assistance in `CREDITS.md` when applicable.
