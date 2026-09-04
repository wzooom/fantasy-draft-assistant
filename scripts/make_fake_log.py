"""Self-play rehearsal: simulate a full draft from the cached pool and write a replay log.

  python scripts/make_fake_log.py [--seed 1] [--out logs/fake_picks.log] [--gap 45] [--noise 6]

The other teams draft like ESPN autopick: best available by noisy ADP, respecting ESPN position
limits, filling open starters when their picks run out, and taking K/DST only late.
MY team follows the assistant: each turn it takes the engine's #1 recommendation with the real
config. The summary at the end is the honest test of the roster the assistant would build.
Use --me-adp to make my team autopick too (for comparison).
"""
from __future__ import annotations

import argparse
import collections
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autopick import autodraft_pick  # noqa: E402
from cache import load_cache  # noqa: E402
from config import ROOT, load_config, load_secrets  # noqa: E402
from draft_state import FLEX_ELIGIBILITY, Pick, assign_slots, build_state, rounds_from_slots, team_on_pick  # noqa: E402
from players import build_player_db  # noqa: E402
from scoring import (  # noqa: E402
    dedicated_starters,
    flex_eligible_positions,
    impute_projections,
    my_counts,
    rank_candidates,
    replacement_baselines,
    roster_needs,
)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "logs" / "fake_picks.log")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--gap", type=float, default=45.0, help="seconds between picks in the log timestamps")
    ap.add_argument("--noise", type=float, default=6.0, help="ADP noise std-dev for the other teams")
    ap.add_argument("--team", type=int, help="my team id (default MY_TEAM_ID)")
    ap.add_argument("--me-adp", action="store_true", help="my team autopicks too instead of following the engine")
    ap.add_argument("--verbose", action="store_true", help="print the engine's top 6 at each of my picks")
    args = ap.parse_args()

    c = load_cache()
    if not c:
        print("no cache; run scripts/match_report.py first")
        return 1
    cfg = load_config()
    me = args.team if args.team is not None else load_secrets().my_team_id
    players, _ = build_player_db(c["pool"], c["byes"], cfg)
    impute_projections(players, cfg)
    info = c["info"]
    slots = info["lineup_slots"]
    limits = info.get("position_limits") or {}
    T, R = info["team_count"], rounds_from_slots(slots)
    order = info["draft_order"] or list(range(1, T + 1))
    dedicated = dedicated_starters(slots)
    felig = flex_eligible_positions(slots)
    baselines = replacement_baselines(players, slots, T, cfg)
    rng = random.Random(args.seed)

    by_id = {p["espn_id"]: p for p in players}
    rosters: dict[int, list[dict]] = {tid: [] for tid in order}
    drafted: set[int] = set()
    picks: list[Pick] = []
    my_log: list[tuple] = []
    t0 = time.time() - T * R * args.gap

    for overall in range(1, T * R + 1):
        tid = team_on_pick(order, overall)
        rnd = (overall - 1) // T + 1
        remaining = R - rnd + 1
        avail = [p for p in players if p["espn_id"] not in drafted and p.get("proj", 0) > 0]
        counts = my_counts(rosters[tid])
        if tid == me and not args.me_adp:
            st = build_state(picks, order, me, T, R)
            out = rank_candidates(players, drafted, rosters[me], slots, baselines, st.current_pick, st.horizon_pick,
                                  st.current_round, cfg, remaining_picks=st.my_remaining_picks, position_limits=limits)
            top = out["overall"][0]
            choice = by_id[top["espn_id"]]
            my_log.append((rnd, overall, top, out["needs"]))
            if args.verbose:
                drafted_by_pos = collections.Counter(by_id[pid]["pos"] for pid in drafted)
                print(f"\n-- my pick R{rnd} #{overall} (horizon {st.horizon_pick}, spare {out['needs']['spare']}, "
                      f"drafted so far {dict(drafted_by_pos)}; scarcity {out['scarcity']})")
                for cnd in out["overall"][:6]:
                    pa = f"{cnd['p_avail']*100:.0f}%" if cnd.get("p_avail") is not None else "-"
                    print(f"     {cnd['pos']:<4}{cnd['name'][:22]:<23}proj {cnd['proj']:>5.0f} vor {cnd['vor']:>6.1f} "
                          f"mult {cnd['mult']:<5} score {cnd['score']:>6.1f} P {pa:>4} {cnd['reason']}")
                best_by_pos = {pos: (lst[0]["name"], lst[0]["vor"], lst[0]["score"]) for pos, lst in out["by_pos"].items() if lst}
                print("     best per pos:", best_by_pos)
        else:
            choice = autodraft_pick(avail, counts, dedicated, slots, limits, remaining, rnd, R, rng, args.noise, felig)
        drafted.add(choice["espn_id"])
        rosters[tid].append(choice)
        picks.append(Pick(overall=overall, round=rnd, round_pick=(overall - 1) % T + 1, team_id=tid,
                          player_id=choice["espn_id"], player_name=choice["name"], ts=t0 + overall * args.gap))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w") as f:
        for p in picks:
            pl = by_id[p.player_id]
            f.write(json.dumps(p.to_dict() | {"pos": pl["pos"], "nfl": pl["team"]}) + "\n")
    print(f"wrote {len(picks)} picks -> {args.out}  (seed {args.seed}, me = team {me}{' via ADP' if args.me_adp else ' via engine'})")

    # ---------------- summary
    mine = rosters[me]
    print(f"\n== my team ({'autopick' if args.me_adp else 'engine'}) by round")
    if my_log:
        print(f"  {'R':<3}{'#':<5}{'pos':<4}{'player':<24}{'bye':<4}{'proj':>6}{'vor':>7}{'P%':>5}  {'flag':<9}{'why':<22}{'spare':>5}")
        for rnd, overall, top, needs in my_log:
            pa = f"{top['p_avail']*100:.0f}" if top.get("p_avail") is not None else "-"
            print(f"  {rnd:<3}{overall:<5}{top['pos']:<4}{top['name'][:23]:<24}{str(top.get('bye') or '-'):<4}{top['proj']:>6.0f}"
                  f"{top['vor']:>7.1f}{pa:>5}  {top['flag']:<9}{top['reason'][:22]:<22}{str(needs['spare']):>5}")
    else:
        for i, p in enumerate(mine, 1):
            print(f"  R{i:<3}{p['pos']:<4}{p['name']}")
    rows = assign_slots(mine, slots)
    empty_starters = [slot for slot, p in rows if p is None and slot != "BN"]
    over = [f"{pos}:{n}>{limits[pos]}" for pos, n in my_counts(mine).items() if limits.get(pos) is not None and n > limits[pos]]
    print(f"  counts: {dict(my_counts(mine))}")
    print(f"  starters filled: {'YES' if not empty_starters else 'NO, empty: ' + ' '.join(empty_starters)}   over ESPN limit: {over or 'none'}")
    print("  lineup: " + ", ".join(f"{slot} {p['name'].split()[-1] if p else '-'}" for slot, p in rows if slot != "BN"))

    print("\n== other teams: position counts (K/DST rounds)")
    kd_rounds = []
    for tid in order:
        if tid == me:
            continue
        cnt = my_counts(rosters[tid])
        rds = [p.round for p in picks if p.team_id == tid and by_id[p.player_id]["pos"] in ("K", "DST")]
        kd_rounds += rds
        emp = [slot for slot, p in assign_slots(rosters[tid], slots) if p is None and slot != "BN"]
        print(f"  team {tid:<3} " + " ".join(f"{k}{v}" for k, v in cnt.items()) + f"   K/DST rounds {rds}" + (f"   EMPTY {emp}" if emp else ""))
    n_kd = sum(1 for p in picks if by_id[p.player_id]["pos"] in ("K", "DST"))
    print(f"  K/DST drafted overall: {n_kd} (rounds {min(kd_rounds) if kd_rounds else '-'}..{max(kd_rounds) if kd_rounds else '-'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
