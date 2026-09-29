"""Golden runs: freeze a validated live run into an offline regression test.

Idea (also called "approval" or "snapshot" testing): once you have checked a real run by
hand, you record everything it depended on:
- the real SEC data it used (trimmed to the tags we use), and
- the real LLM outputs (the plan and the written report).
A test then replays the run offline — no network, no API key, no randomness — and
requires the exact same companies, values, indicators, sources and validation result.

What this protects: every deterministic part of the pipeline (EDGAR normalisation, year
selection, formulas, source assignment, validation, rendering) against accidental change
on REAL data. What it does NOT test: whether the LLM would still write the same plan —
that is what the live evals are for.

Record with:  uv run fra golden record runs/<run-folder> --name <short_name>
"""

from __future__ import annotations

import json
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fra.data.edgar import tickers as ticker_lookup
from fra.data.edgar.concepts import US_GAAP_CANDIDATES
from fra.data.edgar.provider import COMPANYFACTS_URL, TICKERS_URL, extract_annual_metrics
from fra.data.provider import Company, CompanyResolution, MetricSeries
from fra.errors import NotFound
from fra.llm.types import LLMResponse, Usage
from fra.trace import RunTrace

GOLDEN_DIR = Path("tests/fixtures/golden")
FLOAT_TOLERANCE = 1e-12


# ----------------------------------------------------------------------------------------
# Recording
# ----------------------------------------------------------------------------------------

def trim_companyfacts(facts_json: dict[str, Any]) -> dict[str, Any]:
    """Keep only the US-GAAP tags our concept mapping can use (a full file can be megabytes)."""
    wanted = {tag for tags in US_GAAP_CANDIDATES.values() for tag in tags}
    us_gaap = facts_json.get("facts", {}).get("us-gaap", {})
    return {
        "cik": facts_json.get("cik"),
        "entityName": facts_json.get("entityName"),
        "facts": {"us-gaap": {tag: data for tag, data in us_gaap.items() if tag in wanted}},
    }


def subset_tickers(tickers_json: dict[str, Any], queries: list[str]) -> dict[str, Any]:
    """Keep every ticker row that could match one of the queries.

    Resolution only matches a row by exact ticker or when the query's words appear in the
    name, so keeping all rows sharing a word (or the ticker) preserves the outcome,
    including ambiguity.
    """
    words = {w for q in queries for w in ticker_lookup.normalize_name(q).split()}
    tickers_upper = {q.strip().upper().replace(".", "-") for q in queries}
    kept = {}
    for key, row in tickers_json.items():
        name_words = set(ticker_lookup.normalize_name(row["title"]).split())
        if row["ticker"].upper() in tickers_upper or words & name_words:
            kept[key] = row
    return kept


def expected_from_run(data: dict[str, Any], report: dict[str, Any], llm_calls: int) -> dict[str, Any]:
    metrics: dict[str, dict] = {}
    formulas: dict[str, dict] = {}
    for c in data["companies"]:
        cik = c["company"]["source_company_id"]
        metrics[cik] = {name: {str(v["fiscal_year"]): v["value"] for v in s["values"]} for name, s in c["metrics"].items()}
        formulas[cik] = {name: {str(v["fiscal_year"]): v["value"] for v in fs["values"]} for name, fs in c["formulas"].items()}
    validation = report.get("validation")
    return {
        "companies": [c["company"]["source_company_id"] for c in data["companies"]],
        "fiscal_years": {c["company"]["source_company_id"]: c["fiscal_years"] for c in data["companies"]},
        "metrics": metrics,
        "formulas": formulas,
        "sources": [s["accession"] for s in data["sources"].values()],
        "validation": None if validation is None else {"ok": validation["ok"],
                                                        "numbers_checked": validation["numbers_checked"]},
        "llm_calls": llm_calls,
    }


def record(run_dir: str | Path, name: str, fetch_json: Callable[[str], Any], out_root: Path = GOLDEN_DIR) -> Path:
    """Create tests/fixtures/golden/<name>/ from a run folder, then verify the replay matches."""
    if not re.fullmatch(r"[a-z0-9_]+", name):
        raise ValueError("name must be lowercase letters, digits and underscores")
    run_dir = Path(run_dir)
    plan = json.loads((run_dir / "plan.json").read_text(encoding="utf-8"))
    data = json.loads((run_dir / "data.json").read_text(encoding="utf-8"))
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    written_path = run_dir / "written.json"

    answers = [json.dumps(plan)]
    if written_path.exists():
        answers.append(written_path.read_text(encoding="utf-8"))
        if report.get("validation") and not report["validation"]["ok"]:
            # The run ended with warnings: replay needs the same report for the corrective call too.
            answers.append(answers[-1])

    out = out_root / name
    (out / "companyfacts").mkdir(parents=True, exist_ok=True)
    (out / "tickers.json").write_text(
        json.dumps(subset_tickers(fetch_json(TICKERS_URL), plan["companies"]), indent=1), encoding="utf-8")
    for c in data["companies"]:
        cik = c["company"]["source_company_id"]
        trimmed = trim_companyfacts(fetch_json(COMPANYFACTS_URL.format(cik=cik)))
        (out / "companyfacts" / f"CIK{cik}.json").write_text(json.dumps(trimmed), encoding="utf-8")

    case = {
        "question": report["question"],
        "lang": report["lang"],
        "answers": answers,
        "expected": expected_from_run(data, report, llm_calls=len(answers)),
    }
    (out / "case.json").write_text(json.dumps(case, indent=1, ensure_ascii=False), encoding="utf-8")

    problems = compare(case["expected"], replay(out))
    if problems:
        raise RuntimeError(
            "The recorded data does not reproduce the run (the SEC data may have changed since the run):\n- "
            + "\n- ".join(problems)
        )
    return out


