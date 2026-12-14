"""Load and validate SLO definition files.

A file describes one service and its SLOs. Each SLO is a ratio of bad (or good) events to
all events, written as PromQL with a {{window}} placeholder for the rate range.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

WINDOW_PLACEHOLDER = "{{window}}"
SLO_WINDOWS = {"7d": 7, "28d": 28, "30d": 30}
_NAME = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
_LABEL = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


class SpecError(ValueError):
    pass


@dataclass(frozen=True)
class SLO:
    service: str
    name: str
    objective: float  # percent, e.g. 99.9
    window: str
    description: str
    total: str
    errors: str | None = None
    good: str | None = None
    labels: dict[str, str] = field(default_factory=dict)
    runbook_url: str = ""

    @property
    def budget(self) -> float:
        """Allowed error ratio, e.g. 0.001 for 99.9%."""
        return round(1 - self.objective / 100, 10)

    @property
    def window_days(self) -> int:
        return SLO_WINDOWS[self.window]

    def error_ratio_expr(self, window: str) -> str:
        total = self.total.replace(WINDOW_PLACEHOLDER, window)
        if self.errors is not None:
            return f"({self.errors.replace(WINDOW_PLACEHOLDER, window)})\n/\n({total})"
        return f"1 - (\n  ({self.good.replace(WINDOW_PLACEHOLDER, window)})\n  /\n  ({total})\n)"


def _require(cond: bool, where: str, msg: str) -> None:
    if not cond:
        raise SpecError(f"{where}: {msg}")


def _query(raw: dict, key: str, where: str) -> str | None:
    q = raw.get(key)
    if q is None:
        return None
    _require(isinstance(q, str) and q.strip() != "", where, f"sli.{key} must be a PromQL string")
    _require(
        WINDOW_PLACEHOLDER in q,
        where,
        f"sli.{key} must use {WINDOW_PLACEHOLDER} as the rate range, e.g. [{{{{window}}}}]",
    )
    return " ".join(q.split())


def parse(data: dict, source: str = "<spec>") -> list[SLO]:
    _require(isinstance(data, dict), source, "top level must be a mapping")
    unknown = set(data) - {"service", "labels", "runbook_url", "slos"}
    _require(not unknown, source, f"unknown key(s): {', '.join(sorted(unknown))}")
    service = data.get("service")
    _require(
        isinstance(service, str) and bool(_NAME.match(service)),
        source,
        "service must be lowercase letters, digits and dashes",
    )
    labels = data.get("labels") or {}
    _require(
        isinstance(labels, dict) and all(_LABEL.match(k) for k in labels),
        source,
        "labels must be a mapping of valid Prometheus label names",
    )
    reserved = {"service", "slo", "severity", "alertname"} & set(labels)
    _require(not reserved, source, f"labels may not set {', '.join(sorted(reserved))}")
    slos_raw = data.get("slos")
    _require(isinstance(slos_raw, list) and slos_raw, source, "slos must be a non-empty list")

    out, seen = [], set()
    for i, raw in enumerate(slos_raw):
        where = f"{source}: slos[{i}]"
        _require(isinstance(raw, dict), where, "must be a mapping")
        unknown = set(raw) - {"name", "objective", "window", "description", "sli", "runbook_url"}
        _require(not unknown, where, f"unknown key(s): {', '.join(sorted(unknown))}")
        name = raw.get("name")
        _require(
            isinstance(name, str) and bool(_NAME.match(name)),
            where,
            "name must be lowercase letters, digits and dashes",
        )
        _require(name not in seen, where, f"duplicate SLO name {name!r}")
        seen.add(name)
        where = f"{source}: {name}"

        objective = raw.get("objective")
        _require(
            isinstance(objective, (int, float)) and 50 <= objective < 100,
            where,
            "objective must be a percentage from 50 up to (not including) 100",
        )
        _require(objective <= 99.999, where, "objective above 99.999 leaves no usable budget")
        window = str(raw.get("window", "30d"))
        _require(window in SLO_WINDOWS, where, f"window must be one of {sorted(SLO_WINDOWS)}")
        # The fastest page fires at 2% of the budget per hour, a burn rate of 0.48 x days.
        # If that rate times the budget reaches 100% errors, the alert can never fire.
        fastest = 0.48 * SLO_WINDOWS[window] * (1 - objective / 100)
        _require(
            fastest < 1,
            where,
            f"objective {objective}% is too loose for a {window} window: the fast-burn "
            "page would need more than 100% errors to fire. Raise the objective.",
        )

        sli = raw.get("sli")
        _require(isinstance(sli, dict), where, "sli must be a mapping")
        unknown = set(sli) - {"errors", "good", "total"}
        _require(not unknown, where, f"unknown sli key(s): {', '.join(sorted(unknown))}")
        errors, good = _query(sli, "errors", where), _query(sli, "good", where)
        total = _query(sli, "total", where)
        _require(total is not None, where, "sli.total is required")
        _require(
            (errors is None) != (good is None), where, "set exactly one of sli.errors or sli.good"
        )

        out.append(
            SLO(
                service=service,
                name=name,
                objective=float(objective),
                window=window,
                description=str(raw.get("description", "")).strip(),
                total=total,
                errors=errors,
                good=good,
                labels={str(k): str(v) for k, v in labels.items()},
                runbook_url=str(raw.get("runbook_url") or data.get("runbook_url") or ""),
            )
        )
    return out


def load(path: str | Path) -> list[SLO]:
    path = Path(path)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise SpecError(f"{path}: invalid YAML ({exc})") from exc
    return parse(data, str(path))


def load_dir(directory: str | Path) -> dict[str, list[SLO]]:
    """Return {service: [SLO, ...]} for every *.yaml/*.yml file, rejecting duplicate services."""
    files = sorted(Path(directory).glob("*.y*ml"))
    if not files:
        raise SpecError(f"{directory}: no SLO files (*.yaml) found")
    by_service: dict[str, list[SLO]] = {}
    for f in files:
        slos = load(f)
        service = slos[0].service
        if service in by_service:
            raise SpecError(f"{f}: service {service!r} is defined in more than one file")
        by_service[service] = slos
    return by_service
