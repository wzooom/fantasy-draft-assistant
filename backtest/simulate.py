"""One simulated draft in a past season: my team follows the engine (or autopick), others autopick."""
from __future__ import annotations

import copy
import random

from autopick import autodraft_pick
from draft_state import Pick, build_state, pick_numbers_for_slot, rounds_from_slots, team_on_pick
from scoring import (
    dedicated_starters,
    flex_eligible_positions,
    impute_projections,
    my_counts,
    rank_candidates,
    replacement_baselines,
)


def draft(season: dict, bt_cfg: dict, engine_cfg: dict, my_slot: int, seed: int, strategy: str) -> dict:
    """strategy: 'engine' (assistant's #1 each turn) or 'autopick' (same opponent model as everyone else).
    Returns {'picks': [...], 'rosters': {team_id: [player]}, 'my_team': id, 'my_picks': [...]}"""
    players = copy.deepcopy(season["players"])
    impute_projections(players, engine_cfg)
    slots = dict(bt_cfg["lineup_slots"])
    limits = dict(bt_cfg.get("position_limits") or {})
    T = int(bt_cfg["teams"])
    R = rounds_from_slots(slots)
    order = list(range(1, T + 1))
    me = my_slot
    dedicated = dedicated_starters(slots)
    felig = flex_eligible_positions(slots)
    baselines = replacement_baselines(players, slots, T, engine_cfg)
    rng = random.Random(seed)
    noise = float(bt_cfg.get("autopick_noise", 6.0))

    by_id = {p["espn_id"]: p for p in players}
    rosters: dict[int, list[dict]] = {t: [] for t in order}
    drafted: set[int] = set()
    picks: list[Pick] = []
    my_picks: list[dict] = []
    for overall in range(1, T * R + 1):
        tid = team_on_pick(order, overall)
        rnd = (overall - 1) // T + 1
        remaining = R - rnd + 1
        counts = my_counts(rosters[tid])
        avail = [p for p in players if p["espn_id"] not in drafted and p.get("proj", 0) > 0]
        info = None
        if tid == me and strategy == "engine":
            st = build_state(picks, order, me, T, R)
            out = rank_candidates(players, drafted, rosters[me], slots, baselines, st.current_pick, st.horizon_pick,
                                  st.current_round, engine_cfg, remaining_picks=st.my_remaining_picks, position_limits=limits)
            top = out["overall"][0] if out["overall"] else None
            if top is None:  # nothing scored (should not happen); fall back to autopick
                choice = autodraft_pick(avail, counts, dedicated, slots, limits, remaining, rnd, R, rng, noise, felig)
            else:
                choice = by_id[top["espn_id"]]
                info = {"reason": top["reason"], "p_avail": top["p_avail"], "value": top.get("value"), "vor": top["vor"],
                        "score": top["score"], "spare": out["needs"]["spare"], "horizon": st.horizon_pick,
                        "rank_alternatives": [(c["name"], c["pos"], c["score"]) for c in out["overall"][1:4]]}
        else:
            choice = autodraft_pick(avail, counts, dedicated, slots, limits, remaining, rnd, R, rng, noise, felig)
        drafted.add(choice["espn_id"])
        rosters[tid].append(choice)
        picks.append(Pick(overall=overall, round=rnd, round_pick=(overall - 1) % T + 1, team_id=tid,
                          player_id=choice["espn_id"], player_name=choice["name"]))
        if tid == me:
            my_picks.append({"overall": overall, "round": rnd, "player": choice, "info": info or {},
                             "available_ids": None})
    return {"picks": picks, "rosters": rosters, "my_team": me, "my_picks": my_picks, "players": players,
            "my_pick_numbers": pick_numbers_for_slot(my_slot, T, R), "rounds": R}
