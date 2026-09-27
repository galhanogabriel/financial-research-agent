"""Number formatting per language. Used both for tables and for the "display" strings the
writer model is asked to copy verbatim — so the numbers in the prose match the tables.
"""

from __future__ import annotations

SCALES = {
    "en": [(1e12, "trillion"), (1e9, "billion"), (1e6, "million")],
    "pt": [(1e12, "trilhões"), (1e9, "bilhões"), (1e6, "milhões")],
}


def format_number(value: float, decimals: int, lang: str) -> str:
    text = f"{value:,.{decimals}f}"  # English style: 1,234.56
    if lang == "pt":  # Portuguese style: 1.234,56
        text = text.replace(",", "\0").replace(".", ",").replace("\0", ".")
    return text


def format_currency(value: float, currency: str, lang: str) -> str:
    symbol = {"USD": "$" if lang == "en" else "US$ "}.get(currency, currency + " ")
    sign = "-" if value < 0 else ""
    magnitude = abs(value)
    for threshold, word in SCALES[lang]:
        if magnitude >= threshold:
            return f"{sign}{symbol}{format_number(magnitude / threshold, 2, lang)} {word}"
    return f"{sign}{symbol}{format_number(magnitude, 0, lang)}"


def format_percent(ratio: float, lang: str) -> str:
    return f"{format_number(ratio * 100, 2, lang)}%"


def format_multiple(ratio: float, lang: str) -> str:
    return f"{format_number(ratio, 2, lang)}x"


def format_formula_value(value: float, display: str, currency: str, lang: str) -> str:
    if display == "percent":
        return format_percent(value, lang)
    if display == "multiple":
        return format_multiple(value, lang)
    return format_currency(value, currency, lang)
