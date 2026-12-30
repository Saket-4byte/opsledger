"""Usage for one operation. Unknown provider usage must never look like a free local call."""

import math
import os
from time import perf_counter


def usage(metadata):
    counts = metadata if isinstance(metadata, dict) else {}
    prompt, total = counts.get("promptTokenCount"), counts.get("totalTokenCount")
    missing = {"tokens": None, "usd": None, "pricing": "usage unavailable"}
    if type(prompt) is not int or type(total) is not int or not 0 <= prompt <= total:
        return missing
    data = dict(tokens=total, input_tokens=prompt, output_tokens=total - prompt)
    try:
        prices = [
            float(os.getenv(f"GEMINI_{side}_USD_PER_MILLION", "0"))
            for side in ("INPUT", "OUTPUT")
        ]
        if not all(math.isfinite(p) and 0 <= p <= 1e6 for p in prices):
            raise ValueError
    except ValueError:
        return dict(data, usd=None, pricing="invalid rates")
    cost = (prompt * prices[0] + (total - prompt) * prices[1]) / 1_000_000
    return dict(
        data,
        usd=round(cost, 12),
        pricing="configured rates" if any(prices) else "free tier",
    )


def measured(operation, *args, **kwargs):
    start = perf_counter()
    result = operation(*args, **kwargs)
    elapsed = round((perf_counter() - start) * 1000, 3)
    local = dict(tokens=0, usd=0, pricing="local")
    charges = next((e["usage"] for e in result["trace"] if "usage" in e), local)
    return {**result, "metrics": dict(charges, latency_ms=elapsed)}
