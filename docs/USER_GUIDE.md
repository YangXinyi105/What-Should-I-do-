# FreeHour user guide (v4.2.0)

A walk through every screen of FreeHour, written for testers, markers and anyone using the app for the first time.
For annotated screenshots of each step, see [`PRODUCT_TOUR.md`](PRODUCT_TOUR.md).

![User journey and feature map: landing, setup wizard, and the five signed-in pages](images/diagrams/user-journey.png)

*The whole app on one page. New accounts go through the four-step setup wizard (left). Every signed-in page is in
the top bar (right). Feedback buttons appear on every card and in the Explore detail dialog, and every choice is
listed again in Profile, where it can be undone. "How it works" and "Insights" are public.*

## 0. Starting the app

- **Windows:** double-click `双击启动FreeHour.bat`. The first start creates a local `.venv` and installs the pinned
  packages; FreeHour then opens in your browser.
- **Any system:** `python -m pip install -r requirements.txt`, then `python run.py` and open http://127.0.0.1:5000.
  Use `python run.py --port 5050` if port 5000 is busy.

The first start creates `instance/freehour.db` with the 180 activities, 300 simulated users and the shared demo account.

## 1. Signing in

| Option | When to use it |
|---|---|
| **Sign in** | You already have an account |
| **Create account** | Choose a username of 3-20 letters, numbers or underscores (not `demo`) and a password of at least 8 characters |
| **Try the demo account** | A ready-made profile with interests, ratings and a few likes and saves; best for a quick look |

The demo account (`demo` / `freehour-demo`) is shared: its preferences and history are visible to everyone else who
uses it, and it cannot be deleted. Create a personal account to keep your own profile private. After five wrong
passwords, an account is locked for five minutes (also after a server restart).

## 2. First-time setup (four steps)

1. **Your choice.** Decide whether FreeHour may personalise suggestions. Both choices work. "No thanks" finishes setup
   straight away: FreeHour stores no interests, preferences or ratings and shows popular ideas that fit your
   situation. You can switch personalisation on later in Profile.
2. **Interests (optional).** Choose up to 15 interest tags, grouped by theme (for example `#museums`,
   `#street-food`, `#photography`), or continue without any. Chosen tags become your starting profile; you can edit
   them later in Profile. Without tags, suggestions start from your preferences, ratings and popular activities.
3. **Preferences.** Usual energy level (chill, moderate, active or no preference), indoors or outdoors, and a typical
   budget (free, up to ¥50, up to ¥150 or any). These only nudge the ranking; they never hide anything.
4. **Tried any of these? (optional).** Rate a few well-known activities from 1 to 5 stars. Ratings help the
   collaborative part of the recommender. Skip the ones you have not done.

## 3. Discover: what should I do right now?

The left panel describes your situation. It is kept while you move between pages and resets when you reload.

| Control | Choices |
|---|---|
| Time available | 30 min, 1 h, 2 h, 4 h, a whole day |
| Budget | Free, ¥50, ¥150, any |
| Who with | Solo, friends, date, family |
| Energy | Chill, mid, active, any |
| Weather | Sunny, cloudy, rainy, hot, cold |
| Time of day | Morning, afternoon, evening, night (the default follows Wuhan time) |
| Switches | Low-carbon first, less screen time, step-free only, include things I've done |
| Familiar ↔ Surprise me | How varied the list should be |

Press **Find something to do** for up to six ideas. **Show more ideas** fetches more without repeating earlier ones.

### Reading a recommendation card

- **Match / 100**: the relevance score for your taste and situation, before the list is re-ordered for variety.
- **Reasons**: up to three short explanations, such as "Matches your interests: #museums", "Because you enjoyed
  ...", "Stays dry on a rainy day" or "Fits your 2 h". A dataset average is quoted only when enough ratings exist;
  it includes simulated and demo ratings.
- **Why this?** opens the rest of the reasons and the ranking signals on a 0-100 scale: *Your interests*
  (content-based), *Item-based CF*, *Popularity for your interests* and *Fits right now*. With personalisation on, it
  also shows the **collaborative share** used for this card and the evidence behind it: how many of the activities
  you rated or reacted to are similar enough to this one, their coverage and mean similarity, and the history factor
  `n/(n + 8)`. With little feedback the share is small or zero, and the card relies on your interests.
