"""Which fiscal years a request covers. One rule, shared by the workflow and the agent's tools.

- Years named in the question win.
- Otherwise: the most recent `num_years` fiscal years for which data exists. "Exists" is
  judged on the metrics that were asked for; if none of them has data, on any series
  that does (for example the inputs of a formula).

The model never needs to know today's date: "the last 5 years" means the last 5 fiscal
years the company has reported.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from fra.data.provider import MetricSeries


def select_years(primary_metrics: Sequence[str], series: Mapping[str, MetricSeries], num_years: int,
                 fiscal_years: Sequence[int] = ()) -> list[int]:
    if fiscal_years:
        return sorted(set(fiscal_years))
    primary = [series[m] for m in primary_metrics if m in series and series[m].status == "ok"]
    pool = primary or [s for s in series.values() if s.status == "ok"]
    available = sorted({v.fiscal_year for s in pool for v in s.values})
    return available[-num_years:]
