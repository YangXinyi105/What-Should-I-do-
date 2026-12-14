"""Loading, parsing, and validating the FreeHour activity catalogue.

The activity dataset is maintained in `data/activities.csv` so non-programmers
can edit rows in a spreadsheet, while `data/tags.json` defines the controlled
tag groups and category metadata. Run `python -m freehour.catalogue` to check
both files for structural, vocabulary, and domain-rule errors before committing.
"""
import argparse
import csv
import json
import re
import sys
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"

# Controlled domain vocabularies shared across validation, feature encoding, and context filtering.
TIMES = ("morning", "afternoon", "evening", "night")
COMPANY = ("solo", "friends", "date", "family")
SEASONS = ("spring", "summer", "autumn", "winter")
WEATHER = ("sunny", "cloudy", "rainy", "hot", "cold")
AVOIDABLE_WEATHER = ("rainy", "hot", "cold")
SETTINGS = ("indoor", "outdoor", "either")
LOCATIONS = ("campus", "nearby", "home", "city", "daytrip")

# Required CSV schema and typed column subsets.
FIELDS = ("id", "title", "emoji", "category", "tags", "cost_cny", "duration_min", "setting",
          "energy", "social", "times", "seasons", "avoid_weather", "location", "accessible",
          "eco", "screen", "description")
INTEGER_FIELDS = ("id", "cost_cny", "duration_min", "energy")
BOOLEAN_FIELDS = ("accessible", "eco", "screen")

# CSV shorthands expanded at load time so multi-value cells stay concise in spreadsheets.
_EXPAND = {"social": ("any", COMPANY), "times": ("any", TIMES), "seasons": ("all", SEASONS)}


def load_vocabulary(path=None):
    """Load `tags.json`, validating tag uniqueness, group metadata, and category hex colours."""
    source = Path(path or DATA_DIR / "tags.json")

    def unique_keys(pairs):
        # Reject duplicate object keys that standard `json.load` would silently overwrite.
        fields = {}
        for key, value in pairs:
            if key in fields:
                raise ValueError(f"{source.name}: duplicate JSON key {key!r}")
            fields[key] = value
        return fields

    def label(value):
        return isinstance(value, str) and bool(value.strip())

    # `utf-8-sig` tolerates BOM headers added by Windows editors and spreadsheet exports.
    with source.open(encoding="utf-8-sig") as stream:
        try:
            vocab = json.load(stream, object_pairs_hook=unique_keys)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{source.name} line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc
    if not isinstance(vocab, dict) or not isinstance(vocab.get("groups"), list) or not vocab["groups"]:
        raise ValueError(f"{source.name}: expected a non-empty groups list")
    tags = {}
    for number, group in enumerate(vocab["groups"], 1):
        where = f"{source.name} group {number}"
        if not isinstance(group, dict) or not all(label(group.get(k)) for k in ("name", "icon")):
            raise ValueError(f"{where}: expected a name and icon")
        if not isinstance(group.get("tags"), list) or not group["tags"]:
            raise ValueError(f"{where}: expected a non-empty tags list")
        for tag in group["tags"]:
            if not label(tag) or tag != tag.strip():
                raise ValueError(f"{where}: expected a non-empty tag without surrounding whitespace")
            if tag in tags:
                raise ValueError(f"{where}: duplicate tag {tag!r} (first appeared in group {tags[tag]})")
            tags[tag] = number

    categories = vocab.get("categories")
    if not isinstance(categories, dict) or not categories:
        raise ValueError(f"{source.name}: expected a non-empty categories object")
    for name, category in categories.items():
        if not label(name) or not isinstance(category, dict) or not label(category.get("label")):
            raise ValueError(f"{source.name}: category {name!r} needs a display label")
        colour = category.get("colour")
        if not isinstance(colour, str) or not re.fullmatch(r"#[a-fA-F0-9]{6}", colour):
            raise ValueError(f"{source.name}: category {name!r} needs a six-digit hex colour")
    return {**vocab, "tags": list(tags)}


def _split(value):
    """Split a semicolon-delimited CSV cell into non-empty trimmed tokens."""
    return [v.strip() for v in value.split(";") if v.strip()]


