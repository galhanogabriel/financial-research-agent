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

Dates are a separate kind of fact (docs/design/NUMBER-CHECKER-DATES.md, option B):
- Recognised, calendar-valid dates are taken out of the text *before* numbers are
  extracted, so "2026-06-30" is never read as the numbers 2026, 06 and 30.
- Each such date must equal a period start, period end or filing date in the data
  (a date written without a year must match one of them by month and day).
- Anything that looks like a date but is not recognised or not a real calendar date
  is left in the text and goes through the number check exactly as before (fail safe).

What is deliberately NOT checked (known limitations, documented in LEARNING_NOTES):
- Years (1990–2100) and small counts (≤ 10) without a unit are skipped: they are
  usually "FY2024" or "over 5 years", not financial figures.
- Signs are compared by absolute value, because prose says "fell 2.8%" rather than "-2.8%".
- Written-out numbers ("three billion") are not detected.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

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


# --- Dates ------------------------------------------------------------------------------

_EN_MONTHS = {
    "January": 1, "February": 2, "March": 3, "April": 4, "May": 5, "June": 6, "July": 7,
    "August": 8, "September": 9, "October": 10, "November": 11, "December": 12,
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "Jun": 6, "Jul": 7, "Aug": 8, "Sep": 9,
    "Sept": 9, "Oct": 10, "Nov": 11, "Dec": 12,
}
_PT_MONTHS = {
    "janeiro": 1, "fevereiro": 2, "março": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7,
    "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12,
}


def _alternation(words) -> str:
    return "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))


_EN_MONTH = rf"(?P<mon>{_alternation(_EN_MONTHS)})(?:\.(?=\s))?"            # "June", "Jun", "Jun."
_PT_MONTH = rf"(?P<mon>(?i:{_alternation(_PT_MONTHS)}))"                    # "junho", "Junho"
_DAY = r"(?P<day>\d{1,2})"
_YEAR = r"(?P<year>\d{4})"
_SCALE_ALT = _alternation(_ALL_SCALES)

# Shared boundaries. Before a date: no letter, digit or number/date punctuation.
# After a date: no letter or digit, no decimal part (".5", ",5"), no "/" or "-" that would
# make it part of a longer token, and none of the things that turn a number into a
# financial figure ("%", "x", a scale word): "June 30 billion" is not a date.
_BEFORE = r"(?<![\w.,/-])"
_AFTER = rf"(?![\w/-])(?![.,]\d)(?!\s*(?:%|x\b|(?i:{_SCALE_ALT})\b))"

_DATE_FORMATS: dict[str, list[str]] = {
    "en": [
        rf"{_YEAR}-(?P<m>\d{{2}})-{_DAY}",                                       # 2026-06-30
        rf"{_EN_MONTH}\s+{_DAY},?\s+{_YEAR}",                                    # June 30, 2026 / Jun. 30, 2026
        rf"{_DAY}\s+{_EN_MONTH}\s+{_YEAR}",                                      # 30 June 2026
        rf"(?P<m>\d{{1,2}})/{_DAY}/{_YEAR}",                                     # 06/30/2026 (month first)
        rf"{_EN_MONTH}\s+{_DAY}(?!,?\s*\d)",                                     # June 30 (no year)
    ],
    "pt": [
        rf"{_YEAR}-(?P<m>\d{{2}})-{_DAY}",                                       # 2026-06-30
        rf"{_DAY}\s+de\s+{_PT_MONTH}\s+de\s+{_YEAR}",                            # 30 de junho de 2026
        rf"{_DAY}/(?P<m>\d{{1,2}})/{_YEAR}",                                     # 30/06/2026 (day first)
        rf"{_DAY}\s+de\s+{_PT_MONTH}(?!\s+de\s+\d)",                             # 30 de junho (no year)
    ],
}


def _date_pattern(fmt: str) -> re.Pattern[str]:
    return re.compile(rf"{_BEFORE}(?:{fmt}){_AFTER}")


_DATE_PATTERNS: dict[str, list[re.Pattern[str]]] = {
    lang: [_date_pattern(f) for f in formats] for lang, formats in _DATE_FORMATS.items()
}


@dataclass
class DateMention:
    text: str
    start: int
    end: int
    month: int
    day: int
    year: int | None    # None when the text gives no year ("June 30")


def _to_mention(m: re.Match[str], lang: str) -> DateMention | None:
    """Turn a regex match into a calendar-valid date, or None if it is not a real date."""
    groups = m.groupdict()
    if groups.get("mon") is not None:
        names = _EN_MONTHS if lang == "en" else {k.lower(): v for k, v in _PT_MONTHS.items()}
        month = names[groups["mon"] if lang == "en" else groups["mon"].lower()]
    else:
        month = int(groups["m"])
    day = int(groups["day"])
    year = int(groups["year"]) if groups.get("year") else None
    try:
        # A date without a year is checked against a leap year, so "February 29" is allowed
        # and "June 31" is not.
        date(year if year is not None else 2000, month, day)
    except ValueError:
        return None
    return DateMention(m.group(0), m.start(), m.end(), month, day, year)


