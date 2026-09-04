"""Pure season scoring for a drafted roster: weekly lineups, totals, all-play record, per-pick stats."""
from __future__ import annotations

from collections import defaultdict

from draft_state import FLEX_ELIGIBILITY, NON_DRAFT_SLOTS

SLOT_POS = {"QB": "QB", "RB": "RB", "WR": "WR", "TE": "TE", "K": "K", "D/ST": "DST", "DST": "DST"}


def _slots(lineup_slots: dict[str, int]) -> tuple[list[tuple[str, int]], list[tuple[str, int]]]:
    dedicated, flex = [], []
    for slot, n in lineup_slots.items():
        if slot in NON_DRAFT_SLOTS or slot == "BE":
            continue
        (flex if slot in FLEX_ELIGIBILITY else dedicated).append((slot, int(n)))
    return dedicated, flex


def best_lineup(candidates: list[tuple[dict, float]], lineup_slots: dict[str, int]) -> tuple[float, list[tuple[str, dict | None, float]]]:
    """candidates: (player, value) pairs eligible to start. Fill dedicated slots with the highest values at each
    position, then flex slots with the best remaining eligible. Returns (total, [(slot, player|None, value)])."""
    dedicated, flex = _slots(lineup_slots)
    by_pos: dict[str, list[tuple[dict, float]]] = defaultdict(list)
    for p, v in candidates:
        by_pos[p["pos"]].append((p, v))
    for lst in by_pos.values():
        lst.sort(key=lambda t: -t[1])
    used: set[int] = set()
    rows: list[tuple[str, dict | None, float]] = []
    for slot, n in dedicated:
        pos = SLOT_POS.get(slot, slot)
        picked = 0
        for p, v in by_pos.get(pos, []):
            if picked >= n:
                break
            if p["espn_id"] in used:
                continue
            used.add(p["espn_id"])
            rows.append((slot, p, v))
            picked += 1
        for _ in range(n - picked):
            rows.append((slot, None, 0.0))
    for slot, n in flex:
        elig = FLEX_ELIGIBILITY[slot]
        pool = sorted((t for pos in elig for t in by_pos.get(pos, []) if t[0]["espn_id"] not in used), key=lambda t: -t[1])
        for i in range(n):
            if i < len(pool):
                used.add(pool[i][0]["espn_id"])
                rows.append((slot, pool[i][0], pool[i][1]))
            else:
                rows.append((slot, None, 0.0))
    return round(sum(v for _, p, v in rows if p), 2), rows


def week_points(p: dict, weekly: dict[str, dict], week: int) -> float | None:
    """Actual points for the player that week, or None if no stat line (did not play)."""
    wk = weekly.get(p.get("nfl_key"), {})
    v = wk.get(str(week), wk.get(week))
    return None if v is None else float(v)


def is_active(p: dict, week: int, weekly: dict, injuries: dict, byes: dict) -> bool:
    """Could a manager reasonably have started this player? Not on bye, not Out/Doubtful, and played."""
    if byes.get(p.get("team")) == week:
        return False
    if injuries.get(p.get("nfl_key"), {}).get(str(week)) in ("Out", "Doubtful"):
        return False
    return week_points(p, weekly, week) is not None


def score_week(roster: list[dict], week: int, season: dict, lineup_slots: dict[str, int]) -> dict:
    weekly, inj, byes = season["weekly"], season.get("injuries", {}), season.get("byes", {})
    actual = {p["espn_id"]: (week_points(p, weekly, week) or 0.0) for p in roster}
    opt_total, opt_rows = best_lineup([(p, actual[p["espn_id"]]) for p in roster], lineup_slots)
    # realistic: choose by preseason projection among active players, score with actual points
    active = [p for p in roster if is_active(p, week, weekly, inj, byes)]
    _, real_rows = best_lineup([(p, float(p.get("proj") or p.get("espn_proj") or 0)) for p in active], lineup_slots)
    real_total = round(sum(actual[p["espn_id"]] for _, p, _ in real_rows if p), 2)
    empty = sum(1 for _, p, _ in real_rows if p is None)
    on_bye = sum(1 for p in roster if byes.get(p.get("team")) == week)
    return {"week": week, "optimal": opt_total, "realistic": real_total, "empty_slots": empty, "roster_on_bye": on_bye,
            "optimal_rows": opt_rows, "realistic_rows": real_rows}


def season_summary(roster: list[dict], season: dict, lineup_slots: dict[str, int], weeks: tuple[int, int]) -> dict:
    lo, hi = weeks
    wk = [score_week(roster, w, season, lineup_slots) for w in range(lo, hi + 1)]
    pos_pts: dict[str, float] = defaultdict(float)
    for w in wk:
        for slot, p, v in w["optimal_rows"]:
            if p:
                pos_pts[p["pos"]] += v
    return {
        "weeks": wk,
        "optimal_total": round(sum(w["optimal"] for w in wk), 1),
        "realistic_total": round(sum(w["realistic"] for w in wk), 1),
        "optimal_1_14": round(sum(w["optimal"] for w in wk if w["week"] <= 14), 1),
        "realistic_1_14": round(sum(w["realistic"] for w in wk if w["week"] <= 14), 1),
        "empty_slot_weeks": sum(1 for w in wk if w["empty_slots"] > 0),
        "empty_slots_total": sum(w["empty_slots"] for w in wk),
        "bye_conflict_weeks": sum(1 for w in wk if w["roster_on_bye"] >= 3),
        "pos_points": {k: round(v, 1) for k, v in pos_pts.items()},
    }


def player_season_total(p: dict, season: dict, weeks: tuple[int, int]) -> tuple[float, int]:
    wk = season["weekly"].get(p.get("nfl_key"), {})
    tot, games = 0.0, 0
    for w in range(weeks[0], weeks[1] + 1):
        v = wk.get(str(w), wk.get(w))
        if v is not None:
            tot += float(v)
            games += 1
    return round(tot, 1), games


def all_play(totals_by_team: dict[int, dict[int, float]], me: int) -> dict:
    """Weekly points of every team -> my all-play record and rank by season total."""
    wins = losses = ties = 0
    for w in totals_by_team[me]:
        for t, wk in totals_by_team.items():
            if t == me:
                continue
            a, b = totals_by_team[me][w], wk.get(w, 0.0)
            wins += a > b
            losses += a < b
            ties += a == b
    games = wins + losses + ties
    season_tot = {t: sum(wk.values()) for t, wk in totals_by_team.items()}
    rank = 1 + sum(1 for t, v in season_tot.items() if t != me and v > season_tot[me])
    return {"wins": wins, "losses": losses, "ties": ties, "pct": round(wins / games, 4) if games else None, "rank": rank,
            "teams": len(totals_by_team)}
