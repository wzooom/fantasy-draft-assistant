"""Deterministic fake league: 12 teams, standard slots, declining projections, ADP by value."""
from __future__ import annotations

from draft_state import Pick, team_on_pick

SLOTS = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "RB/WR/TE": 1, "D/ST": 1, "K": 1, "BE": 7, "IR": 1}
ORDER = list(range(1, 13))
CURVES = {  # pos: (count, top projection, per-rank drop)
    "QB": (32, 380.0, 6.0),
    "RB": (70, 330.0, 3.5),
    "WR": (90, 320.0, 2.8),
    "TE": (40, 250.0, 5.0),
    "K": (32, 150.0, 1.5),
    "DST": (32, 130.0, 1.5),
}
CFG = {
    "adp_sd_default": 7, "adp_sd_min": 3, "take_now_below": 0.40, "safe_above": 0.75,
    "bench_targets": {"QB": 1, "RB": 3, "WR": 3, "TE": 1, "K": 0, "DST": 0},
    "flex_share": {"RB": 0.45, "WR": 0.45, "TE": 0.10},
    "superflex_share": {"QB": 0.70, "RB": 0.10, "WR": 0.15, "TE": 0.05},
    "bench_weight": 0.8, "full_weight": {"default": 0.4, "K": 0.2, "DST": 0.2},
    "kdst_earliest_round": 12, "bye_penalty_pct": 0.05, "flex_weight": 0.9,
    "scarcity_scale": 40, "scarcity_max": 0.5, "pos_weight": {}, "value_model": "vor", "ecr_weight": 0.0, "adp_anchor": {}, "starter_urgency": 1.25, "starter_urgency_spare": 2, "take_now_top_n": 8, "top_n_overall": 40, "top_n_pos": 5,
}


def make_players() -> list[dict]:
    players = []
    pid = 1000
    for pos, (n, top, drop) in CURVES.items():
        for i in range(n):
            pid += 1
            players.append({
                "espn_id": pid, "name": f"{pos} Player{i + 1}", "pos": pos, "team": f"T{i % 32:02d}",
                "pro_team_id": i % 32 + 1, "bye": 5 + (i % 10), "espn_proj": round(top - drop * i, 1),
                "espn_adp": None, "espn_rank": None, "injury": "ACTIVE", "pct_owned": 50.0,
                "ecr_rank": None, "ecr_sd": None, "adp": None, "adp_sd": 5.0,
            })
    # ADP: skill players by a crude value order (projection minus a positional discount), K/DST last.
    discount = {"QB": 120, "RB": 0, "WR": 0, "TE": 40, "K": 400, "DST": 400}
    ordered = sorted(players, key=lambda p: -(p["espn_proj"] - discount[p["pos"]]))
    for rank, p in enumerate(ordered, 1):
        p["adp"] = float(rank)
        p["ecr_rank"] = float(rank)
        p["espn_rank"] = rank
    return players


def make_picks(players: list[dict], n: int, team_count: int = 12) -> list[Pick]:
    """First n picks strictly in ADP order, snake order of teams."""
    by_adp = sorted(players, key=lambda p: p["adp"])
    picks = []
    for overall in range(1, n + 1):
        p = by_adp[overall - 1]
        picks.append(Pick(overall=overall, round=(overall - 1) // team_count + 1,
                          round_pick=(overall - 1) % team_count + 1,
                          team_id=team_on_pick(ORDER, overall), player_id=p["espn_id"], player_name=p["name"]))
    return picks
