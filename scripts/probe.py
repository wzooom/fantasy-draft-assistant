"""M1 probe: print league settings, teams, draft order/status, byes, player pool sample.

  python scripts/probe.py            one-shot dump
  python scripts/probe.py --watch    poll draft detail every 4 s and print pick count (M3)
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import load_config, load_secrets  # noqa: E402
from draft_state import build_state, rounds_from_slots  # noqa: E402
from espn_client import EspnClient, describe_error  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--watch", action="store_true")
    ap.add_argument("--interval", type=float, default=4.0)
    ap.add_argument("--top", type=int, default=15)
    args = ap.parse_args()

    sec = load_secrets()
    cfg = load_config()
    print(f"league {sec.league_id} season {sec.season}; secrets missing: {sec.missing() or 'none'}")
    if not sec.swid:
        print("WARNING: SWID is empty. Private leagues normally need both ESPN_S2 and SWID; expect a 401.")

    try:
        client = EspnClient(sec.league_id, sec.season, sec.espn_s2, sec.swid)
        info = client.league_info()
    except Exception as e:  # noqa: BLE001
        print("FAILED:", describe_error(e))
        return 1

    print(f"\n== {info['name']}  ({info['scoring_label']}, rec pts {info['reception_points']})")
    print(f"teams: {info['team_count']}   lineup slots: {info['lineup_slots']}")
    rounds = rounds_from_slots(info["lineup_slots"])
    print(f"rounds (roster size excl. IR): {rounds}")
    dd = info.get("draft_date_ms")
    when = datetime.fromtimestamp(dd / 1000).strftime("%a %b %d %H:%M") if dd else "?"
    print(f"draft: type={info['draft_type']} orderType={info['draft_order_type']} "
          f"date={when} secs/pick={info['seconds_per_pick']}")
    print(f"draft order (team ids): {info['draft_order'] or 'NOT SET YET'}")
    print("\n== teams (set MY_TEAM_ID in .env to yours)")
    for tid, t in sorted(info["teams"].items()):
        print(f"  id={tid:<3} {t['abbrev']:<5} {t['name']:<30} {'<-- you (matches SWID)' if t['mine'] else ''}")

    detail = client.draft_detail()
    print(f"\n== draft detail: in_progress={detail['in_progress']} drafted={detail['drafted']} picks={len(detail['picks'])}")
    for p in detail["picks"][-5:]:
        print(f"  #{p.overall:<3} R{p.round}.{p.round_pick:<3} team {p.team_id:<3} player {p.player_id}")

    if sec.my_team_id is not None:
        st = build_state(detail["picks"], info["draft_order"], sec.my_team_id, info["team_count"], rounds,
                         cfg.get("my_draft_slot"))
        print(f"my picks: {st.my_pick_numbers[:6]}...  current={st.current_pick} next mine={st.my_next_pick} "
              f"until={st.picks_until_mine} on clock={st.on_the_clock_team}")

    byes = client.bye_weeks()
    print(f"\n== bye weeks: {len(byes['by_abbrev'])} teams  e.g. {dict(list(sorted(byes['by_abbrev'].items()))[:6])}")

    pool = client.player_pool()
    with_proj = sum(1 for p in pool if p["espn_proj"])
    with_adp = sum(1 for p in pool if p["espn_adp"])
    print(f"\n== player pool: {len(pool)} players, {with_proj} with projections, {with_adp} with ESPN ADP")
    print(f"  {'name':<24}{'pos':<5}{'team':<5}{'bye':<5}{'proj':>7}{'adp':>7}{'erank':>7}  inj")
    for p in pool[: args.top]:
        bye = byes["by_id"].get(p["pro_team_id"], "-")
        print(f"  {p['name'][:23]:<24}{p['pos']:<5}{p['team']:<5}{str(bye):<5}{(p['espn_proj'] or 0):>7.1f}"
              f"{str(p['espn_adp'] or '-'):>7}{str(p['espn_rank'] or '-'):>7}  {p['injury'] or ''}")
    by_pos = {}
    for p in pool:
        by_pos[p["pos"]] = by_pos.get(p["pos"], 0) + 1
    print(f"  by position: {by_pos}")

    if args.watch:
        print(f"\n== watching draft detail every {args.interval}s (Ctrl-C to stop)")
        seen = 0
        while True:
            try:
                d = client.draft_detail()
                n = len(d["picks"])
                stamp = time.strftime("%H:%M:%S")
                if n != seen:
                    last = d["picks"][-1] if d["picks"] else None
                    print(f"{stamp} picks={n} in_progress={d['in_progress']} drafted={d['drafted']}"
                          + (f"  last: #{last.overall} team {last.team_id} player {last.player_id}" if last else ""))
                    seen = n
                else:
                    print(f"{stamp} picks={n} (no change) in_progress={d['in_progress']}")
            except Exception as e:  # noqa: BLE001
                print(time.strftime("%H:%M:%S"), "poll error:", describe_error(e))
            time.sleep(args.interval)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