def parse_dates(text: str, lang: str) -> list[DateMention]:
    """Recognised, calendar-valid dates in `text`, left to right, without overlaps.

    Patterns are tried in a fixed order (full dates before dates without a year). A match
    that is not a real calendar date is dropped *and its text is not offered to the other
    patterns*, so "June 31, 2026" does not degrade into some shorter date: it stays in
    the text and the number checker sees it, exactly as before dates were recognised.
    """
    taken: list[tuple[int, int]] = []
    found: list[DateMention] = []

    def overlaps(a: int, b: int) -> bool:
        return any(a < e and s < b for s, e in taken)

    for pattern in _DATE_PATTERNS.get(lang, _DATE_PATTERNS["en"]):
        for m in pattern.finditer(text):
            if overlaps(m.start(), m.end()):
                continue
            taken.append((m.start(), m.end()))
            mention = _to_mention(m, lang)
            if mention is not None:
                found.append(mention)
    return sorted(found, key=lambda d: d.start)


def _mask(text: str, dates: list[DateMention]) -> str:
    """Blank out recognised dates so the number finder never sees their digits.

    Each date is replaced by spaces of the same length. The boundaries in `_AFTER` ensure
    no digit, letter or decimal mark touches a date, so blanking it cannot change how any
    number outside it is read.
    """
    chars = list(text)
    for d in dates:
        chars[d.start:d.end] = " " * (d.end - d.start)
    return "".join(chars)


def allowed_dates(data: ResearchData) -> set[date]:
    """Dates the prose may mention: period starts and ends of every value, and filing dates."""
    dates: set[date] = set()
    for company in data.companies:
        for series in company.metrics.values():
            for v in series.values:
                dates.add(v.period_end)
                if v.period_start is not None:
                    dates.add(v.period_start)
                dates.add(v.source.filed)
    for src in data.sources.values():
        dates.add(src.filed)
    return dates


def _date_is_grounded(mention: DateMention, allowed: set[date]) -> bool:
    if mention.year is None:
        return any(d.month == mention.month and d.day == mention.day for d in allowed)
    return date(mention.year, mention.month, mention.day) in allowed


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
    numbers_checked: int = 0     # financial figures only; dates are not counted here
    dates_checked: int = 0       # recognised calendar dates
    ungrounded: list[str] = field(default_factory=list)
    ungrounded_dates: list[str] = field(default_factory=list)
    citation_errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.ungrounded and not self.ungrounded_dates and not self.citation_errors

    def issues(self) -> list[str]:
        return ([f"Number not found in source data: {u}" for u in self.ungrounded]
                + [f"Date not found in source data: {u}" for u in self.ungrounded_dates]
                + self.citation_errors)


_INLINE_CITATION = re.compile(r"\[(S\d+)\]")


def validate(report: WrittenReport, data: ResearchData, lang: str) -> ValidationResult:
    result = ValidationResult()
    absolute, percent = allowed_values(data)
    source_dates = allowed_dates(data)

    def check_text(text: str, where: str) -> tuple[int, int]:
        """Check one piece of prose; return (numbers checked, dates checked)."""
        dates = parse_dates(text, lang)
        for d in dates:
            if not _date_is_grounded(d, source_dates):
                result.ungrounded_dates.append(f'"{d.text}" in {where}')

        numbers = 0
        for mention in parse_numbers(_mask(text, dates), lang):
            numbers += 1
            pool = percent if mention.is_percent else absolute
            if not any(abs(mention.value - v) <= mention.tolerance for v in pool):
                result.ungrounded.append(f'"{mention.text}" in {where}')
        return numbers, len(dates)

    def tally(counts: tuple[int, int]) -> tuple[int, int]:
        result.numbers_checked += counts[0]
        result.dates_checked += counts[1]
        return counts

    tally(check_text(report.title, "title"))
    tally(check_text(report.summary, "summary"))
    for i, finding in enumerate(report.findings, start=1):
        n_numbers, n_dates = tally(check_text(finding.text, f"finding {i}"))
        cited = set(finding.source_ids) | set(_INLINE_CITATION.findall(finding.text))
        unknown = sorted(cited - set(data.sources))
        if unknown:
            result.citation_errors.append(f"Finding {i} cites unknown source(s): {', '.join(unknown)}")
        if n_numbers > 0 and not finding.source_ids:
            result.citation_errors.append(f"Finding {i} contains numbers but cites no source")
    for sid in _INLINE_CITATION.findall(report.summary):
        if sid not in data.sources:
            result.citation_errors.append(f"Summary cites unknown source: {sid}")

    return result
