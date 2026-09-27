"""Check the writer's prose against the data: numeric grounding and citation validity.

This is the project's main defence against hallucination. The idea is simple:
every number the model writes must correspond to a number our code produced. If the
model invents a figure, miscopies one, or does its own arithmetic ("revenue grew by
$10 billion" when we never computed that difference), the number won't match and the
report is flagged.

How matching works:
1. Find numbers in the text, with an optional scale word (billion/bilhões…) or "%".
2. Convert to an absolute value (e.g. "391.04 billion" → 391,040,000,000).
3. Accept it if some value from the data equals it within the rounding the text implies
   ("391.04 billion" has 2 decimals → ±0.005 billion).

What is deliberately NOT checked (known limitations, documented in LEARNING_NOTES):
- Years (1990–2100) and small counts (≤ 10) without a unit are skipped: they are
  usually "FY2024" or "over 5 years", not financial figures.
- Signs are compared by absolute value, because prose says "fell 2.8%" rather than "-2.8%".
- Written-out numbers ("three billion") are not detected.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from fra.agent.schemas import ResearchData, WrittenReport

_SCALE_WORDS = {
    "en": {"trillion": 1e12, "billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "mn": 1e6, "m": 1e6,
           "thousand": 1e3, "k": 1e3},
    "pt": {"trilhão": 1e12, "trilhões": 1e12, "bilhão": 1e9, "bilhões": 1e9, "bi": 1e9, "milhão": 1e6,
           "milhões": 1e6, "mi": 1e6, "mil": 1e3},
}
# Also accept English words in Portuguese text and vice versa (models sometimes mix them).
_ALL_SCALES = {**_SCALE_WORDS["en"], **_SCALE_WORDS["pt"]}

_NUMBER = {
    # 1,234,567.89 | 1234.5 | 12
    "en": r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?",
    # 1.234.567,89 | 1234,5 | 12
    "pt": r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?",
}


def _pattern(lang: str) -> re.Pattern[str]:
    scales = "|".join(sorted((re.escape(w) for w in _ALL_SCALES), key=len, reverse=True))
    return re.compile(
        rf"(?<![A-Za-z\d.,])(?P<num>{_NUMBER[lang]})\s*(?:(?P<pct>%)|(?P<scale>{scales})\b|x\b)?",
        re.IGNORECASE,
    )


@dataclass
class NumberMention:
    text: str
    value: float        # absolute value implied by the text
    tolerance: float    # rounding tolerance implied by the digits shown
    is_percent: bool


def parse_numbers(text: str, lang: str) -> list[NumberMention]:
    mentions: list[NumberMention] = []
    for m in _pattern(lang).finditer(text):
        raw = m.group("num")
        if lang == "pt":
            decimals = len(raw.split(",")[1]) if "," in raw else 0
            number = float(raw.replace(".", "").replace(",", "."))
        else:
            decimals = len(raw.split(".")[1]) if "." in raw else 0
            number = float(raw.replace(",", ""))

        is_percent = m.group("pct") is not None
        scale_word = (m.group("scale") or "").lower()
        scale = _ALL_SCALES.get(scale_word, 1.0)

        if not is_percent and scale == 1.0 and decimals == 0:
            if 1990 <= number <= 2100 or number <= 10:
                continue  # a year or a small count, not a financial figure

        tolerance = 0.5 * 10 ** (-decimals) * scale * 1.0001  # tiny epsilon for float noise
        mentions.append(NumberMention(m.group(0).strip(), number * scale, tolerance, is_percent))
    return mentions


def allowed_values(data: ResearchData) -> tuple[list[float], list[float]]:
    """(absolute values, percentage values) the prose may mention."""
    absolute: list[float] = []
    percent: list[float] = []
    for company in data.companies:
        for series in company.metrics.values():
            absolute += [abs(v.value) for v in series.values]
        for fseries in company.formulas.values():
            for fv in fseries.values:
                if fv.value is None:
                    continue
                if fseries.display == "percent":
                    percent.append(abs(fv.value) * 100)
                else:
                    absolute.append(abs(fv.value))
    return absolute, percent


@dataclass
class ValidationResult:
    numbers_checked: int = 0
    ungrounded: list[str] = field(default_factory=list)
    citation_errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.ungrounded and not self.citation_errors

    def issues(self) -> list[str]:
        return [f"Number not found in source data: {u}" for u in self.ungrounded] + self.citation_errors


_INLINE_CITATION = re.compile(r"\[(S\d+)\]")


def validate(report: WrittenReport, data: ResearchData, lang: str) -> ValidationResult:
    result = ValidationResult()
    absolute, percent = allowed_values(data)

    def check_text(text: str, where: str) -> int:
        count = 0
        for mention in parse_numbers(text, lang):
            count += 1
            pool = percent if mention.is_percent else absolute
            if not any(abs(mention.value - v) <= mention.tolerance for v in pool):
                result.ungrounded.append(f'"{mention.text}" in {where}')
        return count

    total = check_text(report.title, "title") + check_text(report.summary, "summary")
    for i, finding in enumerate(report.findings, start=1):
        n = check_text(finding.text, f"finding {i}")
        total += n
        cited = set(finding.source_ids) | set(_INLINE_CITATION.findall(finding.text))
        unknown = sorted(cited - set(data.sources))
        if unknown:
            result.citation_errors.append(f"Finding {i} cites unknown source(s): {', '.join(unknown)}")
        if n > 0 and not finding.source_ids:
            result.citation_errors.append(f"Finding {i} contains numbers but cites no source")
    for sid in _INLINE_CITATION.findall(report.summary):
        if sid not in data.sources:
            result.citation_errors.append(f"Summary cites unknown source: {sid}")

    result.numbers_checked = total
    return result
