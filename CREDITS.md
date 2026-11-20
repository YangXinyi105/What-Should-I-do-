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

MIT License text for the Uiverse elements: Permission is hereby granted, free of charge, to any person obtaining a
copy of this software and associated documentation files, to deal in the Software without restriction, including
without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the
Software, subject to the condition that the above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.

## Background videos from MotionSites
The six background scenes reference free "Animated Backgrounds" from [MotionSites](https://motionsites.ai/backgrounds):
Misty lake (default from v3.0), Earth at night (added in v3.0), Lone tree, Dreamer, Flower hill and Above the clouds.
`freehour/static/js/background.js` streams the scenes from their CDN URLs. The particle scene provides an offline
alternative and responds to reduced-motion and data-saver settings. Resource terms are linked from the provider.

## Visual inspiration
The dark, glowing, particle-filled mood, the pill-shaped navigation and the v3.0 palette (near-black, a teal light
source and warm amber highlights, with slow eased motion) were inspired by [Active Theory](https://activetheory.net).
The particle field, colours and layout are implemented in the project source; no code or assets were copied.

## Libraries
Flask (BSD-3-Clause), NumPy (BSD-3-Clause), scikit-learn (BSD-3-Clause), Matplotlib (PSF-based), pytest (MIT).

## Revision assistance
AI assistants (Codex and Claude) were used for code review, test hardening, the v3.0 interface refresh, document
editing and package verification, and in v4.0 for the feedback round-trip fix and its regression tests. Every change
was reviewed by the responsible team member. Team members record this assistance under the course policy.
