"""Context-aware pre-filtering, progressive constraint relaxation, and soft re-weighting.

Following contextual pre-filtering (Adomavicius and Tuzhilin, 2011):
1. Hard rules eliminate activities incompatible with the user's immediate situation.
   User-protective constraints (budget ceiling, weather safety, season, step-free
   accessibility) are *never* relaxed.
2. When fewer than `min_results` candidates survive, softer situational constraints
   (`time_of_day`, `duration`, `company`, `setting`) are relaxed one step at a time
   and any constraint actually exceeded by the returned pool is disclosed in the UI.
3. Surviving candidates receive a continuous `soft_score` in `[0, 1]` that nudges
   their final ranking toward activities comfortably suited to the moment.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import math

from ..catalogue import COMPANY, SEASONS, TIMES, WEATHER

# Ordered sequence in which soft situational rules are relaxed when exact matches are scarce.
RELAX_ORDER = ("time_of_day", "duration", "company", "setting")
RELAX_LABELS = {
    "time_of_day": "time of day",
    "duration": "time available (allowing up to 50% longer)",
    "company": "who you are with",
    "setting": "indoor/outdoor preference",
}


def season_for(month):
    """Map calendar month `1..12` to meteorological season (Dec–Feb winter, Mar–May spring, etc.)."""
    return SEASONS[(month % 12) // 3 - 1]


def time_of_day_for(hour):
    """Map 24-hour clock `0..23` into FreeHour's four time-of-day buckets."""
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    if 18 <= hour < 22:
        return "evening"
    return "night"


@dataclass
class Context:
    """Validated snapshot of the user's current free-time situation and filter toggles."""

    minutes: int = 120            # Available free time window in minutes (10..1440)
    budget: int = 100000          # Maximum spend in CNY (100000 represents "any budget")
    company: str = "solo"         # Social group: solo / friends / date / family
    energy: int = 0               # Desired physical intensity: 0 = any, 1 = chill .. 3 = active
    weather: str = "sunny"        # Current weather: sunny / cloudy / rainy / hot / cold
    time_of_day: str = "afternoon"
    season: str = "autumn"
    setting: str = "any"          # Preferred setting: indoor / outdoor / any
    accessible_only: bool = False # Restrict strictly to step-free activities
    prefer_eco: bool = False      # Soft-boost low-carbon activities
    limit_screen: bool = False    # Soft-penalise screen-based activities
    adventurous: float = 0.3      # Diversity/novelty slider: 0.0 = familiar .. 1.0 = surprise me
    include_done: bool = False    # Allow activities the user has already explicitly rated

    @classmethod
    def from_dict(cls, data, now=None, strict=False):
        """Parse and clamp a raw request dict into a `Context` instance.

        When `strict=True` (used by `/api/recommendations`), malformed types raise `ValueError`;
        when `strict=False`, invalid fields fall back safely to defaults. Time-zone-aware clocks
        are converted to Wuhan local time (UTC+8), while naive clocks are treated as Wuhan time.
        """
        # Align default season and time-of-day with Wuhan (UTC+8), regardless of server timezone.
        wuhan = timezone(timedelta(hours=8))
        if now is None:
            now = datetime.now(wuhan)
        elif now.tzinfo is not None:
            now = now.astimezone(wuhan)
        if data is None:
            data = {}
        if not isinstance(data, dict):
            if strict:
                raise ValueError("Context must be an object")
            data = {}

        allowed = {
            "minutes", "budget", "company", "energy", "weather", "time_of_day", "season", "setting",
            "accessible_only", "prefer_eco", "limit_screen", "adventurous", "include_done",
        }
        unknown = sorted(set(data) - allowed)
        if strict and unknown:
            raise ValueError(f"Unknown context field {unknown[0]}")

        def number(key, default, low, high, cast=int):
            try:
                value = data.get(key, default)
                # Reject `bool` explicitly since `isinstance(True, int)` is True in Python.
                if isinstance(value, bool):
                    raise ValueError
                value = float(value)
                if not math.isfinite(value):
                    raise ValueError
                if strict and cast is int and not value.is_integer():
                    raise ValueError(f"Context {key} must be a whole number")
                return cast(min(max(value, low), high))
            except (TypeError, ValueError, OverflowError) as exc:
                if strict:
                    message = str(exc) if str(exc).startswith("Context ") else f"Context {key} must be a finite number"
                    raise ValueError(message) from None
                return default

        def choice(key, allowed, default):
            value = data.get(key, default)
            if isinstance(value, str) and value in allowed:
                return value
            if strict:
                raise ValueError(f"Unknown context {key}")
            return default

        def flag(key):
            value = data.get(key, False)
            if isinstance(value, bool):
                return value
            if strict:
                raise ValueError(f"Context {key} must be true or false")
            return False

        return cls(
            minutes=number("minutes", 120, 10, 1440),
            budget=number("budget", 100000, 0, 100000),
            company=choice("company", COMPANY, "solo"),
            energy=number("energy", 0, 0, 3),
            weather=choice("weather", WEATHER, "sunny"),
            time_of_day=choice("time_of_day", TIMES, time_of_day_for(now.hour)),
            season=choice("season", SEASONS, season_for(now.month)),
            setting=choice("setting", ("indoor", "outdoor", "any"), "any"),
            accessible_only=flag("accessible_only"),
            prefer_eco=flag("prefer_eco"),
            limit_screen=flag("limit_screen"),
            adventurous=number("adventurous", 0.3, 0.0, 1.0, float),
            include_done=flag("include_done"),
        )


