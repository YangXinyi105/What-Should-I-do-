"""Review a complete draft activity CSV against the bundled or a previous catalogue, without writing either file."""
import argparse
import sys
from pathlib import Path

from .catalogue import DATA_DIR, FIELDS, load_activities, load_vocabulary, validate

# Changing an existing identity or practical constraint warrants a second look
# even if another activity changes in the opposite direction and counts stay flat.
REVIEW_FIELDS = {"title", "cost_cny", "accessible", "screen", "eco", "setting", "avoid_weather", "seasons"}
UNORDERED_FIELDS = {"social", "times", "seasons", "avoid_weather"}


def checked_rows(path, vocabulary):
    activities = load_activities(path)
    problems = validate(activities, load_vocabulary(vocabulary))
    if problems:
        raise ValueError("\n".join(problems))
    # Build the index only after validation, so duplicate IDs cannot disappear.
    return {a["id"]: a for a in activities}


def counts(rows):
    return {
        "Free": sum(a["cost_cny"] == 0 for a in rows.values()),
        "Step-free": sum(a["accessible"] for a in rows.values()),
        "Screen-free": sum(not a["screen"] for a in rows.values()),
        "Low-carbon": sum(a["eco"] for a in rows.values()),
        "All four": sum(a["cost_cny"] == 0 and a["accessible"] and not a["screen"] and a["eco"]
                        for a in rows.values()),
    }


def review(before, after):
    """Compare typed activity records by ID. Return the number needing manual review."""
    added, removed = after.keys() - before.keys(), before.keys() - after.keys()
    changed = {}
    for i in sorted(before.keys() & after.keys()):
        left, right = before[i], after[i]
        fields = [k for k in FIELDS if left[k] != right[k]
                  and (k not in UNORDERED_FIELDS or set(left[k]) != set(right[k]))]
        if fields:
            changed[i] = fields
    print(f"{len(added)} added, {len(removed)} removed, {len(changed)} changed")
    old, new = counts(before), counts(after)
    print(" | ".join(f"{k}: {old[k]} -> {new[k]}" for k in old))

    for i in sorted(added):
        print(f"Added #{i} {after[i]['title']!r}")
    for i in sorted(removed):
        print(f"REVIEW removed #{i} {before[i]['title']!r}")
    flagged = len(removed)
    for i, fields in changed.items():
        left, right = before[i], after[i]
        needs_review = bool(REVIEW_FIELDS.intersection(fields))
        flagged += needs_review
        print(f"{'REVIEW' if needs_review else 'Edited'} #{i} {left['title']!r}")
        for k in fields:
            print(f"  {k}: {left[k]!r} -> {right[k]!r}")
    print(f"Existing activities flagged for review: {flagged}")
    return flagged


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path, help="complete proposed CSV, not a patch")
    parser.add_argument("--baseline", type=Path, default=DATA_DIR / "activities.csv",
                        help="previous CSV (default: bundled activities.csv)")
    parser.add_argument("--vocabulary", type=Path, help="optional tag vocabulary for the draft")
    parser.add_argument("--fail-on-impact", action="store_true",
                        help="exit 3 on removals or changes to existing titles, prices, flags, settings, seasons or weather")
    args = parser.parse_args(argv)
    source = args.baseline
    try:
        before = checked_rows(source, None)
        source = args.draft
        after = checked_rows(source, args.vocabulary)
    except (OSError, ValueError) as exc:
        print(f"Cannot review {source}: {exc}", file=sys.stderr)
        return 1
    flagged = review(before, after)
    return 3 if flagged and args.fail_on_impact else 0


if __name__ == "__main__":
    sys.exit(main())