# ----------------------------------------------------------------------------------------
# Replaying
# ----------------------------------------------------------------------------------------

class GoldenProvider:
    """A FinancialDataProvider that serves the recorded files instead of the network."""

    name = "golden_edgar"

    def __init__(self, golden_dir: Path):
        self.dir = golden_dir
        self._tickers = json.loads((golden_dir / "tickers.json").read_text(encoding="utf-8"))

    def resolve_company(self, query: str) -> CompanyResolution:
        return ticker_lookup.resolve(query, self._tickers)

    def get_annual_metrics(self, company: Company, metrics: list[str]) -> dict[str, MetricSeries]:
        path = self.dir / "companyfacts" / f"CIK{company.source_company_id}.json"
        if not path.exists():
            raise NotFound(f"no recorded data for CIK {company.source_company_id}")
        return extract_annual_metrics(json.loads(path.read_text(encoding="utf-8")), company, metrics)


class ReplayLLM:
    """Returns the recorded LLM outputs in order; fails loudly if asked for more."""

    def __init__(self, answers: list[str], model: str = "replay"):
        self.answers = list(answers)
        self.model = model
        self.calls = 0

    def complete(self, messages, **kwargs) -> LLMResponse:
        if not self.answers:
            raise AssertionError("The replay needed an extra LLM call: the run no longer validates as it did.")
        self.calls += 1
        return LLMResponse(text=self.answers.pop(0), model=self.model, finish_reason="stop", usage=Usage(),
                           latency_ms=0, cost_usd=0.0)


def replay(golden_dir: Path):
    from fra.agent.workflow import ResearchWorkflow

    case = json.loads((golden_dir / "case.json").read_text(encoding="utf-8"))
    runs = Path(tempfile.mkdtemp(prefix="golden-replay-"))
    workflow = ResearchWorkflow(provider=GoldenProvider(golden_dir), llm=ReplayLLM(case["answers"]),
                                trace=RunTrace(runs, label=golden_dir.name), lang=case["lang"])
    return workflow.run(case["question"])


def compare(expected: dict[str, Any], result) -> list[str]:
    """List every difference between a recorded expectation and a replayed run."""
    problems: list[str] = []
    got_companies = [c.company.source_company_id for c in result.data.companies]
    if got_companies != expected["companies"]:
        problems.append(f"companies: expected {expected['companies']}, got {got_companies}")
    for c in result.data.companies:
        cik = c.company.source_company_id
        if c.fiscal_years != expected["fiscal_years"].get(cik):
            problems.append(f"{cik} fiscal years: expected {expected['fiscal_years'].get(cik)}, got {c.fiscal_years}")
        got_m = {n: {str(v.fiscal_year): v.value for v in s.values} for n, s in c.metrics.items()}
        if got_m != expected["metrics"].get(cik):
            problems.append(f"{cik} metrics differ: expected {expected['metrics'].get(cik)}, got {got_m}")
        for name, fs in c.formulas.items():
            want = expected["formulas"].get(cik, {}).get(name, {})
            for v in fs.values:
                w = want.get(str(v.fiscal_year))
                same = (v.value is None and w is None) or (
                    v.value is not None and w is not None and abs(v.value - w) <= FLOAT_TOLERANCE)
                if not same:
                    problems.append(f"{cik} {name} FY{v.fiscal_year}: expected {w}, got {v.value}")
    got_sources = [s.accession for s in result.data.sources.values()]
    if got_sources != expected["sources"]:
        problems.append(f"sources: expected {expected['sources']}, got {got_sources}")
    v = result.validation
    got_validation = None if v is None else {"ok": v.ok, "numbers_checked": v.numbers_checked}
    if got_validation != expected["validation"]:
        problems.append(f"validation: expected {expected['validation']}, got {got_validation}")
    if result.trace.llm_calls != expected["llm_calls"]:
        problems.append(f"LLM calls: expected {expected['llm_calls']}, got {result.trace.llm_calls}")
    return problems


def golden_dirs(root: Path = GOLDEN_DIR) -> list[Path]:
    return sorted(p for p in root.iterdir() if (p / "case.json").exists()) if root.exists() else []
