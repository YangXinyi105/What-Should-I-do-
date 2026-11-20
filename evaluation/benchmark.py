"""Response-time benchmark and load test for the FreeHour API.

    python -m evaluation.benchmark                       (in-process, about 10 seconds)
    python -m evaluation.benchmark --url http://127.0.0.1:5000 --users 20 --seconds 30

The in-process benchmark signs in to the demo account through Flask's test
client and times recommendation and rating requests with randomised but valid
situations, so it measures our own code without network noise. The load test
sends recommendation requests from concurrent clients with separate cookies
and the same demo account. Times are wall-clock milliseconds. Environment,
raw latency samples and errors are written to evaluation/results/benchmark.json.
"""
import argparse
import json
import hashlib
import importlib.metadata
import platform
import random
import statistics
import tempfile
import threading
import time
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from http.cookiejar import CookieJar
from pathlib import Path

from freehour.app import create_app
from freehour.catalogue import COMPANY, TIMES, WEATHER

OUT = Path(__file__).parent / "results" / "benchmark.json"
HEADERS = {"X-FreeHour": "1", "Content-Type": "application/json"}
TARGET_MS = 200


def random_context(rnd):
    return {
        "minutes": rnd.choice([30, 60, 120, 180, 240]),
        "budget": rnd.choice([0, 30, 50, 100, 100000]),
        "company": rnd.choice(COMPANY),
        "weather": rnd.choice(WEATHER),
        "time_of_day": rnd.choice(TIMES),
        "adventurous": round(rnd.random(), 2),
    }


def summarise(times_ms):
    ordered = sorted(times_ms)
    if not ordered:
        return {"requests": 0, "median_ms": None, "p95_ms": None, "max_ms": None}
    return {
        "requests": len(ordered),
        "median_ms": round(statistics.median(ordered), 2),
        "p95_ms": round(ordered[int(0.95 * (len(ordered) - 1))], 2),
        "max_ms": round(ordered[-1], 2),
    }


def in_process(n=300, seed=42):
    rnd = random.Random(seed)
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(Path(tmp) / "bench.db")
        client = app.test_client()
        assert client.post("/api/demo", headers=HEADERS).status_code == 200
        for _ in range(10):                                  # warm-up: caches and first queries
            assert client.post("/api/recommendations", headers=HEADERS, json={"context": random_context(rnd)}).status_code == 200
        recommend, rate = [], []
        for _ in range(n):
            started = time.perf_counter()
            res = client.post("/api/recommendations", headers=HEADERS, json={"context": random_context(rnd)})
            recommend.append((time.perf_counter() - started) * 1000)
            assert res.status_code == 200, res.get_json()
        for _ in range(n // 5):                              # a rating also refits the collaborative model
            started = time.perf_counter()
            res = client.post("/api/ratings", headers=HEADERS,
                              json={"activity_id": rnd.randint(1, 180), "rating": rnd.randint(1, 5)})
            rate.append((time.perf_counter() - started) * 1000)
            assert res.status_code == 200, res.get_json()
    return {"mode": "Flask test client", "timer": "perf_counter wall-clock milliseconds", "seed": seed,
            "warmup_requests": 10, "errors": 0, "recommendation": summarise(recommend),
            "rating_with_refit": summarise(rate),
            "samples_ms": {"recommendation": recommend, "rating_with_refit": rate}}


def load_test(url, users=20, seconds=30, seed=7):
    if users < 1 or seconds <= 0:
        raise ValueError("users and seconds must be positive")
    results, errors, lock = [], [], threading.Lock()
    start_gate = threading.Event()
    ready = threading.Barrier(users + 1)
    deadline = 0.0

    def user(k):
        rnd = random.Random(seed + k)
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

        def post(path, payload):
            req = urllib.request.Request(url + path, data=json.dumps(payload).encode(), headers=HEADERS, method="POST")
            with opener.open(req, timeout=10) as res:
                return res.status

        authenticated = False
        try:
            authenticated = post("/api/demo", {}) == 200
            if not authenticated:
                with lock:
                    errors.append("authentication: unexpected HTTP status")
        except Exception as exc:
            with lock:
                errors.append("authentication: " + type(exc).__name__)
        finally:
            ready.wait()
        start_gate.wait()
        if not authenticated:
            return
        while time.perf_counter() < deadline:
            started = time.perf_counter()
            try:
                status = post("/api/recommendations", {"context": random_context(rnd)})
                ok = status == 200
            except Exception as exc:
                ok, status = False, "request: " + type(exc).__name__
            elapsed = (time.perf_counter() - started) * 1000
            with lock:
                (results if ok else errors).append(elapsed if ok else status)

    threads = [threading.Thread(target=user, args=(k,)) for k in range(users)]
    for t in threads:
        t.start()
    ready.wait()
    started = time.perf_counter()
    deadline = started + seconds
    start_gate.set()
    for t in threads:
        t.join()
    duration = time.perf_counter() - started
    summary = summarise(results)
    summary.update({"mode": "HTTP recommendations only; concurrent clients share demo account", "seed": seed,
                    "timer": "perf_counter wall-clock milliseconds", "think_time_seconds": 0,
                    "users": users, "concurrent_clients": users, "requested_seconds": seconds,
                    "seconds": round(duration, 3), "errors": len(errors), "error_counts": dict(Counter(errors)),
                    "throughput_per_s": round(len(results) / duration, 1), "samples_ms": results})
    return summary


def main():
    parser = argparse.ArgumentParser(description="Benchmark FreeHour response times")
    parser.add_argument("--url", help="base URL of a running server for the load test, e.g. http://127.0.0.1:5000")
    parser.add_argument("--users", type=int, default=20)
    parser.add_argument("--seconds", type=int, default=30)
    args = parser.parse_args()

    report = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    if report.get("schema_version") != 2:
        report = {}
    report["schema_version"] = 2
    report["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    report["target_ms"] = TARGET_MS
    if args.url:
        key = "load_test"
        measured = load_test(args.url.rstrip("/"), args.users, args.seconds)
    else:
        key = "in_process"
        measured = in_process()
    measured["recorded_at"] = report["generated_at"]
    measured["environment"] = {"python": platform.python_version(), "platform": platform.platform(),
        "processor": platform.processor(), "packages": {p: importlib.metadata.version(p) for p in ("flask", "numpy", "scikit-learn")}}
    root = Path(__file__).resolve().parents[1]
    measured["source_sha256"] = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in [Path(__file__), *sorted((root / "freehour").rglob("*.py"))]}
    report[key] = measured
    print(json.dumps({k: v for k, v in measured.items() if k not in ("samples_ms", "source_sha256")}, indent=2))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("saved", OUT)


if __name__ == "__main__":
    main()