- A card labelled **something different** is an exploration pick from a category you have not explored much. It can
  appear when the slider is towards "Surprise me".

### Banners above the results

- **Relaxed rules**: when fewer than six unseen activities match exactly, FreeHour relaxes time of day, then time
  available (up to 50% longer), then company, then indoor/outdoor, and names the rules it actually needed. Budget,
  weather safety, season and accessibility are never relaxed.
- **Personalisation is off**: the list shows popular activities that fit your situation.
- **Nothing fits**: try a longer time window, a bigger budget or different weather.

### Giving feedback

| Button | Effect | Undo |
|---|---|---|
| ♥ Like | Strengthens the activity's tags in your profile | Click again |
| 🔖 Save | Keeps the activity in Profile → Saved for later | Click again, or Remove in Profile |
| 👎 Not for me | Hides the activity from personalised suggestions and weakens its tags | **Undo** in the message restores the previous state, or Undo in Profile |
| ✓ Done it | Rate it from 1 to 5 stars; rated activities are not suggested again unless "include things I've done" is on | Remove the rating in Profile |

Every piece of feedback can be undone, and undoing it restores your profile exactly as it was. If the page reports
that the database is busy, try the action again.

![Feedback-learning loop: how each click changes the stored profile and the next recommendations](images/diagrams/feedback-loop.png)

*How feedback is learnt. Each click is stored as a row (`reactions`, `ratings` or `user_tags`). Tag weights are
recomputed from those rows on every read:
`clip(baseline + 0.1 × likes − 0.1 × not-for-me + 0.05 × Σ(rating − 3), 0, 1)`. That is why Undo restores the
profile exactly and why a removed tag never comes back on its own. Likes, bookmarks and "not for me" also act as
implicit ratings (4.5, 4.0 and 1.5) for the collaborative part, and a star rating overrides them. The table on the
right lists the effect of every action.*

## 4. Explore

Browse all 180 activities. Search by title, description or tag, filter by category and sort by top rated, shortest
first, cheapest first or A-Z. Click an activity for details (times, seasons, who it suits, where it is, weather to
avoid), its dataset rating, and to rate, like, save or hide it.

## 5. Profile: you are in control

| Section | What you can do |
|---|---|
| Privacy controls | Switch personalised recommendations on or off (history is kept); download your data as JSON; delete a personal account and all its data permanently |
| Your interest tags | See each tag's weight and where it came from (`quiz` from setup, `manual` added by you, `feedback` learnt from likes and ratings); delete a tag or add one |
| Removed tags | Tags you deleted are never added back automatically; click one to restore it |
| Saved for later | Your bookmarked activities |
| Your ratings | Every star rating, with a button to remove it |
| Marked "not for me" | Hidden activities, with Undo |

Deleting an account removes the account, tags, ratings and reactions immediately; it cannot be undone. The shared
demo account has no delete button.

## 6. How it works and Insights

These two pages are open to everyone, signed in or not.

- **How it works** explains in plain language how FreeHour filters by situation, ranks by taste, keeps the list
  varied and explains each pick, and how the simulated users are used.
- **Insights** shows live statistics about the catalogue and accounts (simulated, registered and demo counted
  separately) and the published offline evaluation with its charts. If the evaluation report is missing, the live
  statistics still appear.

## 7. Tips and common questions

- **The same ideas keep appearing.** Move the slider towards "Surprise me", change the situation, or use
  "Not for me" on ideas you do not want.
- **Nothing fits.** Budget, weather safety, season and step-free access are strict rules. Widen one of them.
- **"The account changed in another tab".** You signed in as someone else in another tab. Reload the page; FreeHour
  refuses to act on the wrong account.
- **Background.** FreeHour starts with a local particle animation. Video scenes are optional: choosing one in the
  **Scene** menu in the footer streams it from the MotionSites CDN and needs internet.
- **Starting over.** Delete your personal account in Profile and create a new one. To rebuild the whole database
  (all accounts and ratings), stop every running server, back up `instance/`, then run `重置数据并启动.bat` (asks for
  confirmation) or `python run.py --reset`.
