"""List prices per model, used to show the cost of every run.

Prices are USD per 1 million tokens (input, output), standard tier, checked 2026-09-24.
They change often: when you switch model, check the provider's pricing page and update
this table. On a free tier your real charge is $0; the number shown is what the same
run would cost on the paid tier, so you learn how cost scales before you ever pay.

Simplification: cached-input discounts are ignored, so estimates err on the high side.
"""

from __future__ import annotations

from fra.llm.types import Usage

# model id -> (input $/1M, output $/1M)
PRICES: dict[str, tuple[float, float]] = {
    # Google Gemini — https://ai.google.dev/gemini-api/docs/pricing
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.8-flash": (0.75, 3.75),   # rises to (1.50, 7.50) on 2027-01-01
    "gemini-2.5-flash": (0.30, 2.50),
    # OpenAI — GPT-5.6 Luna after the 2026-07-30 price cut
    "gpt-5.6-luna": (0.20, 1.20),
    # DeepSeek — V4.1 Flash at PEAK price (off-peak is half)
    "deepseek-flash": (0.30, 1.20),
}


def estimate_cost(model: str, usage: Usage) -> float | None:
    prices = PRICES.get(model)
    if prices is None:
        return None
    price_in, price_out = prices
    return usage.input_tokens * price_in / 1e6 + usage.output_tokens * price_out / 1e6
