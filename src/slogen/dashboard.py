"""Grafana dashboard (JSON model) per service, built only from the generated recording rules."""

from __future__ import annotations

import json

from .rules import ratio_metric
from .spec import SLO

DS = {"type": "prometheus", "uid": "${datasource}"}


def _sel(slo: SLO) -> str:
    return f'service="{slo.service}",slo="{slo.name}"'


def _stat(
    pid: int, title: str, expr: str, x: int, y: int, unit: str, steps: list[dict], decimals: int = 3
) -> dict:
    return {
        "id": pid,
        "type": "stat",
        "title": title,
        "datasource": DS,
        "gridPos": {"h": 5, "w": 6, "x": x, "y": y},
        "targets": [{"refId": "A", "expr": expr, "datasource": DS}],
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                "decimals": decimals,
                "thresholds": {"mode": "absolute", "steps": steps},
            },
            "overrides": [],
        },
        "options": {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "background"},
    }


def _timeseries(
    pid: int,
    title: str,
    targets: list[tuple[str, str]],
    x: int,
    y: int,
    unit: str,
    threshold: float | None = None,
) -> dict:
    defaults: dict = {"unit": unit, "custom": {"lineWidth": 2}}
    if threshold is not None:
        defaults["custom"]["thresholdsStyle"] = {"mode": "dashed"}
        defaults["thresholds"] = {
            "mode": "absolute",
            "steps": [{"color": "green", "value": None}, {"color": "red", "value": threshold}],
        }
    return {
        "id": pid,
        "type": "timeseries",
        "title": title,
        "datasource": DS,
        "gridPos": {"h": 8, "w": 12, "x": x, "y": y},
        "targets": [
            {"refId": chr(65 + i), "expr": e, "legendFormat": legend, "datasource": DS}
            for i, (e, legend) in enumerate(targets)
        ],
        "fieldConfig": {"defaults": defaults, "overrides": []},
    }


def build(slos: list[SLO]) -> dict:
    service = slos[0].service
    panels: list[dict] = []
    pid, y = 1, 0
    for slo in slos:
        sel = _sel(slo)
        panels.append(
            {
                "id": pid,
                "type": "row",
                "title": f"{slo.name}: {slo.objective:g}% over {slo.window}",
                "collapsed": False,
                "gridPos": {"h": 1, "w": 24, "x": 0, "y": y},
            }
        )
        pid, y = pid + 1, y + 1
        target = slo.objective / 100
        panels += [
            _stat(
                pid,
                f"SLI ({slo.window})",
                f"1 - {ratio_metric(slo.window)}{{{sel}}}",
                0,
                y,
                "percentunit",
                [{"color": "red", "value": None}, {"color": "green", "value": target}],
                decimals=4,
            ),
            _stat(
                pid + 1,
                "Error budget remaining",
                f"slo:error_budget_remaining:ratio{{{sel}}}",
                6,
                y,
                "percentunit",
                [
                    {"color": "red", "value": None},
                    {"color": "orange", "value": 0.25},
                    {"color": "green", "value": 0.5},
                ],
                decimals=1,
            ),
            _stat(
                pid + 2,
                "Burn rate (1h)",
                f"{ratio_metric('1h')}{{{sel}}} / {slo.budget:g}",
                12,
                y,
                "none",
                [
                    {"color": "green", "value": None},
                    {"color": "orange", "value": 1},
                    {"color": "red", "value": 6},
                ],
                decimals=2,
            ),
            _stat(
                pid + 3,
                "Objective",
                f"slo:objective:ratio{{{sel}}}",
                18,
                y,
                "percentunit",
                [{"color": "blue", "value": None}],
                decimals=3,
            ),
        ]
        pid, y = pid + 4, y + 5
        panels += [
            _timeseries(
                pid,
                "Burn rate (1 = spending exactly the budget)",
                [(f"{ratio_metric(w)}{{{sel}}} / {slo.budget:g}", w) for w in ("5m", "1h", "6h")],
                0,
                y,
                "none",
                threshold=1,
            ),
            _timeseries(
                pid + 1,
                "Error budget remaining",
                [(f"slo:error_budget_remaining:ratio{{{sel}}}", "remaining")],
                12,
                y,
                "percentunit",
                threshold=0,
            ),
        ]
        pid, y = pid + 2, y + 8
    return {
        "uid": f"slo-{service}"[:40],
        "title": f"SLOs / {service}",
        "tags": ["slo", "generated"],
        "timezone": "utc",
        "schemaVersion": 39,
        "time": {"from": "now-7d", "to": "now"},
        "refresh": "5m",
        "templating": {
            "list": [
                {
                    "name": "datasource",
                    "type": "datasource",
                    "query": "prometheus",
                    "label": "Prometheus",
                }
            ]
        },
        "panels": panels,
        "description": "Generated by slogen. Edit the SLO file, not this dashboard.",
    }


def render(slos: list[SLO]) -> str:
    return json.dumps(build(slos), indent=2) + "\n"
