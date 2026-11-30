# Contribution record

This document links individual contribution claims to inspectable repository evidence. It complements the original
team-role allocation in the project records; it does not replace dated meeting notes, Trello history or the individual
reflection. Third-party material and AI assistance are disclosed separately in `CREDITS.md`.

## Yang Xinyi (`YangXinyi105`)

**Role:** Recommendation algorithm and UX/UI lead.

### Main contributions

- Integrated the confidence-aware hybrid recommender and its candidate-specific collaborative-filtering weight.
- Personalised the popularity component using activities liked by similar training users.
- Ran the controlled three-seed evaluation and retained the version that achieved mean Precision@10 of `0.0827`,
  nDCG@10 of `0.1503` and catalogue coverage of `98.52%`.
- Added regression coverage for out-of-order recommendation responses, bookmark retries after a lost acknowledgement,
  and Insights reports containing only some metrics.
- Improved evaluation publication failure handling, recommendation-input validation and GitHub Actions checks.
- Contributed the UX/UI and v3.0 interface refresh documented in the project history.
- Maintained the Trello evidence board and connected implementation work to testing and review tasks.

### Evidence map

| Contribution | Repository evidence | Verification evidence |
|---|---|---|
| Initial confidence-aware hybrid integration and evaluation | [PR #1](https://github.com/YangXinyi105/What-Should-I-do-/pull/1) | Application, recommender and evaluation test suites |
| Recoverable evaluation publication and report decoding | [PR #2](https://github.com/YangXinyi105/What-Should-I-do-/pull/2) | Cross-platform regression tests |
| Prevent stale recommendation responses replacing newer results | [PR #3](https://github.com/YangXinyi105/What-Should-I-do-/pull/3) | Out-of-order response regression test |
| Make bookmark retries idempotent after a lost response | [PR #4](https://github.com/YangXinyi105/What-Should-I-do-/pull/4) | Lost-acknowledgement regression test |
| Keep Insights usable with partial metrics | [PR #5](https://github.com/YangXinyi105/What-Should-I-do-/pull/5) | Partial-report regression test |
| Reproduce and verify the distributed evaluation report | [PR #6](https://github.com/YangXinyi105/What-Should-I-do-/pull/6) | `python -m evaluation.evaluate --verify` |
| Personalise hybrid popularity using co-liked activities | [PR #7](https://github.com/YangXinyi105/What-Should-I-do-/pull/7) | Three fixed seeds and 27,408 checked ranking lists |
| Harden recommendation inputs and CI checks | [PR #8](https://github.com/YangXinyi105/What-Should-I-do-/pull/8) | 224 tests, evaluation verification, dependency audit and HTTP benchmark |

PR #8 remained under review when this record was written. It should be described as submitted work until it is reviewed
and merged. The latest verified `main` workflow is available in
[GitHub Actions run 45928778880](https://github.com/YangXinyi105/What-Should-I-do-/actions/runs/45928778880).

### Supporting team-process evidence

The individual reflection should connect the repository evidence above to:

- dated Tencent Meeting screenshots or minutes recording the decision and action owner;
- the corresponding Trello card, assignee, acceptance criteria and status change;
- the pull request, test result and review outcome; and
- the Sprint Review or retrospective in which the result was accepted or improved.

This creates a traceable chain from team decision to implementation, verification and reflection.
