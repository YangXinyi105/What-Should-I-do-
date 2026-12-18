# Datasheet: FreeHour activity catalogue and simulated ratings

This datasheet follows the questions in "Datasheets for datasets" (Gebru et al., 2021). It describes
`freehour/data/activities.csv`, `freehour/data/tags.json` and the simulated users created by
`freehour/synthetic.py`. Maintainer: Zhang Yinghe (data and database engineer), FreeHour team.

## Motivation
The catalogue supplies the activity descriptions and practical constraints used by FreeHour's recommender.
It covers leisure activities in Wuhan, on campus and at home. The project package distributes the catalogue
as `freehour/data/activities.csv`, with its controlled vocabulary in `freehour/data/tags.json`.

## Source and provenance
The figures below are computed from the supplied CSV. The loader reads the local file. Costs, duration,
accessibility and low-carbon labels are authored estimates. Venue review is the next maintenance step.
Future edits should record source URLs, checking dates and the reason for changing a safety or accessibility label
in the accompanying change record.

## Composition
| Item | Value |
|---|---|
| Activities | 180 rows, 18 fields each |
| Categories | outdoors 20, sport 20, culture 20, food 18, games 18, social 18, learning 18, creative 18, wellbeing 16, community 14 |
| Interest tags | 61 tags in 10 groups (`tags.json`); 1-5 tags per activity (mean 2.4) |
| Cost | 85 activities are free; median 10 CNY, maximum 300 CNY per person (approximate) |
| Duration | 10 to 720 minutes, median 90 |
| Setting | 117 indoor, 47 outdoor, 16 either; 48 rows avoid at least one kind of weather |
| Flags | 131 labelled step-free (`accessible`), 172 labelled low-carbon (`eco`), 151 labelled screen-free (`screen = 0`) |
| Location | city 84, home 50, campus 26, nearby 15, day trip 5 |

- **Personal data:** none. The catalogue describes places and activities.
- **Simulated users:** 300 users built from 9 student personas give 8,505 ratings (density 15.8%, mean 3.47).
  They are flagged `is_synthetic` and excluded from account login. These figures exclude the demo account's
  8 seeded ratings and any later user interactions.

## Validation and import

`python -m freehour.catalogue --activities "draft/activities.csv"` checks a draft spreadsheet export against the
bundled tag vocabulary. To check a proposed vocabulary too, add `--vocabulary "draft/tags.json"`. Either option
can be used on its own. The command reads the selected files and returns a nonzero exit code if validation fails.

`python -m freehour.catalogue` checks the catalogue. Both files accept UTF-8 with or without a byte-order mark. The vocabulary loader checks the group names and icons, unique tags, category labels and six-digit colour values before import. A repeated JSON key is rejected. The CSV must have all 18 columns exactly once, with `0` or
`1` in each flag column. Invalid flags and malformed rows produce an error with the CSV line number. Parsed
records must have unique positive IDs, non-empty titles and emoji, known categories and tags, whole-number
non-negative costs, durations from 5 to 1,440 minutes, and energy levels from 1 to 3. Lists must use the allowed
values without duplicates; company, time and season lists must be non-empty. Descriptions need at least 30
characters after trimming, and outdoor activities must avoid rainy weather.

Short-hands keep the spreadsheet editable: `any` expands company and time of day, and `all` expands seasons.
Database seeding validates the whole catalogue before inserting rows. The catalogue, simulated records and
demo account are imported in one transaction, so an interrupted import rolls back without leaving a partial
dataset. The GitHub Actions workflow contains the same structural checks. Venue review checks the practical information.

### Review a replacement CSV before import

A valid price or accessibility edit can still change which activities a student sees. Run
`python -m freehour.review_catalogue "draft/activities.csv"` on a **complete** proposed catalogue.
Keep the bundled files unchanged, or pass `--baseline "prior.csv"` for a saved copy of the previous CSV.
The baseline uses the bundled vocabulary. Pass `--vocabulary "draft/tags.json"` to validate the draft against
proposed tags. This command compares activity records only and never writes to the CSVs or database.

The report compares validated rows by ID. It prints additions, removals, changed fields and the counts matching
Free, Step-free, Screen-free, Low-carbon and all four together. It ignores row order and the order of weather,
season, time and company lists. Check each **REVIEW** entry even if totals stay the same. Confirm the source,
check date and reason for a removal or a change to an existing title, cost, step-free, screen or low-carbon flag,
setting, season or weather rule. A title change may indicate an ID reused for a different activity.

The command returns 1 for unreadable or invalid data and 0 for a completed review. Add `--fail-on-impact`
to return 3 when any **REVIEW** entry exists. An alert requests human review of the change. The tool cannot
verify venue access or prices, and it does not migrate saved profiles or ratings.

## Simulated ratings
`freehour/synthetic.py::generate` creates ratings from its explicit persona rules. Its default
configuration uses NumPy's random generator with seed 2026 and 300 users. Each user combines a primary persona
with weight 0.7 and a secondary persona with weight 0.3, plus preference noise. For the published catalogue each rates 12–45 distinct
activities sampled with probabilities determined by tag affinity and simulated exposure. Tag affinity, energy,
budget sensitivity and simulated activity quality determine the rating, with added noise and rounding to 1–5.
The parameters define the development simulation.

The supplied files yield 8,505 ratings, mean 3.467137 and density `8505 / (300 * 180) = 0.1575`.
Calling `generate(load_activities(), load_vocabulary()["tags"])` reproduces the users and ratings with the same
files and software environment. Creation timestamps and the demo password's random salt are generated at import
time and are not part of the simulation result.

## Uses
- **Intended:** recommending free-time activities to students, teaching and evaluating recommender algorithms.
- **Practical use:** the catalogue supports activity discovery. Check current prices, opening times and access
  arrangements with the venue before a visit.
- **Known bias:** the catalogue covers a selected set of activities rather than a representative sample of Wuhan
  venues or student preferences. The simulated ratings depend on the same tags used by content-based methods,
  so offline comparisons measure performance within that simulation. Real-user evaluation is a separate task.

## Distribution and maintenance
- **Declared catalogue licence:** Creative Commons Attribution 4.0 (CC BY 4.0); credit "FreeHour team".
- **Updating:** add or edit a row, run the validator, open a pull request (see `HANDOVER.md`, Catalogue changes).
  Rebuild a disposable database with `python run.py --reset`; simulated users are regenerated from seed 2026.
- **Version:** catalogue v2 (180 activities), vocabulary v1.3.
- **CSV SHA-256:** `a66c0447843a9b570a90672561d37c4a868c729b74019256dab8069bd67a060f`.
- **Vocabulary SHA-256:** `7a2e3d159cea8e30b1d1b135acb7ef0cc954fc296df362143925a28f1da31648`.

Gebru, T. et al. (2021) 'Datasheets for datasets', *Communications of the ACM*, 64(12), pp. 86-92.