def _parse_row(row):
    """Convert one raw `csv.DictReader` row into a typed, JSON-serialisable activity dict."""
    for field in FIELDS:
        if not isinstance(row.get(field), str):
            raise ValueError(f"missing value for {field}")
    for field in BOOLEAN_FIELDS:
        if row[field].strip() not in ("0", "1"):
            raise ValueError(f"{field} must be 0 or 1")
    numbers = {}
    for field in INTEGER_FIELDS:
        try:
            numbers[field] = int(row[field])
        except ValueError:
            raise ValueError(f"{field} must be a whole number") from None
    activity = {
        "id": numbers["id"],
        "title": row["title"].strip(),
        "emoji": row["emoji"].strip(),
        "category": row["category"].strip(),
        "tags": _split(row["tags"]),
        "cost_cny": numbers["cost_cny"],
        "duration_min": numbers["duration_min"],
        "setting": row["setting"].strip(),
        "energy": numbers["energy"],
        "avoid_weather": _split(row["avoid_weather"]),
        "location": row["location"].strip(),
        "accessible": row["accessible"].strip() == "1",
        "eco": row["eco"].strip() == "1",
        "screen": row["screen"].strip() == "1",
        "description": row["description"].strip(),
    }
    for field, (shorthand, everything) in _EXPAND.items():
        values = _split(row[field])
        activity[field] = list(everything) if values == [shorthand] else values
    return activity


