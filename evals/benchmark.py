"""Offline, end-to-end fixture times, including setup, retries and assertions."""

import json
import math
import tempfile
from pathlib import Path
from time import perf_counter

from app import db
from .run import CASES, GROUPS, run_case


def benchmark():
    rows = []
    for group, cases in enumerate(CASES):
        for case in cases:
            start = perf_counter()
            run_case(group, case, "hybrid", True)
            rows.append(
                dict(
                    group=GROUPS[group],
                    case=case[0] if isinstance(case, tuple) else case,
                    ms=round(1000 * (perf_counter() - start), 3),
                    api_tokens=0,
                    usd=0,
                )
            )
    times = sorted(row["ms"] for row in rows)
    return {
        "scope": "Offline evaluation cases including setup and assertions. Gemini disabled.",
        "tickets": len(rows),
        **{f"p{p}_ms": times[math.ceil(p * len(times) / 100) - 1] for p in (50, 95)},
        "cases": rows,
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        db.DB = str(Path(tmp) / "bench.db")
        db.initialize()
        result = benchmark()
        output = Path("reports/benchmark.json")
        output.parent.mkdir(exist_ok=True)
        output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
        print({k: v for k, v in result.items() if k != "cases"})
