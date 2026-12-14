"""The dataset is the foundation of every recommendation, so it is tested first."""
import csv
import json
import sqlite3
import subprocess
import sys
from copy import deepcopy

import pytest

from freehour import db
from freehour.catalogue import DATA_DIR, load_activities, summary, validate


def test_catalogue_is_valid(catalogue):
    activities, vocab = catalogue
    assert validate(activities, vocab) == []


def test_catalogue_size_and_balance(catalogue):
    activities, vocab = catalogue
    stats = summary(activities, vocab)
    assert stats["activities"] >= 150, "need enough items for recommendation to be challenging"
    assert stats["categories"] == len(vocab["categories"])
    assert min(stats["per_category"].values()) >= 10, "every category needs at least 10 activities"


def test_every_tag_is_used(catalogue):
    activities, vocab = catalogue
    unused = [t for t, n in summary(activities, vocab)["tag_counts"].items() if n == 0]
    assert unused == []


def test_shorthands_are_expanded(catalogue):
    activities, _ = catalogue
    for a in activities:
        assert "any" not in a["social"] and "any" not in a["times"] and "all" not in a["seasons"]


@pytest.mark.parametrize("field", ["accessible", "eco", "screen"])
@pytest.mark.parametrize("value", ["", "true", "2", "TYPO"])
def test_loader_rejects_invalid_boolean_flags(tmp_path, field, value):
    with (DATA_DIR / "activities.csv").open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        row = next(reader)
        fields = reader.fieldnames
    row[field] = value
    path = tmp_path / "activities.csv"
    with path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fields)
        writer.writeheader()
        writer.writerow(row)
    with pytest.raises(ValueError, match=rf"CSV line 2: {field} must be 0 or 1"):
        load_activities(path)


@pytest.mark.parametrize("fault", ["missing", "duplicate", "extra_value", "short_row"])
def test_loader_rejects_malformed_csv(tmp_path, fault):
    with (DATA_DIR / "activities.csv").open(encoding="utf-8", newline="") as source:
        reader = csv.reader(source)
        header, row = next(reader), next(reader)
    if fault == "missing":
        header.pop()
        row.pop()
    elif fault == "duplicate":
        header[-1] = header[0]
    elif fault == "extra_value":
        row.append("unexpected")
    else:
        row.pop()
    path = tmp_path / "activities.csv"
    with path.open("w", encoding="utf-8", newline="") as target:
        csv.writer(target).writerows([header, row])
    with pytest.raises(ValueError, match="CSV"):
        load_activities(path)


@pytest.mark.parametrize("field,value", [
    ("id", 0), ("id", -1), ("id", True), ("title", "  "), ("emoji", ""),
    ("cost_cny", -1), ("cost_cny", 1.5), ("duration_min", 4), ("duration_min", 1441),
    ("energy", True), ("accessible", 1), ("tags", ["nature", "nature"]),
    ("category", "unknown"), ("setting", "unknown"), ("location", "unknown"),
    ("times", []), ("seasons", ["unknown"]), ("social", "solo"),
    ("avoid_weather", []), ("description", " " * 40),
])
def test_validator_rejects_invalid_fields(catalogue, field, value):
    activities, vocab = catalogue
    activity = deepcopy(activities[0])  # outdoors, so an empty rain rule is invalid
    activity[field] = value
    assert validate([activity], vocab), f"invalid {field} was accepted"


def test_validator_rejects_empty_incomplete_and_duplicate_records(catalogue):
    activities, vocab = catalogue
    assert validate([], vocab)
    incomplete = deepcopy(activities[0])
    del incomplete["screen"]
    assert validate([incomplete], vocab)
    duplicate = deepcopy(activities[0])
    duplicate["title"] = "  " + duplicate["title"].upper() + "  "
    problems = validate([activities[0], duplicate], vocab)
    assert any("duplicate id" in problem for problem in problems)
    assert any("duplicate title" in problem for problem in problems)


