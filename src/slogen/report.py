"""Read current SLO status from a running Prometheus that loads the generated rules."""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .rules import ratio_metric
from .spec import SLO


class PrometheusError(Exception):
    pass


@dataclass(frozen=True)
class Status:
    slo: SLO
    sli: float | None
    budget_remaining: float | None
    burn_1h: float | None

    @property
    def state(self) -> str:
        if self.budget_remaining is None:
            return "no data"
        if self.budget_remaining <= 0:
            return "budget exhausted"
        if self.budget_remaining < 0.25:
            return "at risk"
        return "healthy"


def _query(base_url: str, expr: str, timeout: float) -> float | None:
    if not base_url.startswith(("http://", "https://")):
        raise PrometheusError("Prometheus URL must start with http:// or https://")
    url = f"{base_url.rstrip('/')}/api/v1/query?{urllib.parse.urlencode({'query': expr})}"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 (scheme checked)
            body = json.loads(resp.read())
    except (OSError, ValueError) as exc:
        raise PrometheusError(f"query failed: {exc}") from exc
    if body.get("status") != "success":
        raise PrometheusError(f"query failed: {body.get('error', 'unknown error')}")
    result = body["data"]["result"]
    if not result:
        return None
    value = float(result[0]["value"][1])
    return None if value != value else value  # NaN (no traffic) -> no data


def collect(slos: list[SLO], base_url: str, timeout: float = 10.0) -> list[Status]:
    out = []
    for slo in slos:
        sel = f'{{service="{slo.service}",slo="{slo.name}"}}'
        err = _query(base_url, f"{ratio_metric(slo.window)}{sel}", timeout)
        burn = _query(base_url, f"{ratio_metric('1h')}{sel}", timeout)
        out.append(
            Status(
                slo=slo,
                sli=None if err is None else 1 - err,
                budget_remaining=_query(
                    base_url, f"slo:error_budget_remaining:ratio{sel}", timeout
                ),
                burn_1h=None if burn is None else burn / slo.budget,
            )
        )
    return out


def _pct(x: float | None, digits: int = 3) -> str:
    return "n/a" if x is None else f"{x * 100:.{digits}f}%"


def to_markdown(statuses: list[Status]) -> str:
    lines = [
        "| Service | SLO | Objective | SLI | Budget left | Burn (1h) | State |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for s in statuses:
        burn = "n/a" if s.burn_1h is None else f"{s.burn_1h:.2f}x"
        lines.append(
            f"| {s.slo.service} | {s.slo.name} | {s.slo.objective:g}% over {s.slo.window} | "
            f"{_pct(s.sli)} | {_pct(s.budget_remaining, 1)} | {burn} | {s.state} |"
        )
    return "\n".join(lines)
