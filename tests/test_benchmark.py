"""A failed or overlapping measurement must preserve previously published evidence."""
import io
import json
from urllib.error import HTTPError

import pytest

from evaluation import benchmark
from evaluation.artifacts import publication_lock


class Reply(io.BytesIO):
    status = 200


def test_failed_http_run_exits_nonzero_and_preserves_last_result(tmp_path, monkeypatch, capsys):
    class Unavailable:
        def open(self, request, timeout):
            raise HTTPError(request.full_url, 503, "busy", {}, None)

    monkeypatch.setattr(benchmark.urllib.request, "build_opener", lambda *args: Unavailable())
    output = tmp_path / "measurement.json"
    output.write_bytes(b'{"previous":"successful"}')
    status = benchmark.main(["--url", "http://127.0.0.1", "--users", "2", "--seconds", "1",
                             "--output", str(output)])
    assert status == 1
    assert "HTTP 503" in capsys.readouterr().err
    assert output.read_bytes() == b'{"previous":"successful"}'


def test_wrong_json_shape_is_a_measurement_error(monkeypatch):
    class WrongDocument:
        def open(self, request, timeout):
            return Reply(b'[]')

    monkeypatch.setattr(benchmark.urllib.request, "build_opener", lambda *args: WrongDocument())
    result = benchmark.load_test("http://127.0.0.1", users=1, seconds=0.01)
    assert result["concurrent_clients"] == 0
    assert result["error_counts"] == {"authentication: ValueError": 1}


def test_report_preserves_only_comparable_phases(tmp_path):
    path = tmp_path / "timings.json"
    first = {"recorded_at": "2026-11-19", "source_sha256": {"app.py": "sample-a"}}
    benchmark.save_measurement(path, "in_process", first)
    benchmark.save_measurement(path, "load_test", first)
    assert json.loads(path.read_text())["in_process"] == first
    second = {**first, "source_sha256": {"app.py": "sample-b"}}
    benchmark.save_measurement(path, "in_process", second)
    assert "load_test" not in json.loads(path.read_text())


def test_unreadable_or_locked_output_is_preserved(tmp_path):
    path = tmp_path / "timings.json"
    path.write_bytes(b'{unfinished')
    measurement = {"recorded_at": "2026-11-19", "source_sha256": {}}
    with pytest.raises(ValueError, match="unreadable"):
        benchmark.save_measurement(path, "in_process", measurement)
    with publication_lock(path.with_name("." + path.name + ".lock")), pytest.raises(RuntimeError):
        benchmark.save_measurement(path, "in_process", measurement)
    assert path.read_bytes() == b'{unfinished'
