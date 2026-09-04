"""Paired A/B of two (or more) run labels: same (year, slot, seed) drafts, engine totals compared head to head.

  python backtest/ab.py base cand [cand2 ...]
Prints per-candidate: paired mean difference vs the first label (optimal and realistic), standard error, t,
share of drafts improved, per-year mean difference, plus each label's own delta vs autopick.
"""
from __future__ import annotations

import csv
import math
import statistics
import sys
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"


def load(label: str) -> dict[tuple, dict]:
    with open(RESULTS / label / "runs.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    return {(r["year"], r["slot"], r["seed"]): r for r in rows if r["strategy"] == "engine"}


def autopick_delta(label: str, col: str) -> float:
    with open(RESULTS / label / "runs.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    pairs: dict[tuple, dict] = {}
    for r in rows:
        pairs.setdefault((r["year"], r["slot"], r["seed"]), {})[r["strategy"]] = float(r[col])
    d = [p["engine"] - p["autopick"] for p in pairs.values() if len(p) == 2]
    return statistics.mean(d) if d else float("nan")


def compare(base: str, cand: str) -> dict:
    a, b = load(base), load(cand)
    keys = sorted(set(a) & set(b))
    out = {"n": len(keys)}
    for col in ("optimal_total", "realistic_total"):
        d = [float(b[k][col]) - float(a[k][col]) for k in keys]
        m = statistics.mean(d)
        se = (statistics.pstdev(d) / math.sqrt(len(d))) if len(d) > 1 else float("nan")
        out[col] = {"mean": m, "se": se, "t": (m / se) if se else float("nan"), "improved_pct": 100 * sum(x > 0 for x in d) / len(d),
                    "by_year": {y: statistics.mean([float(b[k][col]) - float(a[k][col]) for k in keys if k[0] == y])
                                for y in sorted({k[0] for k in keys})}}
    out["base_vs_auto"] = autopick_delta(base, "optimal_total")
    out["cand_vs_auto"] = autopick_delta(cand, "optimal_total")
    out["cand_vs_auto_real"] = autopick_delta(cand, "realistic_total")
    return out


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    base, cands = sys.argv[1], sys.argv[2:]
    print(f"paired vs {base} (engine totals on identical year/slot/seed drafts)")
    for c in cands:
        r = compare(base, c)
        o, re_ = r["optimal_total"], r["realistic_total"]
        print(f"\n{c}: n={r['n']}  vs-autopick {r['base_vs_auto']:+.1f} -> {r['cand_vs_auto']:+.1f} (realistic {r['cand_vs_auto_real']:+.1f})")
        print(f"   optimal   diff {o['mean']:+.1f}  se {o['se']:.1f}  t {o['t']:+.2f}  improved {o['improved_pct']:.0f}%  by year "
              + ", ".join(f"{y}: {v:+.0f}" for y, v in o["by_year"].items()))
        print(f"   realistic diff {re_['mean']:+.1f}  se {re_['se']:.1f}  t {re_['t']:+.2f}  improved {re_['improved_pct']:.0f}%  by year "
              + ", ".join(f"{y}: {v:+.0f}" for y, v in re_["by_year"].items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
