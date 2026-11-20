import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from freehour.app import create_app  # noqa: E402
from freehour.catalogue import load_activities, load_vocabulary  # noqa: E402
from freehour.recommender import FreeHourRecommender  # noqa: E402
from freehour.synthetic import generate  # noqa: E402

HEADERS = {"X-FreeHour": "1"}


@pytest.fixture(scope="session")
def catalogue():
    return load_activities(), load_vocabulary()


@pytest.fixture(scope="session")
def recommender(catalogue):
    activities, vocab = catalogue
    _, ratings = generate(activities, vocab["tags"], n_users=120, seed=7)
    labels = {k: c["label"] for k, c in vocab["categories"].items()}
    return FreeHourRecommender(activities, ratings, labels)


@pytest.fixture()
def app(tmp_path):
    return create_app(tmp_path / "test.db", synthetic_users=60)


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def user(client):
    """A registered, onboarded user who likes culture and food."""
    client.post("/api/register", json={"username": "tester", "password": "correct-horse"}, headers=HEADERS)
    client.post("/api/onboarding", headers=HEADERS, json={
        "consent": True, "tags": ["museums", "history", "street-food"],
        "prefs": {"energy": 1, "setting": "any", "budget": "low"}, "ratings": {"41": 5, "61": 4}})
    return client
