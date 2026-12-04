# FreeHour product tour (v4.2.0)

This tour shows every FreeHour screen in a real browser and explains what you see, why it behaves that way, and which
part of the code is responsible. It pairs with [`USER_GUIDE.md`](USER_GUIDE.md), which is the step-by-step manual.

The screenshots were taken from release 4.2.0 (`732f64b`) at 1920 × 1080 in Chromium. They show a fresh personal test
account, `alex_student`, and the shared `demo` account. No real student data appears. The images in
[`images/screens/`](images/screens/) are reduced to 1600 px wide.

| Part | Screens |
|---|---|
| [1. Getting started](#1-getting-started) | Sign-in, consent, interests, quick ratings |
| [2. Discover](#2-discover) | Situation panel, results, "Why this?", relaxation, Surprise me, personalisation off |
| [3. Feedback](#3-feedback) | Not for me with Undo, Done it |
| [4. Explore](#4-explore) | Catalogue, activity detail |
| [5. Profile](#5-profile) | Privacy controls and interest tags |
| [6. Transparency pages](#6-transparency-pages) | How it works, Insights |
| [7. The demo account and phones](#7-the-demo-account-and-phones) | Collaborative evidence, mobile layout |

---

## 1. Getting started

### 1.1 Sign in, create an account or try the demo

![Landing page with the sign-in form and the "Try the demo account" button](images/screens/01-sign-in.jpg)

The landing page is the `#/login` route of the single-page app (`viewLogin` in `freehour/static/js/app.js`).

- **Sign in** and **Create account** share one form. Usernames have 3-20 letters, numbers or underscores, and
  passwords at least 8 characters. Both rules are checked in the browser and again on the server
  (`/api/register`).
- **Try the demo account** signs in to a shared, ready-made profile (`/api/demo`). The demo's history is visible to
  everybody who uses it, so the page recommends a personal account for private use.
- Five wrong passwords lock an account for five minutes. The counter is stored in the `login_failures` table, so
  restarting the server does not reset it.
- The animated background is drawn locally (`background.js`). Video scenes are only downloaded if you pick one from
  the **Scene** menu in the footer.

### 1.2 Setup step 1: your choice

![Setup step 1: choose whether FreeHour may personalise suggestions](images/screens/02-setup-consent.jpg)

Personalisation is **opt-in**. A new account is created with `personalised = 0`, and nothing about your interests is
stored until you agree here.

- **Yes, personalise** continues to the interest and preference steps.
- **No thanks** finishes setup straight away. FreeHour stores no interests, preferences or ratings and shows popular
  activities that fit your situation. You can switch personalisation on later in Profile.

This consent step comes from the privacy-by-design goal in the requirements (see
[`PROJECT_PROCESS.md`](PROJECT_PROCESS.md#3-from-goals-to-evidence)).

### 1.3 Setup step 2: interests (optional)

![Setup step 2: up to 15 interest tags grouped by theme](images/screens/03-setup-interests.jpg)

The 61 tags from `freehour/data/tags.json` are grouped into themes. You can choose **up to 15**, or none:
*"Choose up to 15 interest tags or continue without them."* The server rejects a 16th tag with
`400 Choose up to 15 different interest tags`.

Each chosen tag is stored in `user_tags` with source `quiz`. It becomes the starting point of your content-based
taste vector. Without tags, that vector is built from your preferences and later from your ratings and reactions.

### 1.4 Setup step 4: tried any of these?

![Setup step 4: optional 1-5 star ratings for well-known activities](images/screens/04-setup-quick-ratings.jpg)

Step 3 (not shown) asks for your usual energy level, indoor or outdoor preference and budget. These preferences only
nudge the ranking; they never hide an activity.

Step 4 offers eight well-known activities to rate from 1 to 5 stars. Every rating is **optional**. Ratings help in
two ways:

- They move the content-based taste vector towards activities like the ones you enjoyed.
- They give the collaborative filter evidence. A user who has rated nothing has `n = 0`, so the collaborative weight
  is exactly zero and the first suggestions rely on content and popularity.

---

## 2. Discover

### 2.1 Describe your situation

![Discover: the "Right now" panel with time, budget, company, energy, weather and time of day set](images/screens/05-discover-context.jpg)

The left-hand panel holds the **context** sent with every `POST /api/recommendations`. It covers time available,
budget, company, energy, weather, time of day, three filters (low-carbon first, less screen time, step-free only),
"include things I've done", and the **Familiar ↔ Surprise me** slider.

- The default season and time of day follow Wuhan time (UTC+8), whatever the computer's own time zone.
- The panel keeps its values while you switch pages but resets when the page is reloaded. It is not stored on the
  server.

### 2.2 Six ideas for right now

![Discover results: six recommendation cards, each with a match score, attributes and reasons](images/screens/06-discover-recommendations.jpg)

**Find something to do** returns up to six cards. Each card shows:

| Element | Meaning |
|---|---|
| Category and title | From the catalogue row in `activities.csv` |
| **Match / 100** ring | `round(100 × final score)`: taste relevance × situation fit, before the list is re-ordered for variety |
| Chips | Duration, cost, indoor/outdoor, energy, step-free, low-carbon |
| Reasons (up to three) | For example "Matches your interests: #photography", "Because you enjoyed …", "Fits your 2 h". A dataset average is quoted only when the activity has at least five ratings averaging 3.5★ or more, and it always says that it includes simulated or demo ratings |
| ♥ 🔖 👎 ✓ | Like, save, not for me, done it (see [section 3](#3-feedback)) |

**Show more ideas** sends the IDs already on screen as `exclude`, so the next batch never repeats a card.

### 2.3 "Why this?": the score, opened up

![The "Why this?" panel with signal bars and the collaborative-filtering evidence](images/screens/07-why-this-breakdown.jpg)

"Why this?" turns the ranking into numbers on a 0-100 scale: *Your interests* (content-based), *Item-based CF*,
*Popularity for your interests* and *Fits right now*. With personalisation on, it also shows the **collaborative
share** that this card actually used, and the evidence behind it.

Here the new account has rated or reacted to only three activities, and none of them is similar enough
(similarity ≥ 0.15) to this candidate. The panel therefore reports *Supporting neighbours: 0 of 3* and a
**collaborative share of 0 %**: the card is ranked by content and popularity alone. This behaviour is new in v4.2.0.
Earlier versions gave every candidate the same collaborative weight, even candidates with no related history.
Compare it with the demo account in [section 7](#71-collaborative-evidence-on-the-demo-account).

### 2.4 When nothing fits exactly: honest relaxation

![A banner explaining which soft rules were relaxed for a 30-minute, free, rainy date](images/screens/10-relaxation-banner.jpg)

This situation (30 minutes, free, on a date, rainy) is deliberately hard. `context.candidates()` applies the rules in
two groups:

- **Hard rules, never relaxed:** budget, weather safety, season, and step-free access when it is requested.
- **Soft rules, relaxed in order:** time of day → duration (up to 150 % of the time available) → company →
  indoor/outdoor. A rule is relaxed only while fewer than six unseen activities fit.

The banner names only the rules that a returned card actually needed relaxed. FreeHour never claims a perfect fit it
does not have, and it never breaks your budget. The test `test_relaxation_explains_itself_but_never_breaks_budget`
protects this behaviour.

### 2.5 Surprise me: the exploration pick

![With the slider towards "Surprise me", the last card is an exploration pick from a less explored category](images/screens/11-surprise-me.jpg)

Moving the slider towards **Surprise me** does two things:

1. **MMR re-ranking** puts more weight on variety, using λ = 1 − 0.6 × surprise. Each new card is chosen by
   `λ × relevance − (1 − λ) × max similarity to cards already picked`.
2. At surprise ≥ 0.5, for a personalised user with more than six candidates, the **last card** is swapped for an
   activity from the category you have explored least, and it is labelled *something different*. Here that is
   "Sketch in the park".

This implements user story U11, "be surprised with something outside my usual taste".

### 2.6 Personalisation off: popular mode

![With personalisation off, an amber banner explains that the list shows popular ideas that fit the situation](images/screens/15-personalisation-off.jpg)

After **Personalised recommendations** is switched off in Profile, the recommender ignores tags, ratings and likes
and ranks the eligible activities by Bayesian-average popularity. The hard rules and the situation still apply.

- The amber banner says so and links back to Profile.
- The reasons change to "Aggregate popularity (personalisation is off)", the dataset average, and the time fit.
- Your history is **kept**, so switching personalisation back on restores your profile exactly.

This is user story U7, "switch personalisation off and still get useful ideas".

---

## 3. Feedback

### 3.1 Not for me, with Undo

![The card disappears and a toast offers Undo](images/screens/08-not-for-me-undo.jpg)

👎 **Not for me** stores `reaction = dislike`. The card leaves the list, its tags lose 0.1 each, and the activity is
hidden from personalised suggestions. The toast's **Undo** restores the previous state, and so does the Undo button
in Profile → *Marked "not for me"*.

Undo is exact because tag weights are **recomputed** from the stored rows on every read, not adjusted in place. The
26 tests in `tests/test_feedback.py` check these round trips: like, dislike and save, repeats, every order of
actions, and ratings.

### 3.2 Done it: rate it

![The star-rating dialog that opens from "Done it"](images/screens/09-done-it-rating.jpg)

✓ **Done it** opens a 1-5 star dialog. You can rate with the keyboard as well as the mouse; the Playwright test
checks this. The rating is stored in `ratings` with source `user`, and it:

- moves each tag of the activity by `0.05 × (rating − 3)`, so 5★ adds 0.1 and 1★ subtracts 0.1;
- increases `rating_revision` through a trigger, so the collaborative model is refitted on the next read;
- removes the activity from future suggestions unless "include things I've done" is on.

Removing the rating in Profile reverses all three effects.

---

## 4. Explore

### 4.1 The whole catalogue

![Explore: all 180 activities with search, a category filter and sort by top rated](images/screens/12-explore-catalogue.jpg)

Explore lists all 180 activities from the team-built Wuhan catalogue. You can search titles, descriptions and tags,
filter by one of the 10 categories, and sort by top rated, shortest, cheapest or A-Z. The star shown on each card is
the dataset average, which includes the simulated ratings.

### 4.2 Activity detail

![Detail dialog for "Board-game café evening" with chips, tags, timing, company, location and ratings](images/screens/13-explore-detail.jpg)

Clicking a card opens its full catalogue row:

- **Chips**: duration (3 h), cost (¥50), setting (indoor), energy (chill), step-free, low-carbon.
- **Tags**: `#board-games`, `#meet-people`. These feed the TF-IDF content features.
- **When / Seasons / Good with / Where / Avoid when**: the fields the context engine uses for its hard and soft rules.
- **Aggregate rating**: "4.1 from 94 ratings (includes simulated ratings)", labelled honestly.
- **Your rating**, ♥, 🔖 and *Not for me*: the same feedback as on Discover cards.

---

## 5. Profile

![Profile: account card, privacy controls, interest tags with sources and weights, saved, liked and rated activities](images/screens/14-profile.jpg)

Profile is where a student controls their data, as user stories U8 and U9 and the privacy goals require.

| Panel | What it shows and does |
|---|---|
| **Account** | Username and account type (personal or the shared demo) |
| **Privacy controls** | The personalisation switch; **Download my data (JSON)** (`GET /api/profile/export`); **Delete my account and all data** (`DELETE /api/profile`), which needs typing `DELETE` and cascades through every table. The shared demo has no delete button |
| **Your interest tags** | Each tag's weight bar and source: `quiz` from setup, `feedback` learnt from likes and ratings, `manual` added here. Deleting a tag stores it as `removed`, so it is never added back automatically |
| **Saved for later / Liked / Your ratings / Marked "not for me"** | Every piece of feedback, each with its own Unlike, Remove or Undo |

---

## 6. Transparency pages

Both pages are public, so a visitor can see how FreeHour works before creating an account.

### 6.1 How it works

![How it works: six numbered steps from situation filtering to explanation](images/screens/16-how-it-works.jpg)

The six numbered steps explain the algorithm in plain language and match the code one-to-one:

1. **Filter by situation**: `context.py`.
2. **Your interests**: TF-IDF content filtering in `content.py`.
3. **Related activities**: item-based CF neighbours with similarity ≥ 0.15 in `collaborative.py`.
4. **Confidence-weighted hybrid**: the collaborative share
   `0.30 × n/(n + 8) × mean similarity of supporting neighbours × coverage`, in `hybrid.py`.
5. **Rank and diversify**: 10 % popularity, context fit and MMR.
6. **Explain**: every card's reasons and "Why this?".

Further down the page, *What data is used, and what is not* lists each kind of stored data, why it is needed and how
the student controls it. A credits section names the third-party material.

### 6.2 Insights: data

![Insights: dataset tiles and the activities-per-category bars](images/screens/17-insights-dataset.jpg)

The tiles are computed **live** from the database: 180 activities, 10 categories, 61 interest tags, 8,518 ratings,
300 simulated users and 85 free activities. Simulated users, registered accounts and the demo account are counted
separately, so simulated data is never presented as real use. The bars show that the catalogue is balanced: 14 to 20
activities in each category.

### 6.3 Insights: offline evaluation

![Insights: the offline evaluation table for seed 2026 and the evaluation charts](images/screens/18-insights-evaluation.jpg)

Below the tiles, Insights reads the published `evaluation/results/metrics.json`. It shows the held-out evaluation for
seed 2026 (K = 10, 277 evaluated users) with a star on the best value in each column, followed by the four evaluation
charts. If the report is missing or only partly filled in, the live tiles still appear (PR #5). The numbers are
explained in [`EVALUATION_RESULTS.md`](EVALUATION_RESULTS.md).

---

## 7. The demo account and phones

### 7.1 Collaborative evidence on the demo account

![Demo account "Why this?": collaborative share 1.08 %, 2 of 12 neighbours, coverage 16.67 %, mean similarity 0.360, history factor 0.600](images/screens/19-demo-cf-evidence.jpg)

The demo account has more history, so this card has real collaborative evidence. The panel shows every input of the
v4.2.0 weight formula:

| Shown | Value | Meaning |
|---|---|---|
| History factor `n/(n + 8)` | 0.600 | The demo has rated or reacted to `n = 12` activities: 12 / 20 = 0.6 |
| Supporting neighbours | 2 of 12 | Two of those 12 activities have item-item similarity ≥ 0.15 with this card |
| Coverage | 16.67 % | 2 / 12 |
| Mean similarity | 0.360 | The average similarity of the two supporting neighbours |
| **Collaborative share** | **1.08 %** | 0.30 × 0.600 × 0.360 × 0.1667 = 0.0108 |

The share is small on purpose. The collaborative model is trained on simulated ratings, so FreeHour trusts it only
in proportion to how much related evidence the user has. Across the whole offline evaluation, the mean collaborative
weight under the new rule is about 0.8 %, compared with about 29.5 % under the previous single-weight rule (see
[`EVALUATION_RESULTS.md`](EVALUATION_RESULTS.md#4-how-much-does-collaborative-filtering-contribute)).

### 7.2 On a phone

<img src="images/screens/20-mobile-cards.jpg" alt="Mobile layout: recommendation cards stacked in one column" width="320">

At phone width the layout becomes a single column: the situation panel and the result cards are stacked one above
the other. The banner states the size of the candidate pool ("Selected from 32 matching activities using your
interests, activity ratings and aggregate ratings."), and each card keeps its reasons and "Why this?". The Playwright
regression drives WebKit at 390 × 844 to check the phone journey, including keyboard star rating (user story U13).
