"""The Phase 1 research workflow: plan (LLM) → execute (code) → write (LLM) → validate & render (code).

Read this file top to bottom to follow a run. The division of labour (ADR-0004):
- The LLM is called exactly twice (plus at most one repair each): to interpret the
  question and to write the narrative.
- Everything that has a correct answer — which company, which values, which ratio —
  is decided by deterministic code in `execute()`.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from fra.agent.assembly import (
    ambiguous_limitation,
    assemble_company,
    assign_sources,
    no_data_limitation,
    not_found_limitation,
    out_of_scope_limitation,
)
from fra.agent.schemas import CompanyData, ResearchData, ResearchPlan, WrittenReport
from fra.agent.validate import ValidationResult, validate
from fra.analysis import formulas as fx
from fra.analysis.years import select_years
from fra.data.provider import METRICS, FinancialDataProvider, MetricSeries
from fra.errors import BudgetExceeded, NotFound
from fra.llm.structured import complete_structured
from fra.llm.types import LLMClient, LLMResponse, Message
from fra.report.format import format_currency, format_formula_value
from fra.report.render import LoopSummary, RunMeta, render_markdown
from fra.trace import RunTrace

PROMPTS = Path(__file__).parent / "prompts"
LANGUAGE_NAMES = {"en": "English", "pt": "Brazilian Portuguese"}


@dataclass
class RunResult:
    question: str
    lang: str
    plan: ResearchPlan
    data: ResearchData
    written: WrittenReport | None
    validation: ValidationResult | None
    markdown: str
    run_dir: Path
    trace: RunTrace
    loop: LoopSummary | None = None     # agent mode only: how the research step ended


class ResearchWorkflow:
    mode = "workflow"

    def __init__(
        self,
        *,
        provider: FinancialDataProvider,
        llm: LLMClient,
        trace: RunTrace,
        lang: str = "en",
        max_cost_usd: float = 0.10,
    ):
        self.provider = provider
        self.llm = llm
        self.trace = trace
        self.lang = lang
        self.max_cost_usd = max_cost_usd

    # ------------------------------------------------------------------------------------
    # Orchestration
    # ------------------------------------------------------------------------------------

    def run(self, question: str) -> RunResult:
        self.trace.event({"event": "run_start", "question": question, "lang": self.lang,
                          "model": self.llm.model, "provider": self.provider.name, "mode": self.mode})

        plan, data = self.research(question)
        return self.report(question, plan, data)

    def research(self, question: str) -> tuple[ResearchPlan, ResearchData]:
        """What to show and the data for it. Agent mode replaces only this (fra.agent.loop)."""
        plan = self.plan(question)
        self.trace.save("plan.json", plan.model_dump_json(indent=2))

        data = self.execute(plan)
        self.trace.save("data.json", data.model_dump_json(indent=2))
        return plan, data

    def report(self, question: str, plan: ResearchPlan, data: ResearchData) -> RunResult:
        """Write, validate, render and save. The same in both modes."""
        loop = self.loop_summary()
        written: WrittenReport | None = None
        validation: ValidationResult | None = None
        if self.writes_report(data):
            written, validation = self.write(question, plan, data)
            self.trace.save("written.json", written.model_dump_json(indent=2))

        meta = RunMeta(
            model=self.llm.model,
            input_tokens=self.trace.input_tokens,
            output_tokens=self.trace.output_tokens,
            cost_usd=self.trace.cost_usd if self.trace.cost_known else None,
            generated=datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z"),
        )
        markdown = render_markdown(question, self.lang, plan, data, written, validation, meta, loop)
        self.trace.save("report.md", markdown)
        report = {
            "question": question,
            "lang": self.lang,
            "plan": plan.model_dump(),
            "data": data.model_dump(mode="json"),
            "written": written.model_dump() if written else None,
            "validation": None if validation is None else {
                "ok": validation.ok, "numbers_checked": validation.numbers_checked, "issues": validation.issues()},
            "meta": meta.__dict__,
        }
        if loop is not None:     # an added key: workflow reports keep exactly their Phase 1 keys
            report["agent"] = {"mode": self.mode, **asdict(loop)}
        self.trace.save("report.json", json.dumps(report, indent=2, ensure_ascii=False, default=str))
        self.trace.event({"event": "run_end", "llm_calls": self.trace.llm_calls,
                          "input_tokens": self.trace.input_tokens, "output_tokens": self.trace.output_tokens,
                          "cost_usd": meta.cost_usd,
                          "validation_ok": None if validation is None else validation.ok})
        return RunResult(question, self.lang, plan, data, written, validation, markdown, self.trace.dir, self.trace,
                         loop)

    def writes_report(self, data: ResearchData) -> bool:
        """Whether the writer is called: only when there is data to write about."""
        return bool(data.companies)

    def loop_summary(self) -> LoopSummary | None:
        """How an agent's research step ended; None in workflow mode, which has no loop."""
        return None

    def _on_llm_response(self, response: LLMResponse, step: str) -> None:
        self.trace.llm_call(response, step)

    def _check_budget(self) -> None:
        if self.trace.cost_known and self.trace.cost_usd >= self.max_cost_usd:
            raise BudgetExceeded(
                f"Run stopped: estimated cost ${self.trace.cost_usd:.4f} reached the limit of "
                f"${self.max_cost_usd:.2f} (MAX_COST_PER_RUN_USD)."
            )

    # ------------------------------------------------------------------------------------
    # Step 1 — plan (LLM)
    # ------------------------------------------------------------------------------------

    def plan(self, question: str) -> ResearchPlan:
        metrics = "\n".join(f"- `{m.name}`: {m.description}" for m in METRICS.values())
        formulas = "\n".join(f"- `{f.name}`: {f.definition_en}" for f in fx.FORMULAS.values())
        system = (PROMPTS / "planner.md").read_text(encoding="utf-8").format(metrics=metrics, formulas=formulas)
        self._check_budget()
        plan = complete_structured(
            self.llm,
            [Message(role="system", content=system), Message(role="user", content=question)],
            ResearchPlan,
            schema_name="research_plan",
            temperature=0.0,
            on_response=self._on_llm_response,
            step="plan",
        )
        self.trace.event({"event": "plan", **plan.model_dump()})
        return plan

    # ------------------------------------------------------------------------------------
    # Step 2 — execute (deterministic code only)
    # ------------------------------------------------------------------------------------

    def execute(self, plan: ResearchPlan) -> ResearchData:
        limitations: list[str] = [out_of_scope_limitation(p) for p in plan.out_of_scope_parts]
        needed = list(dict.fromkeys([*plan.metrics, *sorted(fx.required_metrics(plan.formulas))]))
        resolutions = []
        companies: list[CompanyData] = []

        for query in plan.companies:
            resolution = self.provider.resolve_company(query)
            resolutions.append(resolution)
            self.trace.event({"event": "resolve_company", "query": query, "status": resolution.status,
                              "company": resolution.company.name if resolution.company else None,
                              "candidates": [c.name for c in resolution.candidates]})
            if resolution.status == "ambiguous":
                limitations.append(ambiguous_limitation(resolution))
                continue
            if resolution.status == "not_found" or resolution.company is None:
                limitations.append(not_found_limitation(query))
                continue

            company = resolution.company
            try:
                series = self.provider.get_annual_metrics(company, needed) if needed else {}
            except NotFound:
                limitations.append(no_data_limitation(company))
                continue

            years = self._select_years(plan, series)
            # From here on the agent mode does the same: see fra.agent.assembly.
            data, notes = assemble_company(company, series, metrics=plan.metrics, formulas=plan.formulas, years=years)
            companies.append(data)
            limitations += notes

        sources, source_facts = assign_sources(companies)
        data = ResearchData(resolutions=resolutions, companies=companies, sources=sources,
                            source_facts=source_facts, limitations=limitations)
        self.trace.event({"event": "execute", "companies": [c.company.name for c in companies],
                          "sources": len(sources), "limitations": limitations})
        return data

    @staticmethod
    def _select_years(plan: ResearchPlan, series: dict[str, MetricSeries]) -> list[int]:
        return select_years(plan.metrics, series, plan.num_years, plan.fiscal_years)

    # ------------------------------------------------------------------------------------
    # Step 3 — write (LLM) + validate (code), with one corrective retry
    # ------------------------------------------------------------------------------------

    def write(self, question: str, plan: ResearchPlan, data: ResearchData) -> tuple[WrittenReport, ValidationResult]:
        advice = (
            "The user asked for investment advice: start the summary by stating plainly that you cannot give "
            "investment advice, then give the factual overview."
            if plan.is_advice_request else ""
        )
        system = (PROMPTS / "writer.md").read_text(encoding="utf-8").format(
            language_name=LANGUAGE_NAMES[self.lang],
            advice_instruction=advice,
            question=question,
            data_json=json.dumps(writer_payload(data, self.lang), ensure_ascii=False, indent=1),
        )
        messages = [Message(role="system", content=system), Message(role="user", content="Write the report now.")]

        self._check_budget()
        written = complete_structured(self.llm, messages, WrittenReport, schema_name="written_report",
                                      on_response=self._on_llm_response, step="write")
        result = validate(written, data, self.lang)
        self.trace.event({"event": "validation", "attempt": 1, "ok": result.ok,
                          "numbers_checked": result.numbers_checked, "dates_checked": result.dates_checked,
                          "issues": result.issues()})
        if result.ok:
            return written, result

        # One corrective attempt: show the model exactly what failed.
        feedback = (
            "Automatic checks found these problems in your report:\n- " + "\n- ".join(result.issues())
            + "\nRewrite the report fixing them. Use only numbers copied exactly from the `display` fields, "
              "and cite only source IDs that exist. Return the full corrected JSON object."
        )
        self._check_budget()
        messages += [Message(role="assistant", content=written.model_dump_json()),
                     Message(role="user", content=feedback)]
        written = complete_structured(self.llm, messages, WrittenReport, schema_name="written_report",
                                      on_response=self._on_llm_response, step="write_fix")
        result = validate(written, data, self.lang)
        self.trace.event({"event": "validation", "attempt": 2, "ok": result.ok,
                          "numbers_checked": result.numbers_checked, "dates_checked": result.dates_checked,
                          "issues": result.issues()})
        return written, result


