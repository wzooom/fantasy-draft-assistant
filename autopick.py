"""Emulation of ESPN autopick, shared by the rehearsal script and the backtest.

Best available by ADP (with noise), respecting ESPN position limits, filling open starting slots when
the team's picks are running out, taking at most one K and one D/ST and only in the last rounds unless
forced, and never hoarding one position. This is an approximation of ESPN's real algorithm.
"""
from __future__ import annotations

import random

from scoring import roster_needs


def autodraft_pick(avail: list[dict], counts: dict[str, int], dedicated: dict[str, int], lineup_slots: dict[str, int],
                   limits: dict, remaining: int, rnd: int, rounds: int, rng: random.Random, noise: float,
                   flex_elig: set[str]) -> dict:
    needs = roster_needs(counts, dedicated, lineup_slots, remaining)
    ranked = sorted(avail, key=lambda p: (p.get("adp") or p.get("espn_adp") or p.get("ecr_rank") or 400) + rng.gauss(0, noise))
    for p in ranked:
        pos = p["pos"]
        lim = limits.get(pos)
        if lim is not None and counts.get(pos, 0) >= lim:
            continue
        starter_open = needs["open"].get(pos, 0) > 0 or (needs["flex_open"] > 0 and pos in flex_elig)
        if needs["spare"] <= 0 and not starter_open:
            continue
        if pos in ("K", "DST"):
            if counts.get(pos, 0) >= 1:
                continue
            if rnd < rounds - 2 and needs["spare"] > 1:
                continue
        if counts.get(pos, 0) >= dedicated.get(pos, 0) + 3 + (1 if pos in flex_elig else 0):
            continue
        return p
    return ranked[0]