def test_seed_validates_the_entire_catalogue_before_inserting(catalogue, tmp_path, monkeypatch):
    activities, _ = catalogue
    invalid = deepcopy(activities)
    invalid[-1]["title"] = ""
    monkeypatch.setattr(db, "load_activities", lambda: invalid)
    path = tmp_path / "invalid.db"
    with pytest.raises(ValueError, match="title"):
        db.init_db(path, synthetic_users=0)
    with sqlite3.connect(path) as connection:
        for table in ("activities", "users", "ratings", "user_tags", "reactions", "sessions"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_failed_seed_rolls_back_closes_connection_and_can_retry(tmp_path, monkeypatch):
    path = tmp_path / "retry.db"
    connections = []
    connect = db.connect
    create_demo_user = db._create_demo_user

    def tracked_connect(path):
        connection = connect(path)
        connections.append(connection)
        return connection

    def fail_after_demo_insert(connection):
        create_demo_user(connection)
        raise RuntimeError("interrupted seed")

    monkeypatch.setattr(db, "connect", tracked_connect)
    monkeypatch.setattr(db, "_create_demo_user", fail_after_demo_insert)
    with pytest.raises(RuntimeError, match="interrupted seed"):
        db.init_db(path, synthetic_users=1)
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        connections[0].execute("SELECT 1")
    with sqlite3.connect(path) as connection:
        for table in ("activities", "users", "ratings", "user_tags", "reactions", "sessions"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0

    monkeypatch.setattr(db, "_create_demo_user", create_demo_user)
    db.init_db(path, synthetic_users=1)
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 180
        assert connection.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 2


def test_spreadsheet_bom_and_unclosed_quoted_cell(tmp_path):
    path = tmp_path / "catalogue.csv"
    source = (DATA_DIR / "activities.csv").read_text(encoding="utf-8")
    path.write_text(source, encoding="utf-8-sig")
    assert load_activities(path) == load_activities()
    header = source.splitlines()[0]
    path.write_text(header + '\n1,"unfinished activity', encoding="utf-8")
    with pytest.raises(ValueError, match=r"CSV near line 2"):
        load_activities(path)


@pytest.mark.parametrize(("problem", "expected"), [
    ("missing_groups", "groups list"), ("wrong_tag", "non-empty tag"),
    ("duplicate", "duplicate tag"), ("missing_colour", "hex colour"),
    ("repeated_key", "duplicate JSON key"), ("syntax", "line 1"),
])
def test_vocabulary_edit_errors_identify_the_problem(tmp_path, problem, expected):
    from freehour.catalogue import load_vocabulary

    vocab = json.loads((DATA_DIR / "tags.json").read_text(encoding="utf-8"))
    if problem == "missing_groups":
        del vocab["groups"]
    elif problem == "wrong_tag":
        vocab["groups"][0]["tags"][0] = {}
    elif problem == "duplicate":
        vocab["groups"][1]["tags"].append(vocab["groups"][0]["tags"][0])
    elif problem == "missing_colour":
        del vocab["categories"]["outdoors"]["colour"]
    text = json.dumps(vocab)
    if problem == "repeated_key":
        text = '{"groups": [],' + text[1:]
    elif problem == "syntax":
        text = "["
    path = tmp_path / "tags.json"
    path.write_text(text, encoding="utf-8-sig")
    with pytest.raises(ValueError, match=expected):
        load_vocabulary(path)


def test_validation_cli_reports_a_missing_vocabulary_without_a_traceback(tmp_path, monkeypatch, capsys):
    from freehour import catalogue as module
    monkeypatch.setattr(module, "DATA_DIR", tmp_path)
    assert module.main([]) == 1
    assert "tags.json" in capsys.readouterr().err


def run_catalogue_cli(*args):
    return subprocess.run([sys.executable, "-m", "freehour.catalogue", *args],
                          cwd=DATA_DIR.parents[1], capture_output=True, text=True)


def test_validation_cli_checks_the_requested_drafts(tmp_path):
    with (DATA_DIR / "activities.csv").open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        fields = reader.fieldnames
        rows = [next(reader), next(reader)]
    rows[0]["tags"] = "draft-interest"
    activities = tmp_path / "draft activities.csv"
    with activities.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    draft_only = run_catalogue_cli("--activities", activities)
    assert draft_only.returncode == 1
    assert "draft-interest" in draft_only.stdout

    vocab = json.loads((DATA_DIR / "tags.json").read_text(encoding="utf-8"))
    vocab["groups"][0]["tags"].append("draft-interest")
    vocabulary = tmp_path / "draft tags.json"
    vocabulary.write_text(json.dumps(vocab), encoding="utf-8")
    matched = run_catalogue_cli("--activities", activities, "--vocabulary", vocabulary)
    assert matched.returncode == 0, matched.stderr
    assert matched.stdout.startswith("2 activities,")
    assert "0 problems" in matched.stdout


@pytest.mark.parametrize("option", ["--activities", "--vocabulary"])
def test_validation_cli_reports_a_missing_draft(tmp_path, option):
    missing = tmp_path / "missing-draft"
    result = run_catalogue_cli(option, missing)
    assert result.returncode == 1
    assert missing.name in result.stderr


def test_simulation_can_sample_a_small_valid_catalogue(catalogue):
    import numpy as np
    from freehour.synthetic import generate, quiz_tags

    activities, vocab = catalogue
    users, ratings = generate(activities[:3], vocab["tags"], n_users=2)
    assert len(ratings) == 6
    assert all({aid for uid, aid, _ in ratings if uid == u["index"]} == {a["id"] for a in activities[:3]} for u in users)
    assert set(quiz_tags({"tag_weights": {"parks": 1, "art": 0.8}}, np.random.default_rng(3))) == {"parks", "art"}
