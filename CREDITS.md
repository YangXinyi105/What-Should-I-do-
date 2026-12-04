# Credits and licences

## Project files
- **Source code** (Python, JavaScript, CSS except where noted below) - MIT License, see `LICENSE`.
- **Activity dataset** (`freehour/data/activities.csv`, `tags.json`) - written by the FreeHour team, released under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Prices and opening details are approximate.

## Interface components from Uiverse.io (MIT License)
All Uiverse elements are published under the MIT License. We adapted them (prefixed class names, FreeHour colours,
keyboard-accessible inputs, generalised to any number of options) in `freehour/static/css/uiverse.css`.

| Component in FreeHour | Uiverse element | Author |
|---|---|---|
| Primary "space" button | https://uiverse.io/StealthWorm/spotty-horse-48 | thierry |
| "Learn more" arrow button | https://uiverse.io/cssbuttons-io/massive-mayfly-74 | cssbuttons.io |
| Heart (like) checkbox | https://uiverse.io/catraco/plastic-moth-91 | Catraco |
| Bookmark (save) checkbox | https://uiverse.io/Galahhad/mighty-warthog-42 | Galahad |
| Animated star rating | https://uiverse.io/SelfMadeSystem/selfish-starfish-40 | SelfMadeSystem |
| Glass segmented control | https://uiverse.io/chase2k25/slimy-chipmunk-97 | chandu.exe |
| Sun/moon toggle switch | https://uiverse.io/satyamchaudharydev/shy-earwig-18 | satyam |
| "finding [words]" loader | https://uiverse.io/kennyotsu/fresh-lizard-20 | kotsu |
| Underline input with letter wave | https://uiverse.io/liyaxu123/warm-eel-62 | liyaxu123 |
| Glowing orb | https://uiverse.io/andrew-manzyk/young-walrus-64 | Andrew Manzyk |

The upstream collection carries the notice “Copyright (c) 2023 Uiverse.io”. The MIT permission, conditions and warranty text is included in `LICENSE` and applies to these adapted elements with the upstream notice and component credits above. [Uiverse Galaxy licence](https://github.com/uiverse-io/galaxy/blob/main/LICENSE)

## Background videos from MotionSites
The optional video scenes reference “Animated Backgrounds” from [MotionSites](https://motionsites.ai/backgrounds). The application starts with a locally rendered particle background. Selecting a video scene in the footer streams media from the provider’s CDN. The package contains no video files. Check the project’s rights to the chosen scenes before distributing an external release. [Provider terms](https://motionsites.ai/terms)

## Visual inspiration
The dark, glowing, particle-filled mood, the pill-shaped navigation and the v3.0 palette (near-black, a teal light
source and warm amber highlights, with slow eased motion) were inspired by [Active Theory](https://activetheory.net).
The particle field, colours and layout are implemented in the project source; no code or assets were copied.

## Libraries
Flask (BSD-3-Clause), NumPy (BSD-3-Clause), scikit-learn (BSD-3-Clause), Matplotlib (PSF-based), pytest (MIT). Playwright (Apache-2.0) is used for development tests.

## Revision assistance
AI assistants (Codex and Claude) were used for code review, test hardening, the v3.0 interface refresh, document
editing and package verification, and in v4.0 for the feedback round-trip fix and its regression tests. The original v4.0 credits attribute review of those changes to the responsible team members.

Codex assisted with the 4.1 review build, including code changes, regression tests and local verification. This entry records the assistance separately from the team’s historical contribution records.

In v4.2 the project implements the user-specified per-candidate confidence formula, with Codex assistance for integration, regression tests and the controlled comparison.

Claude assisted with the illustrated guides in `docs/` (architecture, API, testing, user guide, product tour, evaluation results, project process and the Chinese quick-start). It drafted them from the team's own screenshots, diagrams and presentation slides and checked them against the 4.2.0 code and the published `metrics.json`. The images in `docs/images/` are reduced copies of that team material.