# ----------------------------------------------------------------------------------------
# Helpers (pure functions)
# ----------------------------------------------------------------------------------------

def writer_payload(data: ResearchData, lang: str) -> dict:
    """The compact view of the data sent to the writer: display strings and source IDs, no raw dumps.

    Keeping this small is the biggest cost lever in the project (every token here is paid for).
    """
    label_key = "label_pt" if lang == "pt" else "label_en"
    acc_to_id = {src.accession: sid for sid, src in data.sources.items()}
    companies = []
    for c in data.companies:
        metrics = {}
        for name, s in c.metrics.items():
            if s.status != "ok":
                continue
            metrics[name] = {
                "label": getattr(METRICS[name], label_key),
                "values": [{"fy": v.fiscal_year, "period_end": str(v.period_end),
                            "display": format_currency(v.value, v.currency, lang),
                            "source": acc_to_id[v.source.accession]} for v in s.values],
            }
        indicators = {}
        for name, fs in c.formulas.items():
            f = fx.FORMULAS[name]
            rows = []
            for fv in fs.values:
                if fv.status == "ok" and fv.value is not None:
                    rows.append({"fy": fv.fiscal_year,
                                 "display": format_formula_value(fv.value, f.display, "USD", lang),
                                 "sources": sorted({acc_to_id[i.accession] for i in fv.inputs
                                                    if i.accession in acc_to_id})})
                else:
                    rows.append({"fy": fv.fiscal_year, "not_available": fv.note})
            indicators[name] = {"label": getattr(f, label_key),
                                "definition": f.definition_pt if lang == "pt" else f.definition_en,
                                "values": rows}
        companies.append({"name": c.company.name, "cik": c.company.source_company_id,
                          "tickers": c.company.tickers, "fiscal_years": c.fiscal_years,
                          "metrics": metrics, "indicators": indicators})
    return {
        "companies": companies,
        "sources": {sid: f"{s.company_name}, Form {s.form} filed {s.filed}" for sid, s in data.sources.items()},
        "not_available": data.limitations,
    }
