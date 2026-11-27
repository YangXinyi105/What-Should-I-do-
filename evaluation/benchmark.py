"""Response-time benchmark and concurrent HTTP load test for the FreeHour API.

Usage:
    python -m evaluation.benchmark                       (in-process WSGI timing, ~10 s)
    python -m evaluation.benchmark --url http://127.0.0.1:5000 --users 20 --seconds 30

Modes:
- In-process (`in_process`): exercises Flask's test client against a temporary SQLite
  database, separately recording warm `/api/recommendations` reads, `/api/ratings` writes,
  and the first recommendation read after each write (which triggers lazy CF/popularity refit).
- Concurrent HTTP (`load_test`): pre-authenticates `users` independent cookie jars against
  `/api/demo`, then drives zero-think-time `/api/recommendations` requests for `seconds`.

Environment metadata, SHA-256 source hashes, raw wall-clock millisecond samples, and summary
percentiles are atomically published to `evaluation/results/benchmark.json`.
"""
import argparse
import hashlib
import importlib.metadata
import json
import platform
import random
import statistics
import tempfile
import sys
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import HTTPException
from http.cookiejar import CookieJar
from math import ceil
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit

from .artifacts import atomic_json, publication_lock

from freehour.app import create_app
from freehour.catalogue import COMPANY, TIMES, WEATHER

OUT = Path(__file__).parent / "results" / "benchmark.json"
HEADERS = {"X-FreeHour": "1", "Content-Type": "application/json"}
TARGET_MS = 200  # Project latency target (p95 response time under 200 ms)


def random_context(rnd):
    """Sample a valid situational `Context` payload using the supplied `random.Random` generator."""
    return {
        "minutes": rnd.choice([30, 60, 120, 180, 240]),
        "budget": rnd.choice([0, 30, 50, 100, 100000]),
        "company": rnd.choice(COMPANY),
        "weather": rnd.choice(WEATHER),
        "time_of_day": rnd.choice(TIMES),
        "adventurous": round(rnd.random(), 2),
    }


def summarise(times_ms):
    """Compute request count, median, nearest-rank p95, and max latency (ms) from raw samples."""
    ordered = sorted(times_ms)
    if not ordered:
        return {"requests": 0, "median_ms": None, "p95_ms": None, "max_ms": None}
    return {
        "requests": len(ordered),
        "median_ms": round(statistics.median(ordered), 2),
        "p95_ms": round(ordered[ceil(0.95 * len(ordered)) - 1], 2),
        "max_ms": round(ordered[-1], 2),
    }


def in_process(n=300, seed=42):
    """Measure isolated application + SQLite latencies in-process via Flask's `test_client`."""
    rnd = random.Random(seed)
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(Path(tmp) / "bench.db")
        client = app.test_client()

        def timed_post(path, payload):
            start = time.perf_counter()
            response = client.post(path, headers=HEADERS, json=payload)
            elapsed = (time.perf_counter() - start) * 1000
            if response.status_code != 200:
                raise RuntimeError(f"{path} returned HTTP {response.status_code}")
            return elapsed

        timed_post("/api/demo", {})
        catalogue_response = client.get("/api/activities")
        if catalogue_response.status_code != 200:
            raise RuntimeError(f"Catalogue returned HTTP {catalogue_response.status_code}")
        catalogue = catalogue_response.get_json()["activities"]
        activity_ids = [activity["id"] for activity in catalogue]
        # Warm caches and Python imports before recording steady-state samples.
        for _ in range(10):
            timed_post("/api/recommendations", {"context": random_context(rnd)})
        warm_reads = [timed_post("/api/recommendations", {"context": random_context(rnd)}) for _ in range(n)]
        writes, first_reads = [], []
        for _ in range(n // 5):
            rating = {"activity_id": rnd.choice(activity_ids), "rating": rnd.randint(1, 5)}
            writes.append(timed_post("/api/ratings", rating))
            # `Engine.snapshot()` refits `ItemCF` and popularity lazily on the first read after a write.
            first_reads.append(timed_post("/api/recommendations", {"context": random_context(rnd)}))
    samples = {"recommendation": warm_reads, "rating_write": writes, "first_read_after_rating": first_reads}
    return {"mode": "Flask test client", "timer": "perf_counter wall-clock milliseconds", "seed": seed,
            "warmup_requests": 10, "errors": 0, **{key: summarise(values) for key, values in samples.items()},
            "samples_ms": samples}


def post_json(opener, url, payload, expected_field, expected_type):
    """Send an HTTP POST with JSON `payload` and verify HTTP 200 plus expected top-level response shape."""
    request = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=HEADERS, method="POST")
    with opener.open(request, timeout=10) as response:
        if response.status != 200:
            raise ValueError(f"unexpected HTTP status {response.status}")
        document = json.load(response)
        if not isinstance(document, dict) or not isinstance(document.get(expected_field), expected_type):
            raise ValueError("Incomplete API response")


def error_label(phase, exc):
    """Format a compact error category (`'<phase>: HTTP <code>'` or `'<phase>: <ExcType>'`)."""
    if isinstance(exc, HTTPError):
        exc.close()
        return f"{phase}: HTTP {exc.code}"
    return f"{phase}: {type(exc).__name__}"


