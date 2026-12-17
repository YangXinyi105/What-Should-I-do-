"""Regression tests for the read-only catalogue review command."""
import csv
import json

import pytest

from freehour.catalogue import DATA_DIR, FIELDS
from freehour.review_catalogue import main


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


@pytest.fixture()
def sample(tmp_path):
    with (DATA_DIR / "activities.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))[:2]
    base, draft = tmp_path / "old.csv", tmp_path / "full draft.csv"
    write_csv(base, rows)
    return rows, base, draft, [str(draft), "--baseline", str(base), "--fail-on-impact"]


def test_reordered_rows_and_expanded_shorthand_do_not_flag_edits(sample, capsys):
    rows, base, draft, args = sample
    rows[1]["social"] = "family;friends;date;solo"
    rows[0]["avoid_weather"] = "hot;rainy"
    rows[0]["seasons"] = "winter;autumn;summer;spring"
    write_csv(draft, reversed(rows))
    original = [p.read_bytes() for p in (base, draft)]
    assert main(args) == 0
    assert "0 added, 0 removed, 0 changed" in capsys.readouterr().out
    assert [p.read_bytes() for p in (base, draft)] == original


@pytest.mark.parametrize(("field", "value"), [
    ("accessible", "0"), ("cost_cny", "1"), ("eco", "0"), ("screen", "1"),
    ("seasons", "winter"), ("setting", "either"), ("avoid_weather", "rainy;hot"), ("title", "Different activity"),
])
def test_existing_access_or_identity_change_requires_review(sample, capsys, field, value):
    rows, _, draft, args = sample
    rows[1][field] = value
    write_csv(draft, rows)
    assert main(args) == 3
    output = capsys.readouterr().out
    assert "REVIEW #2 " in output and f"  {field}: " in output
    if field in {"accessible", "cost_cny", "eco", "screen"}:
        assert "All four: 1 -> 0" in output
    assert main(args[:-1]) == 0  # Advisory by default.


def test_offsetting_changes_are_flagged_per_id(sample, capsys):
    rows, _, draft, args = sample
    rows[0]["accessible"], rows[1]["accessible"] = "1", "0"
    write_csv(draft, rows)
    assert main(args) == 3
    output = capsys.readouterr().out
    assert "Step-free: 1 -> 1" in output
    assert "REVIEW #1 " in output and "REVIEW #2 " in output
    assert "flagged for review: 2" in output


def test_equal_totals_cannot_hide_a_removal_or_a_relabel(sample, capsys):
    rows, _, draft, args = sample
    rows[0]["id"] = "501"
    rows[1]["description"] += " Meet by the gate."
    write_csv(draft, rows)
    assert main(args) == 3
    output = capsys.readouterr().out
    assert "1 added, 1 removed, 1 changed" in output
    assert "Added #501 " in output and "REVIEW removed #1 " in output
    assert "Edited #2 " in output and "flagged for review: 1" in output


def test_reject_invalid_input_before_reporting_any_counts(sample, capsys):
    rows, base, draft, args = sample
    assert main(args) == 1
    assert draft.name in capsys.readouterr().err
    write_csv(draft, rows + rows)
    assert main(args) == 1
    captured = capsys.readouterr()
    assert "duplicate id" in captured.err and not captured.out
    base.write_text("bad header", encoding="utf-8")
    assert main(args) == 1
    assert base.name in capsys.readouterr().err


def test_proposed_vocabulary_is_only_used_for_draft(sample, capsys):
    rows, _, draft, args = sample
    rows[1]["tags"] = "new-interest"
    write_csv(draft, rows)
    assert main(args) == 1
    assert "new-interest" in capsys.readouterr().err
    vocabulary = json.loads((DATA_DIR / "tags.json").read_text(encoding="utf-8"))
    vocabulary["groups"][0]["tags"].append("new-interest")
    path = draft.with_suffix(".json")
    path.write_text(json.dumps(vocabulary), encoding="utf-8")
    assert main(args + ["--vocabulary", str(path)]) == 0
    assert "Edited #2 " in capsys.readouterr().out
