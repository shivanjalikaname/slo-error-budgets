# Runbook: ErrorBudgetBurn

The `ErrorBudgetBurn` alert means an SLO is spending its error budget faster than it can
afford. The labels tell you which one (`service`, `slo`) and how urgent it is (`severity`).

## Severity

| Severity | Fires when | Budget spent if it continues | Response |
|---|---|---|---|
| `page` | 14.4x burn over 1h **and** 5m, or 6x over 6h and 30m | 2% in 1h, or 5% in 6h | Act now |
| `ticket` | 3x burn over 1d and 2h, or 1x over 3d and 6h | 10% in 1d, or 10% in 3d | Fix this week |

Factors are for a 30-day window; slogen scales them for 7d and 28d windows.
A short window must agree with the long one, so the alert clears soon after the problem stops.

## First five minutes

1. Open the **SLOs / &lt;service&gt;** Grafana dashboard. Check *Burn rate* for when it started
   and *Error budget remaining* for how much is left.
2. Check what changed at that time: deploys, config changes, feature flags, dependencies.
3. If a recent deploy lines up, roll it back first and investigate after.
4. If the errors come from a dependency, follow that team's escalation path and say which SLO
   is affected.

## When the budget is exhausted

`slogen report slos/ --prometheus <url>` shows the state of every SLO. When an SLO shows
`budget exhausted`, the usual policy is to freeze risky releases for that service and spend
the time on reliability until the budget recovers.