def load_activities(path=None):
    """Read `activities.csv` into a list of typed activity dicts, reporting exact CSV line numbers on error."""
    with open(path or DATA_DIR / "activities.csv", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        try:
            if (reader.fieldnames is None or len(reader.fieldnames) != len(FIELDS)
                    or set(reader.fieldnames) != set(FIELDS)):
                raise ValueError("CSV header must contain each catalogue column exactly once: " + ", ".join(FIELDS))
            activities = []
            for row in reader:
                try:
                    # `DictReader` stores trailing unheaded columns under the `None` key.
                    if None in row:
                        raise ValueError("more values than header columns")
                    activities.append(_parse_row(row))
                except ValueError as exc:
                    raise ValueError(f"CSV line {reader.line_num}: {exc}") from None
        except csv.Error as exc:
            raise ValueError(f"CSV near line {reader.reader.line_num}: {exc}") from exc
        return activities


def cost_band(cost):
    """Map CNY price to ordinal cost band: 0 = free, 1 = <=50, 2 = <=150, 3 = >150."""
    if cost == 0:
        return 0
    if cost <= 50:
        return 1
    if cost <= 150:
        return 2
    return 3


def validate(activities, vocab):
    """Validate parsed activities against schema types, controlled vocabularies, and domain rules.

    Returns a list of human-readable problem descriptions (empty when valid).
    """
    problems = []
    if not activities:
        return ["catalogue must contain at least one activity"]
    known_tags = set(vocab["tags"])
    seen_ids, seen_titles = set(), set()
    for row_number, a in enumerate(activities, 1):
        if not isinstance(a, dict):
            problems.append(f"row {row_number}: activity must be an object")
            continue
        missing = [field for field in FIELDS if field not in a]
        if missing:
            problems.append(f"row {row_number}: missing fields {', '.join(missing)}")
            continue
        where = f"row id={a['id']} ({a['title']})"
        # Use exact `type(...) is expected` so `bool` (a subclass of `int`) cannot pass as an integer.
        types_valid = True
        for field in FIELDS:
            expected = (int if field in INTEGER_FIELDS else bool if field in BOOLEAN_FIELDS
                        else list if field in ("tags", "social", "times", "seasons", "avoid_weather") else str)
            if type(a[field]) is not expected:
                problems.append(f"{where}: {field} must be {expected.__name__}")
                types_valid = False
            elif expected is list and any(not isinstance(value, str) for value in a[field]):
                problems.append(f"{where}: {field} must contain strings")
                types_valid = False
        if not types_valid:
            continue
        if a["id"] <= 0:
            problems.append(f"{where}: id must be a positive integer")
        for field in ("title", "emoji"):
            if not a[field].strip():
                problems.append(f"{where}: {field} must not be empty")
        if a["id"] in seen_ids:
            problems.append(f"{where}: duplicate id")
        title = a["title"].strip().casefold()
        if title in seen_titles:
            problems.append(f"{where}: duplicate title")
        seen_ids.add(a["id"])
        seen_titles.add(title)

        if a["category"] not in vocab["categories"]:
            problems.append(f"{where}: unknown category '{a['category']}'")
        if not 1 <= len(a["tags"]) <= 5:
            problems.append(f"{where}: needs 1-5 tags, has {len(a['tags'])}")
        for tag in a["tags"]:
            if tag not in known_tags:
                problems.append(f"{where}: tag '{tag}' is not in the vocabulary")
        for field in ("tags", "social", "times", "seasons", "avoid_weather"):
            if len(a[field]) != len(set(a[field])):
                problems.append(f"{where}: {field} contains duplicates")
        if a["setting"] not in SETTINGS:
            problems.append(f"{where}: bad setting '{a['setting']}'")
        if a["location"] not in LOCATIONS:
            problems.append(f"{where}: bad location '{a['location']}'")
        if a["energy"] not in (1, 2, 3):
            problems.append(f"{where}: energy must be 1, 2 or 3")
        if a["cost_cny"] < 0:
            problems.append(f"{where}: negative cost")
        if not 5 <= a["duration_min"] <= 1440:
            problems.append(f"{where}: duration must be 5-1440 minutes")
        for field, allowed in (("social", COMPANY), ("times", TIMES), ("seasons", SEASONS),
                               ("avoid_weather", AVOIDABLE_WEATHER)):
            for value in a[field]:
                if value not in allowed:
                    problems.append(f"{where}: bad {field} value '{value}'")
        for field in ("social", "times", "seasons"):
            if not a[field]:
                problems.append(f"{where}: {field} must not be empty")
        # Safety invariant: strictly outdoor activities must declare rain avoidance.
        if a["setting"] == "outdoor" and "rainy" not in a["avoid_weather"]:
            problems.append(f"{where}: outdoor activity should avoid rainy weather")
        if len(a["description"].strip()) < 30:
            problems.append(f"{where}: description is too short")
    return problems


def summary(activities, vocab):
    """Compute aggregate catalogue counts displayed on the Insights page and CLI check."""
    per_category = {}
    tag_counts = {t: 0 for t in vocab["tags"]}
    for a in activities:
        per_category[a["category"]] = per_category.get(a["category"], 0) + 1
        for t in a["tags"]:
            tag_counts[t] += 1
    return {
        "activities": len(activities),
        "categories": len(per_category),
        "tags": len(vocab["tags"]),
        "per_category": per_category,
        "tag_counts": tag_counts,
        "free": sum(a["cost_cny"] == 0 for a in activities),
        "indoor": sum(a["setting"] == "indoor" for a in activities),
        "accessible": sum(a["accessible"] for a in activities),
        "eco": sum(a["eco"] for a in activities),
    }


def main(argv=None):
    """Validate the selected catalogue files and print a summary."""
    parser = argparse.ArgumentParser(description="Validate FreeHour activities against the tag vocabulary.")
    parser.add_argument("--activities", type=Path, metavar="CSV", default=DATA_DIR / "activities.csv",
                        help="activity CSV (default: the bundled activities.csv)")
    parser.add_argument("--vocabulary", type=Path, metavar="JSON", default=DATA_DIR / "tags.json",
                        help="tag vocabulary (default: the bundled tags.json)")
    args = parser.parse_args(argv)
    try:
        vocabulary = load_vocabulary(args.vocabulary)
        items = load_activities(args.activities)
    except (OSError, ValueError) as exc:
        print("PROBLEM:", exc, file=sys.stderr)
        return 1
    issues = validate(items, vocabulary)
    for issue in issues:
        print("PROBLEM:", issue)
    if issues:
        return 1
    stats = summary(items, vocabulary)
    unused = [t for t, n in stats["tag_counts"].items() if n == 0]
    print(f"{stats['activities']} activities, {stats['categories']} categories, "
          f"{stats['tags']} tags, {len(issues)} problems, unused tags: {unused or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
