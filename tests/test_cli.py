import json
import shutil
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from slogen.cli import main

EXAMPLES = Path(__file__).resolve().parent.parent / "slos"


@pytest.fixture
def workdir(tmp_path):
    shutil.copytree(EXAMPLES, tmp_path / "slos")
    return tmp_path


def run(workdir, *args):
    return main(
        [
            *args,
            str(workdir / "slos"),
            "--rules",
            str(workdir / "rules"),
            "--dashboards",
            str(workdir / "dashboards"),
        ]
    )


def test_generate_then_check_passes(workdir, capsys):
    assert run(workdir, "generate") == 0
    assert (workdir / "rules" / "checkout-api.rules.yml").exists()
    assert (workdir / "dashboards" / "search-api.json").exists()
    assert run(workdir, "check") == 0
    assert "up to date" in capsys.readouterr().out


def test_check_detects_edits_missing_and_orphans(workdir, capsys):
    run(workdir, "generate")
    rule = workdir / "rules" / "checkout-api.rules.yml"
    rule.write_text(rule.read_text() + "# hand edit\n")
    (workdir / "dashboards" / "search-api.json").unlink()
    (workdir / "rules" / "old-service.rules.yml").write_text("groups: []\n")
    assert run(workdir, "check") == 1
    err = capsys.readouterr().err
    assert "out of date" in err and "missing" in err and "orphaned" in err


def test_generate_removes_orphans(workdir):
    (workdir / "rules").mkdir()
    orphan = workdir / "rules" / "old-service.rules.yml"
    orphan.write_text("groups: []\n")
    run(workdir, "generate")
    assert not orphan.exists()


def test_bad_spec_exits_2(workdir, capsys):
    (workdir / "slos" / "broken.yaml").write_text("service: Bad Name\nslos: []\n")
    assert run(workdir, "generate") == 2
    assert "service must be" in capsys.readouterr().err


class _Prom(BaseHTTPRequestHandler):
    values: dict = {}

    def do_GET(self):
        query = parse_qs(urlparse(self.path).query)["query"][0]
        metric = query.split("{")[0]
        value = self.values.get(metric)
        result = [] if value is None else [{"metric": {}, "value": [0, str(value)]}]
        body = json.dumps(
            {"status": "success", "data": {"resultType": "vector", "result": result}}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def prometheus():
    server = HTTPServer(("127.0.0.1", 0), _Prom)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()


def test_report_reads_budget_and_fails_below_threshold(workdir, prometheus, capsys):
    _Prom.values = {
        "slo:sli_error:ratio_rate30d": 0.0008,
        "slo:sli_error:ratio_rate7d": 0.001,
        "slo:sli_error:ratio_rate1h": 0.002,
        "slo:error_budget_remaining:ratio": 0.2,
    }
    url = f"http://127.0.0.1:{prometheus.server_port}"
    assert main(["report", str(workdir / "slos"), "--prometheus", url]) == 0
    out = capsys.readouterr().out
    assert (
        "| checkout-api | availability | 99.9% over 30d | 99.920% | 20.0% | 2.00x | at risk |"
        in out
    )
    assert main(["report", str(workdir / "slos"), "--prometheus", url, "--fail-below", "0.25"]) == 1


def test_report_handles_missing_data(workdir, prometheus, capsys):
    _Prom.values = {}
    url = f"http://127.0.0.1:{prometheus.server_port}"
    assert main(["report", str(workdir / "slos"), "--prometheus", url]) == 0
    assert "no data" in capsys.readouterr().out


def test_report_rejects_non_http_url(workdir, capsys):
    assert main(["report", str(workdir / "slos"), "--prometheus", "file:///etc/passwd"]) == 2
    assert "http://" in capsys.readouterr().err
