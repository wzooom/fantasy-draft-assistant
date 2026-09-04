"""Pure scoring helpers for the backtest: kicker and D/ST points from raw stats, and the
rank -> points curves used as a stand-in for preseason projections. No I/O.
"""
from __future__ import annotations

from bisect import bisect_right

# ESPN default kicker scoring (configurable in backtest/config.yaml)
K_DEFAULT = {"fg_0_39": 3, "fg_40_49": 4, "fg_50_59": 5, "fg_60": 5, "fg_missed": -1, "pat_made": 1, "pat_missed": -1}
# ESPN default D/ST scoring
DST_DEFAULT = {
    "sack": 1, "interception": 2, "fumble_recovery": 2, "blocked_kick": 2, "safety": 2, "td": 6,
    # points allowed tiers: (upper bound inclusive, points)
    "points_allowed": [[0, 5], [6, 4], [13, 3], [17, 1], [27, 0], [34, -1], [45, -3], [999, -5]],
    # yards allowed tiers
    "yards_allowed": [[99, 5], [199, 3], [299, 2], [349, 0], [399, -1], [449, -3], [499, -5], [549, -6], [9999, -7]],
}


def _f(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def kicker_points(row: dict, rules: dict | None = None) -> float:
    """row: nflverse stats_player_week columns for a kicker."""
    r = {**K_DEFAULT, **(rules or {})}
    made_0_39 = _f(row.get("fg_made_0_19")) + _f(row.get("fg_made_20_29")) + _f(row.get("fg_made_30_39"))
    pts = (made_0_39 * r["fg_0_39"] + _f(row.get("fg_made_40_49")) * r["fg_40_49"]
           + _f(row.get("fg_made_50_59")) * r["fg_50_59"] + _f(row.get("fg_made_60_")) * r["fg_60"])
    pts += _f(row.get("fg_missed")) * r["fg_missed"]
    pts += _f(row.get("pat_made")) * r["pat_made"] + _f(row.get("pat_missed")) * r["pat_missed"]
    return round(pts, 2)


def _tier(value: float, tiers: list) -> float:
    bounds = [t[0] for t in tiers]
    i = bisect_right(bounds, value - 1e-9) if value not in bounds else bounds.index(value)
    i = min(i, len(tiers) - 1)
    return float(tiers[i][1])


def dst_points(stats: dict, points_allowed: float, yards_allowed: float | None, rules: dict | None = None) -> float:
    """stats: defensive counting stats for one team-week (nflverse stats_team_week names)."""
    r = {**DST_DEFAULT, **(rules or {})}
    pts = (_f(stats.get("def_sacks")) * r["sack"] + _f(stats.get("def_interceptions")) * r["interception"]
           + _f(stats.get("fumble_recovery_opp")) * r["fumble_recovery"] + _f(stats.get("def_safeties")) * r["safety"]
           + (_f(stats.get("def_tds")) + _f(stats.get("special_teams_tds"))) * r["td"]
           + (_f(stats.get("def_punt_blocks")) + _f(stats.get("def_pat_blocks")) + _f(stats.get("def_fg_blocks"))) * r["blocked_kick"])
    pts += _tier(points_allowed, r["points_allowed"])
    if yards_allowed is not None and r.get("yards_allowed"):
        pts += _tier(yards_allowed, r["yards_allowed"])
    return round(pts, 2)


def rank_curve(season_totals_by_pos: dict[str, list[float]]) -> dict[str, list[float]]:
    """{pos: sorted-desc season totals} for one or more past seasons (concatenate lists of equal
    rank position by averaging) -> {pos: [points at rank 1, rank 2, ...]}."""
    return {pos: sorted((float(x) for x in vals), reverse=True) for pos, vals in season_totals_by_pos.items()}


def average_curves(curves: list[dict[str, list[float]]]) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    for pos in {p for c in curves for p in c}:
        cols = [c[pos] for c in curves if c.get(pos)]
        n = min(len(c) for c in cols)
        out[pos] = [sum(c[i] for c in cols) / len(cols) for i in range(n)]
    return out


def points_for_rank(curve: list[float], rank: float) -> float:
    """Linear interpolation on a rank->points curve; decays 3%/rank past the end."""
    if not curve:
        return 0.0
    if rank <= 1:
        return curve[0]
    if rank >= len(curve):
        return max(0.0, curve[-1] * (0.97 ** (rank - len(curve))))
    lo = int(rank)
    frac = rank - lo
    return curve[lo - 1] * (1 - frac) + curve[lo] * frac