def fits(a, ctx, relaxed=frozenset()):
    """Return True if activity `a` satisfies all hard limits and unrelaxed soft constraints."""
    # Non-negotiable guardrails: budget, weather safety, season, and step-free accessibility.
    if a["cost_cny"] > ctx.budget:
        return False
    if ctx.weather in a["avoid_weather"]:
        return False
    if ctx.season not in a["seasons"]:
        return False
    if ctx.accessible_only and not a["accessible"]:
        return False
    # Soft situational constraints (selectively bypassed when listed in `relaxed`).
    limit = ctx.minutes * (1.5 if "duration" in relaxed else 1.0)
    if a["duration_min"] > limit:
        return False
    if "time_of_day" not in relaxed and ctx.time_of_day not in a["times"]:
        return False
    if "company" not in relaxed and ctx.company not in a["social"]:
        return False
    if "setting" not in relaxed and ctx.setting != "any":
        if a["setting"] not in (ctx.setting, "either"):
            return False
    return True


def candidates(activities, ctx, min_results=6):
    """Filter `activities` for `ctx`, progressively relaxing soft rules until `min_results` match.

    Returns `(pool, used_relaxations)`, omitting any relaxed rule that no candidate in `pool`
    actually needed so the UI banner never over-reports relaxations.
    """
    relaxed = []
    pool = [a for a in activities if fits(a, ctx)]
    for rule in RELAX_ORDER:
        if len(pool) >= min_results:
            break
        relaxed.append(rule)
        pool = [a for a in activities if fits(a, ctx, frozenset(relaxed))]
    # Report only rules whose removal from `relaxed` would disqualify at least one returned item.
    used = [rule for rule in relaxed if any(not fits(a, ctx, set(relaxed) - {rule}) for a in pool)]
    return pool, used


def soft_score(a, ctx):
    """Score `[0, 1]` how comfortably activity `a` suits `ctx` (used to re-weight relevance)."""
    energy = 1.0 if not ctx.energy else 1.0 - abs(a["energy"] - ctx.energy) / 2.0
    ratio = a["duration_min"] / ctx.minutes
    if ratio > 1:
        time_fit = max(0.0, 1.5 - ratio) / 0.5 * 0.6       # Penalise stretched durations up to the 1.5x cap
    elif ratio >= 0.35:
        time_fit = 1.0                                     # Sweet spot: fills 35%–100% of available time
    else:
        time_fit = 0.5 + ratio / 0.35 * 0.5                # Mildly down-weight tiny 10-min tasks on a free day
    score = 0.2 + 0.45 * energy + 0.35 * time_fit
    if ctx.prefer_eco and a["eco"]:
        score += 0.1
    if ctx.limit_screen and a["screen"]:
        score -= 0.3
    if ctx.minutes <= 60 and a["location"] in ("city", "daytrip"):
        score -= 0.15                                      # Transit overhead eats into <= 1-hour windows
    if ctx.weather == "hot" and a["setting"] == "outdoor" and a["energy"] == 3:
        score -= 0.2                                       # Discourage strenuous outdoor exertion in high heat
    return min(max(score, 0.0), 1.0)


def _duration(minutes):
    """Format a minute count concisely (`45 min`, `1.5 h`, `a full day`) for explanation strings."""
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes / 60
    return f"{hours:g} h" if hours < 24 else "a full day"


def reasons(a, ctx):
    """Generate human-readable explanations describing why activity `a` fits situation `ctx`."""
    if a["duration_min"] > ctx.minutes:
        extra = a["duration_min"] - ctx.minutes
        out = [f"Needs {_duration(extra)} extra (takes about {_duration(a['duration_min'])}); time limit relaxed"]
    else:
        out = [f"Fits your {_duration(ctx.minutes)} (takes about {_duration(a['duration_min'])})"]
    if a["cost_cny"] == 0:
        out.append("Free")
    elif ctx.budget < 100000:
        out.append(f"About ¥{a['cost_cny']}, within your budget")
    if ctx.weather == "rainy" and a["setting"] != "outdoor":
        out.append("Stays dry on a rainy day")
    elif ctx.weather == "sunny" and a["setting"] == "outdoor":
        out.append("Makes the most of the sunshine")
    elif ctx.weather == "hot" and a["setting"] == "indoor":
        out.append("Keeps you out of the heat")
    elif ctx.weather == "cold" and a["setting"] == "indoor":
        out.append("Warm and cosy indoors")
    company = {"solo": "Works well on your own", "friends": "Great with friends",
               "date": "Nice for a date", "family": "Family-friendly"}
    if ctx.company in a["social"]:
        out.append(company[ctx.company])
    if ctx.prefer_eco and a["eco"]:
        out.append("Low-carbon choice")
    if ctx.accessible_only and a["accessible"]:
        out.append("Listed as step-free in the catalogue")
    return out
