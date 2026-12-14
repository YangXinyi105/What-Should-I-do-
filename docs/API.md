# FreeHour REST API reference (v4.2.0)

The front end talks to the back end only through this JSON API, so everything the app can do can also be scripted or
tested. All routes are defined in `freehour/app.py`. The summary table in `README.md` lists the endpoints; this
document gives their inputs, outputs and errors.

## 1. Conventions

| Topic | Rule |
|---|---|
| Base URL | `http://127.0.0.1:5000` when started with `python run.py` (the server listens on the loopback interface only) |
| Format | JSON (UTF-8). A request body, when present, must be a JSON **object** of at most 64 KiB |
| Session | Signing in sets the `fh_session` cookie (HttpOnly, SameSite=Lax, 7 days) and rotates any previous token |
| CSRF header | Every `POST`, `PUT` and `DELETE` under `/api/` must include `X-FreeHour: 1`, otherwise `403` |
| Account header | Optional `X-FreeHour-Account: <user id>`. If it does not match the session's account the request is refused with `409` and `{"code": "account_changed"}`; the browser uses this to stop a stale tab acting on another account |
| Caching | API responses carry `Cache-Control: no-store` |
| Errors | `{"error": "<message>"}` with the status codes below |

| Status | Meaning |
|---|---|
| `200` / `201` | Success (`201` only for registration) |
| `400` | Invalid input: malformed or deeply nested JSON, wrong types, unknown choices, out-of-range values |
| `401` | Not signed in, or wrong username or password |
| `403` | Missing `X-FreeHour: 1`, or an action the shared demo account may not perform |
| `404` | Unknown activity, tag, chart or path; demo account unavailable |
| `405` | Method not supported for this URL (the `Allow` header lists the supported ones) |
| `409` | Username taken (including the reserved name `demo`), or account changed in another tab |
| `413` | Request body larger than 64 KiB |
| `429` | Five failed sign-ins for this account within five minutes |
| `503` | Database busy (retry after the `Retry-After` seconds) or storage unavailable |

### Trying the API from a terminal

```bash
# sign in as the demo user and keep the cookie
curl -c cookies.txt -H "X-FreeHour: 1" -X POST http://127.0.0.1:5000/api/demo

# ask for recommendations for a rainy two-hour evening with friends, budget 50 CNY
curl -b cookies.txt -H "X-FreeHour: 1" -H "Content-Type: application/json" \
     -d '{"context": {"minutes": 120, "budget": 50, "company": "friends", "weather": "rainy", "time_of_day": "evening"}}' \
     http://127.0.0.1:5000/api/recommendations
```

## 2. Objects

**User**

```json
{"id": 301, "username": "demo", "onboarded": true, "personalised": true,
 "prefs": {"energy": 2, "setting": "any", "budget": "medium"}, "demo": true}
```

`demo` is `true` only for the verified shared demo account.

**Activity** (one row of `freehour/data/activities.csv`, with shorthands expanded)

| Field | Type | Example |
|---|---|---|
| `id`, `title`, `emoji`, `category`, `description` | number / text | `1`, `"Cycle the East Lake Greenway"`, `"outdoors"` |
| `tags` | list of tags from `tags.json` | `["cycling", "lakes", "nature", "photography"]` |
| `cost_cny`, `duration_min`, `energy` | whole numbers | `30`, `180`, `3` (1 chill .. 3 active) |
| `setting` | `indoor`, `outdoor` or `either` | `"outdoor"` |
| `social`, `times`, `seasons`, `avoid_weather` | lists | `["solo", "friends", "date"]` |
| `location` | `campus`, `nearby`, `home`, `city` or `daytrip` | `"city"` |
| `accessible`, `eco`, `screen` | booleans | step-free, low-carbon, involves a screen |

When returned by the API, an activity usually also carries:

- `state`: the signed-in user's `{"reaction": "like" | "dislike" | null, "saved": bool, "rating": 1-5 | null}`
- `stats`: the dataset rating `{"ratings": 42, "average": 4.12}` (includes simulated and demo ratings;
  `average` is `null` with no ratings)

