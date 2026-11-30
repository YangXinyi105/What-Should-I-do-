## Summary

<!-- Explain the user or engineering problem and the change made. -->

## Related work

- Trello card:
- Sprint or meeting decision:

## Acceptance criteria

- [ ] The agreed behaviour is implemented.
- [ ] Error and empty states are handled where relevant.
- [ ] Documentation or handover notes are updated where relevant.

## Verification

- [ ] `python -m freehour.catalogue`
- [ ] `python -m ruff check freehour evaluation tests run.py`
- [ ] `python -m coverage run -m pytest -q` and `python -m coverage report`
- [ ] `python -m evaluation.evaluate --verify` when evaluation-sensitive code changes
- [ ] Browser regression or manual UI evidence when the interface changes
- [ ] Dependency audit and GitHub Actions pass

## Review notes

<!-- Identify risks, migrations, generated artifacts and areas where the reviewer should focus. -->

- Reviewer:
- Known limitations:
