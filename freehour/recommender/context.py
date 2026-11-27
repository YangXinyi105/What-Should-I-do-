"""Context-aware filtering: is this activity possible *right now*?

Following the contextual pre-filtering idea of Adomavicius and Tuzhilin (2011),
hard rules first remove activities that do not fit the user's situation. Rules
that protect the user (budget, weather safety, season, accessibility) are never
relaxed. If fewer than `min_results` activities survive, softer rules are
relaxed one by one and the user is told exactly what was relaxed.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import math

from ..catalogue import COMPANY, SEASONS, TIMES, WEATHER

RELAX_ORDER = ("time_of_day", "duration", "company", "setting")
RELAX_LABELS = {
    "time_of_day": "time of day",
    "duration": "time available (allowing up to 50% longer)",
    "company": "who you are with",
    "setting": "indoor/outdoor preference",
}


def season_for(month):
    return SEASONS[(month % 12) // 3 - 1]       # Dec-Feb winter, Mar-May spring ...


def time_of_day_for(hour):
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    if 18 <= hour < 22:
        return "evening"
    return "night"


@dataclass
class Context:
    minutes: int = 120
    budget: int = 100000          # maximum spend in CNY
    company: str = "solo"
    energy: int = 0               # 0 = no preference, 1 chill .. 3 active
    weather: str = "sunny"
    time_of_day: str = "afternoon"
    season: str = "autumn"
    setting: str = "any"          # indoor / outdoor / any
    accessible_only: bool = False
    prefer_eco: bool = False
    limit_screen: bool = False
    adventurous: float = 0.3      # 0 = familiar .. 1 = surprise me
    include_done: bool = False    # allow activities the user has already rated

    @classmethod
    def from_dict(cls, data, now=None, strict=False):
        """Parse controls, clamping finite numbers. A naive test clock denotes Wuhan local time."""
        # The catalogue is local to Wuhan. Host time may belong to the marker's country.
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
    """Apply absolute limits plus any soft constraints still active."""
    # Never relaxed: money, safety, season and accessibility.
    if a["cost_cny"] > ctx.budget:
        return False
    if ctx.weather in a["avoid_weather"]:
        return False
    if ctx.season not in a["seasons"]:
        return False
    if ctx.accessible_only and not a["accessible"]:
        return False
    # Relaxable rules.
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
    """Return (activities that fit, list of rules that had to be relaxed)."""
    relaxed = []
    pool = [a for a in activities if fits(a, ctx)]
    for rule in RELAX_ORDER:
        if len(pool) >= min_results:
            break
        relaxed.append(rule)
        pool = [a for a in activities if fits(a, ctx, frozenset(relaxed))]
    # Describe only constraints actually exceeded by a returned candidate.
    used = [rule for rule in relaxed if any(not fits(a, ctx, set(relaxed) - {rule}) for a in pool)]
    return pool, used


def soft_score(a, ctx):
    """How comfortably an activity fits the situation (0..1); used to re-weight."""
    energy = 1.0 if not ctx.energy else 1.0 - abs(a["energy"] - ctx.energy) / 2.0
    ratio = a["duration_min"] / ctx.minutes
    if ratio > 1:
        time_fit = max(0.0, 1.5 - ratio) / 0.5 * 0.6       # only when duration was relaxed
    elif ratio >= 0.35:
        time_fit = 1.0
    else:
        time_fit = 0.5 + ratio / 0.35 * 0.5                # a 10-min idea for a free day
    score = 0.2 + 0.45 * energy + 0.35 * time_fit
    if ctx.prefer_eco and a["eco"]:
        score += 0.1
    if ctx.limit_screen and a["screen"]:
        score -= 0.3
    if ctx.minutes <= 60 and a["location"] in ("city", "daytrip"):
        score -= 0.15                                      # travel eats short windows
    if ctx.weather == "hot" and a["setting"] == "outdoor" and a["energy"] == 3:
        score -= 0.2
    return min(max(score, 0.0), 1.0)


def _duration(minutes):
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes / 60
    return f"{hours:g} h" if hours < 24 else "a full day"


def reasons(a, ctx):
    """Plain-language reasons why the activity suits the current situation."""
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
