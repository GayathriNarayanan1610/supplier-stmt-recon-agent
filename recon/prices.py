"""Model prices used by the token ledger, in USD per 1 million tokens.

Source: Gemini API pricing page (ai.google.dev/gemini-api/docs/pricing),
paid Standard tier, text input. Checked 27 Nov 2026. Output prices include
thinking tokens, so thinking tokens are billed at the output rate.
The free tier costs nothing; the ledger shows the paid-tier cost so the
50-supplier estimate reflects what production would pay.
"""

PRICES_PER_MILLION = {
    # model id:               (input, output)
    "gemini-2.5-flash-lite":  (0.10, 0.40),
    "gemini-3.1-flash-lite":  (0.25, 1.50),
    "gemini-2.5-flash":       (0.30, 2.50),
    "gemini-3-flash-preview": (0.50, 3.00),
    "gemini-3.5-flash":       (1.50, 9.00),
}


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    if model not in PRICES_PER_MILLION:
        raise KeyError(f"No price for model '{model}'. Add it to recon/prices.py.")
    price_in, price_out = PRICES_PER_MILLION[model]
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000
