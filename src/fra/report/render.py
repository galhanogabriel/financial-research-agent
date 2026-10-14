"""Render the final Markdown report.

Everything factual in the report is produced HERE, by code: data tables, period-end
dates, the definitions of indicators, the source list, the data limitations, the
validation result and the disclaimer. The LLM contributes only the title, summary and
findings (ADR-0004), and those have already been validated.
"""

from __future__ import annotations

from dataclasses import dataclass

from fra.agent.schemas import CompanyData, ResearchData, ResearchPlan, WrittenReport
from fra.agent.validate import ValidationResult
from fra.analysis.formulas import FORMULAS
from fra.data.provider import METRICS
from fra.report.format import format_currency, format_formula_value
from fra.report.i18n import t


@dataclass(frozen=True)
class LoopSummary:
    """How an agent run's research step ended (fra.agent.loop). Workflow runs have none.

    Kept here, as plain fields, so the renderer needs nothing from the agent package.
    """

    ending: str                     # finished | clarification | text | stalled | max_calls
    model_calls: int
    clarification: str | None = None


EARLY_ENDINGS = ("text", "stalled", "max_calls")


@dataclass
class RunMeta:
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    generated: str


def _table(header: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join(["---"] + ["---:"] * (len(header) - 1)) + "|"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def _company_section(c: CompanyData, plan: ResearchPlan, data: ResearchData, lang: str) -> str:
    label_key = "label_pt" if lang == "pt" else "label_en"
    acc_to_id = {src.accession: sid for sid, src in data.sources.items()}
    years = c.fiscal_years
    ids = ", ".join(c.company.tickers) or "—"
    out = [f"### {c.company.name} ({ids} · CIK {c.company.source_company_id})", ""]

    # Reported figures
    by_metric = {name: {v.fiscal_year: v for v in s.values} for name, s in c.metrics.items()}
    header = [t(lang, "metric")] + [f"FY{y}" for y in years]
    period_row = [t(lang, "period_end")]
    for y in years:
        ends = {str(v[y].period_end) for v in by_metric.values() if y in v}
        period_row.append(", ".join(sorted(ends)) or "—")
    rows = [period_row]
    ordered = list(dict.fromkeys([*plan.metrics, *c.metrics.keys()]))
    for name in ordered:
        if name not in c.metrics:
            continue
        cells = [getattr(METRICS[name], label_key)]
        for y in years:
            v = by_metric[name].get(y)
            cells.append(format_currency(v.value, v.currency, lang) if v else t(lang, "not_available"))
        rows.append(cells)
    source_row = [t(lang, "sources_row")]
    for y in years:
        sids = sorted({acc_to_id[v[y].source.accession] for v in by_metric.values() if y in v},
                      key=lambda s: int(s[1:]))
        source_row.append(" ".join(f"[{s}]" for s in sids) or "—")
    rows.append(source_row)
    out += [f"**{t(lang, 'reported')}** (USD)", "", _table(header, rows), ""]

    # Calculated indicators
    if c.formulas:
        header = [t(lang, "indicator")] + [f"FY{y}" for y in years]
        rows = []
        for name, fs in c.formulas.items():
            f = FORMULAS[name]
            by_year = {fv.fiscal_year: fv for fv in fs.values}
            cells = [getattr(f, label_key)]
            for y in years:
                fv = by_year.get(y)
                if fv is None or fv.status == "missing_input":
                    cells.append(t(lang, "not_available"))
                elif fv.status == "not_meaningful":
                    cells.append(t(lang, "not_meaningful"))
                else:
                    cells.append(format_formula_value(fv.value, f.display, "USD", lang))
            rows.append(cells)
        out += [f"**{t(lang, 'calculated')}**", "", _table(header, rows), ""]
        out.append(f"*{t(lang, 'definitions')}:*")
        for name in c.formulas:
            f = FORMULAS[name]
            definition = f.definition_pt if lang == "pt" else f.definition_en
            out.append(f"- {getattr(f, label_key)} = {definition}")
        out.append("")
    return "\n".join(out)


def render_markdown(
    question: str,
    lang: str,
    plan: ResearchPlan,
    data: ResearchData,
    written: WrittenReport | None,
    validation: ValidationResult | None,
    meta: RunMeta,
    loop: LoopSummary | None = None,
) -> str:
    # `loop` is None in workflow mode, and every branch below that reads it is skipped.
    clarifying = loop is not None and loop.ending == "clarification"
    if clarifying:
        title = t(lang, "clarification_title")
    else:
        title = written.title if written else plan.interpretation
    out = [f"# {title}", ""]
    if plan.is_advice_request:
        out += [f"> {t(lang, 'advice_notice')}", ""]
    if loop is not None and loop.ending in EARLY_ENDINGS:
        reason = t(lang, f"ending_{loop.ending}", n=loop.model_calls)
        out += [f"> {t(lang, 'incomplete_banner', reason=reason)}", ""]
    out += [f"**{t(lang, 'question')}:** {question}", ""]

    if clarifying:
        out += _clarification(loop, data, lang)
    elif written is None:
        out += [_no_report(data, lang), ""]
    else:
        out += [f"## {t(lang, 'summary')}", "", written.summary, "", f"## {t(lang, 'findings')}", ""]
        for finding in written.findings:
            cites = "".join(f" [{s}]" for s in finding.source_ids if f"[{s}]" not in finding.text)
            out.append(f"- {finding.text}{cites}")
        out.append("")

    if data.companies and not clarifying:
        out += [f"## {t(lang, 'data')}", "", f"*{t(lang, 'fye_note')} {t(lang, 'vintage_note')}*", ""]
        for c in data.companies:
            out.append(_company_section(c, plan, data, lang))

    out += [f"## {t(lang, 'limitations')}", ""]
    out += [f"- {note}" for note in data.limitations] or [t(lang, "no_limitations")]
    out.append("")

    if validation is not None:
        out += [f"## {t(lang, 'validation')}", ""]
        if validation.ok:
            out.append(f"✅ {t(lang, 'validation_ok', n=validation.numbers_checked)}")
        else:
            out.append(f"⚠️ {t(lang, 'validation_warn')}")
            out += [f"- {issue}" for issue in validation.issues()]
        out.append("")

    if data.sources and not clarifying:
        out += [f"## {t(lang, 'sources')}", ""]
        for sid, s in data.sources.items():
            facts = ", ".join(data.source_facts.get(sid, []))
            out.append(
                f"- **[{sid}]** {s.company_name} — Form {s.form}, {t(lang, 'filed')} {s.filed}, {t(lang, 'accession')} "
                f"[{s.accession}]({s.url}). {t(lang, 'facts_used')}: {facts}"
            )
        out.append("")

    cost = t(lang, "cost_unknown") if meta.cost_usd is None else f"${meta.cost_usd:.4f}"
    out += [
        f"## {t(lang, 'run')}", "",
        f"- {t(lang, 'model')}: `{meta.model}`",
        f"- {t(lang, 'tokens')}: {meta.input_tokens:,} / {meta.output_tokens:,}",
        f"- {t(lang, 'cost')}: {cost}",
        f"- {t(lang, 'generated')}: {meta.generated}",
    ]
    if loop is not None:
        out.append(f"- {t(lang, 'mode')}: {t(lang, 'mode_agent')} · {t(lang, 'research_ended')}: {loop.ending} "
                   f"({loop.model_calls} {t(lang, 'model_call' if loop.model_calls == 1 else 'model_calls')})")
    out += [
        "",
        "---",
        "",
        t(lang, "disclaimer"),
        "",
    ]
    return "\n".join(out)


def _clarification(loop: LoopSummary, data: ResearchData, lang: str) -> list[str]:
    """The question back to the user, and the companies the source itself listed as candidates.

    The question was checked for figures and dates by the loop. The candidates come from the
    provider's resolution records, never from the model's text.
    """
    out = [f"## {t(lang, 'clarification')}", "", f"> {loop.clarification}", ""]
    candidates = {c.source_company_id: c for r in data.resolutions if r.status == "ambiguous" for c in r.candidates}
    if candidates:
        out += [f"### {t(lang, 'possible_matches')}", ""]
        out += [f"- {c.name} ({' · '.join([*c.tickers, f'CIK {c.source_company_id}'])})" for c in candidates.values()]
        out.append("")
    return out


def _no_report(data: ResearchData, lang: str) -> str:
    """Why there is no report. "No company could be identified" only when that is true."""
    found = list(dict.fromkeys(r.company.name for r in data.resolutions if r.status == "found" and r.company))
    return t(lang, "no_data_retrieved", names=", ".join(found)) if found else t(lang, "no_company")