**Context** (the user's situation; every field is optional)

| Field | Allowed values | Default |
|---|---|---|
| `minutes` | number, clamped to 10-1440 | `120` |
| `budget` | maximum spend in CNY, clamped to 0-100000 (100000 means any) | `100000` |
| `company` | `solo`, `friends`, `date`, `family` | `solo` |
| `energy` | `0` (no preference), `1` chill, `2` mid, `3` active | `0` |
| `weather` | `sunny`, `cloudy`, `rainy`, `hot`, `cold` | `sunny` |
| `time_of_day` | `morning`, `afternoon`, `evening`, `night` | current Wuhan time (UTC+8) |
| `season` | `spring`, `summer`, `autumn`, `winter` | current Wuhan month |
| `setting` | `indoor`, `outdoor`, `any` | `any` |
| `adventurous` | number 0-1 ("familiar" to "surprise me") | `0.3` |
| `accessible_only`, `prefer_eco`, `limit_screen`, `include_done` | `true` / `false` | `false` |

Unknown choices, booleans given as text and non-finite numbers are rejected with `400`.

## 3. Accounts

### `POST /api/register`
Body: `{"username": "alex_01", "password": "at-least-8-chars"}`. Usernames are 3-20 letters, numbers or underscores;
`demo` is reserved. Returns `201 {"user": User}` and sets the session cookie. The new account has
`personalised: false` until the user opts in during setup. Errors: `400`, `409`.

### `POST /api/login`
Body: `{"username": "...", "password": "..."}`. Returns `{"user": User}` and sets the cookie. Errors: `401` wrong
username or password, `429` after five failures. The failure counter is stored in SQLite, so it survives a restart
and expires after five minutes.

### `POST /api/demo`
No body. Signs in to the shared demo account. `404` if the database has no verified demo account.

### `POST /api/logout`
Ends the session and clears the cookie. Returns `{"ok": true}`.

### `GET /api/me`
Returns `{"user": User}` for the current session, or `401`.

## 4. Setup and catalogue

### `GET /api/meta`
Public. Returns the app version, the current user (or `null`), the tag groups and categories from `tags.json`, the
activities offered for quick ratings and the default season and time of day:

```json
{"version": "4.2.0", "user": User, "tag_groups": [...], "categories": {...},
 "quick_rate": [Activity, ...], "defaults": {"season": "winter", "time_of_day": "evening"}}
```

### `POST /api/onboarding`
Signed in. Saves the result of the four-step setup.

```json
{"consent": true,
 "tags": ["museums", "history", "street-food"],
 "prefs": {"energy": 1, "setting": "any", "budget": "low"},
 "ratings": {"41": 5, "61": 4}}
```

- `consent` is required and must be `true` or `false`. With `false`, tags, preferences and ratings must be empty,
  personalisation stays off and no preferences are stored.
- Tags must exist in the current catalogue; duplicates are saved once and at most 15 different tags are accepted.
  They replace any earlier tags.
- `prefs.energy` is `1`, `2`, `3` or `null`; `setting` is `indoor`, `outdoor` or `any`; `budget` is `free`, `low`,
  `medium` or `any`.
- `ratings` maps activity IDs to whole numbers 1-5.
- Any invalid value rejects the whole request; nothing is written.

Returns `{"user": User}` with `onboarded: true`.

### `GET /api/activities`
Public. Returns `{"activities": [Activity, ...]}` for all 180 activities, with `state` filled in when signed in.

### `GET /api/activities/<id>`
Public. Returns `{"activity": Activity}` or `404`.

## 5. Recommendations

### `POST /api/recommendations`
Signed in. Body: `{"context": Context, "exclude": [12, 40, ...]}`. `exclude` lists activities already shown (the
"Show more ideas" button sends everything shown so far); every ID must exist, duplicates are ignored.

```json
{
  "mode": "personalised",
  "alpha": 0.167,
  "relaxed": ["time of day"],
  "candidates": 37,
  "items": [
    {
      "activity": Activity,
      "match": 74,
      "exploration": false,
      "reasons": ["Matches your interests: #museums, #history", "Fits your 2 h (takes about 1.5 h)", "Stays dry on a rainy day"],
      "components": {
        "content": 0.912, "collaborative": 0.644, "popularity": 0.71, "context": 0.95,
        "cf_weight": 0.015, "neighbour_strength": 0.45, "neighbour_coverage": 0.2,
        "neighbour_confidence": 0.09, "valid_neighbours": 2, "data_confidence": 0.556, "rated_items": 10
      }
    }
  ],
  "context": Context
}
```

| Field | Meaning |
|---|---|
| `mode` | `personalised`, or `popular` when personalisation is off |
| `alpha` | User-level ceiling of the collaborative share: `0.3 * n / (n + 8)`, before neighbour support |
| `relaxed` | Soft rules that a returned item actually needed relaxed; empty when everything fitted |
| `candidates` | Unseen activities that fit the situation after filtering |
| `items` | Up to six cards; fewer, or none, when not enough activities fit |
| `match` | Relevance score (0-100) after context weighting, **before** diversity re-ranking |
| `exploration` | `true` for the "something different" pick from the least-explored category |
| `components.content`, `collaborative`, `popularity`, `context` | Ranking signals shown in "Why this?"; `popularity` is personalised by co-liked activities |
| `components.cf_weight` | The collaborative share actually used for this activity |
| `components.valid_neighbours`, `rated_items` | Rated activities with retained similarity >= 0.15 to this one, out of all rated or reacted activities |
| `components.neighbour_strength`, `neighbour_coverage`, `neighbour_confidence` | Mean valid similarity, coverage and their product |
| `components.data_confidence` | History factor `n / (n + 8)` |
| `context` | The validated context actually used, including defaults |

The evidence fields are `null` when personalisation is off. Already-rated and "not for me" activities are never
suggested unless `include_done` is set (rated ones) or the reaction is undone. Budget, weather safety, season and
accessibility are never relaxed.

## 6. Feedback and ratings

### `POST /api/feedback`
Body: `{"activity_id": 44, "action": "like"}`. Actions: `like`, `unlike`, `dislike` ("not for me"), `undislike`,
`save`, `unsave`. Repeating an action changes nothing; a reaction and a bookmark change independently. Returns
`{"state": {...}}` for that activity. When both the reaction and the bookmark are cleared, the stored row is removed.

### `POST /api/ratings`
Body: `{"activity_id": 44, "rating": 4}` with a whole number 1-5 (`4.0` and `"4"` are accepted, `4.5` and `true`
are not). Returns `{"state": {...}, "stats": {...}}`. Rating again replaces the earlier rating.

### `DELETE /api/ratings/<id>`
Removes the user's rating of that activity. Returns `{"ok": true}`; `404` for an unknown activity.

Likes, dislikes and ratings shift the effective weights of the activity's tags; removing the feedback removes its
contribution exactly (see `docs/ALGORITHM.md`). A rating change is picked up by the collaborative model on the next
recommendation request.

## 7. Profile and privacy

### `GET /api/profile`
Returns `user`, `tags` (effective interest tags with `weight` and `source`), `removed_tags`, and the lists `saved`,
`liked`, `disliked` and `rated`.

### `PUT /api/profile/tags`
Body: `{"tag": "photography", "weight": 0.8}`. Adds, restores or re-weights a tag (weight clamped to 0.05-1.0,
default 1.0). The tag must exist in `tags.json`. Returns the profile.

### `DELETE /api/profile/tags/<tag>`
Marks the tag as removed; later likes and ratings will not add it back. `404` for an unknown tag. Returns the profile.

### `PUT /api/profile/settings`
Body: `{"personalised": false}`. Turns personalisation on or off without deleting history. Returns `{"user": User}`.

### `GET /api/profile/export`
Downloads `freehour-<username>.json` with the account (ID, username, creation date, setup and personalisation
status, preferences), stored and effective interest tags, ratings and reactions. Password hashes, salts and session
tokens are never included.

### `DELETE /api/profile`
Body: `{"confirm": "DELETE"}`. Permanently deletes a personal account and, through cascading foreign keys, its tags,
ratings, reactions, sessions and login-failure record. Returns `{"deleted": true}` and clears the cookie. The shared
demo account cannot be deleted (`403`).

## 8. Insights

### `GET /api/insights`
Public. Returns live dataset statistics (activities, tags, categories; simulated, registered and demo users and
ratings counted separately) together with the published offline evaluation:

```json
{"dataset": {...}, "evaluation": {...} | null, "evaluation_status": "ready" | "missing" | "unavailable",
 "charts": ["algorithms.png", ...], "chart_base": "/insights/run-<hex>/"}
```

A missing or unreadable evaluation report does not break the page: `evaluation` is `null` and the live statistics
are still returned.

### `GET /insights/<file>` and `GET /insights/<run>/<file>`
Serve `metrics.json` or one of the four whitelisted charts (`algorithms.png`, `cold_start.png`, `dataset.png`,
`diversity_tradeoff.png`) from the published run, or from a specific `run-<32 hex>` directory. Anything else
returns `404`.
