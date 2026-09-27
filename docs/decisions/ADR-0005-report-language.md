# ADR-0005 — Report language: one pipeline, English default, Portuguese selectable

- Status: accepted
- Date: 2026-09-27

## Decision

- Language is a single parameter (`--lang en|pt`, default from `REPORT_LANGUAGE`, default `en`).
- The same prompts are used for both languages; the writer prompt receives a target-language instruction.
- Fixed text (headings, table labels, disclaimer, advice notice) lives in one dictionary in `fra.report.i18n`, with both languages side by side.
- Number formatting in rendered tables follows the language (`1,234.5` in English, `1.234,5` in Portuguese). The validator parses numbers in the narrative according to the report language.
- Metric and formula identifiers stay in English in code and data files; only display labels are translated.

## Alternatives considered

- **Separate prompts per language** — more control per language, but doubles prompt maintenance and eval effort.
- **Always generate English and translate** — an extra LLM call per run, and translation can alter numbers.

## Consequences

- Eval cases should include at least one Portuguese case, to catch number-parsing and formatting regressions.
- The LLM may occasionally mix languages; the evals will reveal whether that needs a stronger prompt.
