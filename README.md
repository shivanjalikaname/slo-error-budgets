# slo-error-budgets

[![ci](https://github.com/shivanjalikaname/slo-error-budgets/actions/workflows/ci.yml/badge.svg)](https://github.com/shivanjalikaname/slo-error-budgets/actions/workflows/ci.yml)

Write an SLO in ten lines of YAML. Get the Prometheus recording rules, multiwindow burn-rate
alerts and a Grafana dashboard for it, generated, tested and kept in sync by CI.

Hand-written SLO alerts tend to go wrong in the same ways: a single threshold that pages at 3am
for a blip, or one that only fires after the month's budget is already gone. This repo
generates the **multiwindow, multi-burn-rate** alerts described in the Google SRE Workbook, so
on-call gets paged for real budget burn and gets a ticket for slow leaks.

## What you write

```yaml
# slos/checkout-api.yaml
service: checkout-api
labels:
  team: payments
runbook_url: https://github.com/shivanjalikaname/slo-error-budgets/blob/main/docs/runbook.md

slos:
  - name: availability
    objective: 99.9      # percent
    window: 30d          # 7d, 28d or 30d
    sli:
      errors: sum(rate(http_requests_total{job="checkout-api",code=~"5.."}[{{window}}]))
      total: sum(rate(http_requests_total{job="checkout-api"}[{{window}}]))
```

Use `errors` (bad events) or `good` (good events, e.g. latency buckets) together with `total`.
`{{window}}` is filled in for every rate window the alerts need.

## What you get

| Output | Contents |
|---|---|
| [`rules/<service>.rules.yml`](rules/) | `slo:sli_error:ratio_rate{5m,30m,1h,2h,6h,1d,3d}` and the SLO window, `slo:error_budget_remaining:ratio`, `slo:objective:ratio`, and two `ErrorBudgetBurn` alerts |
| [`dashboards/<service>.json`](dashboards/) | Grafana dashboard: SLI, budget remaining, burn rate (now and over time), objective |

The alerts, for a 30-day 99.9% SLO:

| Severity | Condition | Meaning |
|---|---|---|
| `page` | error ratio > 14.4x budget over **1h and 5m**, or > 6x over **6h and 30m** | 2% of the month's budget gone in an hour |
| `ticket` | > 3x over **1d and 2h**, or > 1x over **3d and 6h** | 10% gone in a day, or a slow steady leak |

The short window makes alerts stop soon after the problem does. Factors are scaled for 7d and
28d windows. A spec that could never page (for example 90% over 30 days, where 14.4x the budget
is more than 100% errors) is rejected instead of silently generating a dead alert.

## Usage

```bash
pip install -e .

slogen generate slos/          # writes rules/ and dashboards/, removes files for deleted SLOs
slogen check slos/             # CI: exit 1 if generated files are missing, edited or stale
slogen report slos/ --prometheus http://localhost:9090 --fail-below 0.25
```

`report` prints a status table from a Prometheus that has loaded the rules:

```
| Service | SLO | Objective | SLI | Budget left | Burn (1h) | State |
|---|---|---:|---:|---:|---:|---|
| checkout-api | availability | 99.9% over 30d | 99.920% | 20.0% | 2.00x | at risk |
```

`--fail-below` makes it usable as a release gate: a deploy pipeline can refuse to ship to a
service whose error budget is nearly spent.

Load the rules in Prometheus:

```yaml
# prometheus.yml
rule_files:
  - /etc/prometheus/slo-rules/*.rules.yml
```

On Kubernetes with the Prometheus Operator, wrap each file's `groups:` in a `PrometheusRule`.

## How it is tested

- **pytest** (38 tests): spec validation, burn-rate factors against the SRE Workbook table,
  rendering, drift detection and the `report` command against a stub Prometheus API.
- **promtool** in CI against the real Prometheus image: `check rules` on every generated file,
  and [alert unit tests](tests/promtool/checkout-api.test.yml) that replay an incident
  (5% errors for two hours) and assert the page fires, nothing fires while healthy, and the
  page clears after recovery while the slow-burn ticket stays.
- **slogen check** fails CI if someone edits a generated file by hand or forgets to regenerate.

## Layout

```
slos/                 SLO definitions (the only files you edit)
rules/                generated Prometheus rules
dashboards/           generated Grafana dashboards
src/slogen/           generator: spec.py, rules.py, dashboard.py, report.py, cli.py
tests/                pytest suite and promtool alert tests
docs/runbook.md       what to do when ErrorBudgetBurn fires
```

## License

MIT