def load_test(url, users=20, seconds=30, seed=7):
    """Drive concurrent HTTP recommendation traffic after pre-authenticating `users` client sessions."""
    if users < 1 or seconds <= 0:
        raise ValueError("users and seconds must be positive")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.query or parts.fragment:
        raise ValueError("--url must be an HTTP(S) base address without a query or fragment")
    failures = (OSError, HTTPException, ValueError)

    def authenticate(k):
        # Complete PBKDF2/session setup outside the timed measurement window.
        try:
            opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
            post_json(opener, url + "/api/demo", {}, "user", dict)
        except failures as exc:
            return k, None, error_label("authentication", exc)
        return k, opener, None

    def measure(client):
        k, opener = client
        rnd = random.Random(seed + k)
        samples, errors = [], Counter()
        while time.perf_counter() < deadline:
            started = time.perf_counter()
            try:
                post_json(opener, url + "/api/recommendations", {"context": random_context(rnd)}, "items", list)
            except failures as exc:
                errors[error_label("request", exc)] += 1
            else:
                samples.append((time.perf_counter() - started) * 1000)
        return samples, errors

    results, errors = [], Counter()
    with ThreadPoolExecutor(max_workers=users) as pool:
        clients = []
        for k, opener, error in pool.map(authenticate, range(users)):
            if error:
                errors[error] += 1
            else:
                clients.append((k, opener))
        started = time.perf_counter()
        deadline = started + seconds
        for samples, request_errors in pool.map(measure, clients):
            results.extend(samples)
            errors.update(request_errors)
        duration = time.perf_counter() - started
    summary = summarise(results)
    summary.update({"mode": "HTTP recommendations only; concurrent clients share demo account", "seed": seed,
                    "timer": "perf_counter wall-clock milliseconds", "think_time_seconds": 0,
                    "users": users, "concurrent_clients": len(clients), "requested_seconds": seconds,
                    "seconds": round(duration, 3), "errors": sum(errors.values()), "error_counts": dict(errors),
                    "throughput_per_s": round(len(results) / duration, 1) if duration else 0.0,
                    "samples_ms": results})
    return summary


def save_measurement(path, key, measured):
    """Write `measured` under `key`, retaining the complementary phase only if `source_sha256` matches."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Acquire the advisory lock before reading so concurrent `in_process` and `load_test` runs cannot clobber each other.
    with publication_lock(path.with_name("." + path.name + ".lock")):
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            report = {}
        except (ValueError, RecursionError) as exc:
            raise ValueError(f"Existing report {path.name} is unreadable. Save to a separate --output file.") from exc
        if not isinstance(report, dict):
            raise ValueError(f"Invalid report {path.name}. Save to a separate --output file.")
        other = "in_process" if key == "load_test" else "load_test"
        previous = report.get(other)
        report = {"schema_version": 4, "generated_at": measured["recorded_at"],
                  "target_ms": TARGET_MS, key: measured}
        if isinstance(previous, dict) and previous.get("source_sha256") == measured["source_sha256"]:
            report[other] = previous
        atomic_json(path, report)


def main(argv=None):
    """CLI entry point (`python -m evaluation.benchmark`): run benchmark, hash sources, and save report."""
    parser = argparse.ArgumentParser(description="Benchmark FreeHour response times")
    parser.add_argument("--url", help="base URL of a running FreeHour test server")
    parser.add_argument("--users", type=int, default=20)
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--output", type=Path, default=OUT, help="destination benchmark JSON")
    args = parser.parse_args(argv)
    try:
        if args.url:
            key = "load_test"
            measured = load_test(args.url.rstrip("/"), args.users, args.seconds)
            # Refuse to overwrite a previous valid report when any HTTP error occurred or zero requests succeeded.
            if measured["errors"] or not measured["requests"]:
                print(f"Load test failed: {measured['requests']} completed requests, "
                      f"{measured['errors']} errors {measured['error_counts']}. Report left unchanged.", file=sys.stderr)
                return 1
        else:
            key = "in_process"
            measured = in_process()
        measured["recorded_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        measured["environment"] = {"python": platform.python_version(), "platform": platform.platform(),
            "processor": platform.processor(), "packages": {p: importlib.metadata.version(p)
            for p in ("flask", "numpy", "scikit-learn")}}
        root = Path(__file__).resolve().parents[1]
        # Record byte-level SHA-256 digests of this checkout's runtime and benchmark sources;
        # for `--url` runs, ensure the target server is running the identical checkout.
        sources = [Path(__file__), root / "evaluation" / "artifacts.py", root / "run.py",
                   *sorted((root / "freehour").rglob("*.py")), *sorted((root / "freehour/data").glob("*"))]
        measured["source_sha256"] = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                                     for p in sources if p.is_file()}
        save_measurement(args.output, key, measured)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"Benchmark failed: {exc}\n")
    print(json.dumps({k: v for k, v in measured.items() if k not in ("samples_ms", "source_sha256")}, indent=2))
    print("Saved", args.output.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
