"""Run the backtest grid (years x slots x seeds x {engine, autopick}) and write analysis-ready files.

  python backtest/run.py                              full grid from backtest/config.yaml
  python backtest/run.py --years 2024 --slots 1,6,12 --seeds 1 --label quick

Outputs in backtest/results/<label>/: runs.csv (one row per draft), picks.csv (one row per my pick),
weeks.csv (one row per week), summary.json (aggregates used by report.py), config.json (what was run).
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import statistics
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backtest.data import HERE, build_season, load_bt_config  # noqa: E402
from backtest.season import all_play, best_lineup, player_season_total, season_summary  # noqa: E402
from backtest.simulate import draft  # noqa: E402
from draft_state import assign_slots  # noqa: E402

RESULTS = HERE / "results"
POSITIONS = ["QB", "RB", "WR", "TE", "K", "DST"]


def coerce(v: str):
    lv = v.strip().lower()
    if lv in ("true", "false"):
        return lv == "true"
    if lv in ("null", "none", ""):
        return None
    try:
        return int(lv)
    except ValueError:
        pass
    try:
        return float(lv)
    except ValueError:
        return v


def parse_set(items: list[str] | None) -> dict:
    """['ecr_weight=0.3', 'adp_anchor.strength=0.6'] -> {'ecr_weight': 0.3, 'adp_anchor': {'strength': 0.6}}"""
    out: dict = {}
    for item in items or []:
        if "=" not in item:
            raise SystemExit(f"--set expects key=value, got {item!r}")
        key, val = item.split("=", 1)
        node = out
        parts = key.strip().split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = coerce(val)
    return out


def apply_overrides(cfg: dict, overrides: dict) -> dict:
    for k, v in overrides.items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            apply_overrides(cfg[k], v)
        else:
            cfg[k] = v
    return cfg


def load_engine_cfg(bt_cfg: dict) -> dict:
    path = (HERE / bt_cfg.get("engine_config", "../config.yaml")).resolve()
    with open(path) as f:
        return yaml.safe_load(f) or {}


def evaluate(res: dict, season: dict, bt_cfg: dict, weeks: tuple[int, int]) -> tuple[dict, list[dict], list[dict]]:
    """Season metrics for my team plus league context (all-play vs the other 11 rosters)."""
    slots = bt_cfg["lineup_slots"]
    me = res["my_team"]
    summaries = {t: season_summary(r, season, slots, weeks) for t, r in res["rosters"].items()}
    mine = summaries[me]
    ap_opt = all_play({t: {w["week"]: w["optimal"] for w in s["weeks"]} for t, s in summaries.items()}, me)
    ap_real = all_play({t: {w["week"]: w["realistic"] for w in s["weeks"]} for t, s in summaries.items()}, me)
    others_opt = [s["optimal_total"] for t, s in summaries.items() if t != me]

    # per-pick stats
    roster = res["rosters"][me]
    drafted_before: set[int] = set()
    all_picks_sorted = sorted(res["picks"], key=lambda p: p.overall)
    by_id = {p["espn_id"]: p for p in res["players"]}
    totals = {p["espn_id"]: player_season_total(p, season, weeks) for p in res["players"]}
    pick_rows = []
    idx = 0
    for mp in res["my_picks"]:
        while idx < len(all_picks_sorted) and all_picks_sorted[idx].overall < mp["overall"]:
            drafted_before.add(all_picks_sorted[idx].player_id)
            idx += 1
        p = mp["player"]
        actual, games = totals[p["espn_id"]]
        same_pos_avail = [q for q in res["players"] if q["pos"] == p["pos"] and q["espn_id"] not in drafted_before]
        best_alt = max(same_pos_avail, key=lambda q: totals[q["espn_id"]][0], default=None)
        best_alt_pts = totals[best_alt["espn_id"]][0] if best_alt else actual
        # best remaining at any position with ADP within 24 picks (a realistic alternative), by actual points
        near = [q for q in res["players"] if q["espn_id"] not in drafted_before and (q.get("adp") or q.get("ecr_rank") or 999) <= mp["overall"] + 24]
        best_near = max(near, key=lambda q: totals[q["espn_id"]][0], default=None)
        info = mp.get("info") or {}
        pick_rows.append({
            "round": mp["round"], "overall": mp["overall"], "name": p["name"], "pos": p["pos"], "team": p["team"],
            "bye": p.get("bye"), "proj": round(float(p.get("proj") or 0), 1), "adp": p.get("adp"), "ecr_rank": p.get("ecr_rank"),
            "actual": actual, "games": games, "ghost": bool(p.get("ghost")),
            "best_same_pos": best_alt["name"] if best_alt else "", "best_same_pos_pts": best_alt_pts,
            "regret_same_pos": round(best_alt_pts - actual, 1),
            "best_nearby": best_near["name"] if best_near else "", "best_nearby_pos": best_near["pos"] if best_near else "",
            "best_nearby_pts": totals[best_near["espn_id"]][0] if best_near else actual,
            "reason": info.get("reason", ""), "p_avail": info.get("p_avail"), "value": info.get("value"), "vor": info.get("vor"),
            "spare": info.get("spare"), "alternatives": "; ".join(f"{n} {ps} {sc}" for n, ps, sc in info.get("rank_alternatives", [])),
        })
        drafted_before.add(p["espn_id"])

    top8 = pick_rows[:8]
    top6 = pick_rows[:6]
    rows_slots = assign_slots(roster, slots)
    counts = collections.Counter(p["pos"] for p in roster)
    kd_rounds = [r["round"] for r in pick_rows if r["pos"] in ("K", "DST")]
    run = {
        "optimal_total": mine["optimal_total"], "realistic_total": mine["realistic_total"],
        "optimal_1_14": mine["optimal_1_14"], "realistic_1_14": mine["realistic_1_14"],
        "allplay_pct_opt": ap_opt["pct"], "rank_opt": ap_opt["rank"], "allplay_pct_real": ap_real["pct"], "rank_real": ap_real["rank"],
        "league_median_opt": round(statistics.median(others_opt), 1), "league_best_opt": round(max(others_opt), 1),
        "starters_filled": all(p is not None for slot, p in rows_slots if slot != "BN"),
        "empty_slot_weeks": mine["empty_slot_weeks"], "empty_slots_total": mine["empty_slots_total"],
        "bye_conflict_weeks": mine["bye_conflict_weeks"],
        **{f"pts_{pos}": mine["pos_points"].get(pos, 0.0) for pos in POSITIONS},
        **{f"n_{pos}": counts.get(pos, 0) for pos in POSITIONS},
        "first_kdst_round": min(kd_rounds) if kd_rounds else None,
        "proj_top8": round(sum(r["proj"] for r in top8), 1), "actual_top8": round(sum(r["actual"] for r in top8), 1),
        "busts_top8": sum(1 for r in top8 if r["actual"] < 0.6 * r["proj"]),
        "games_missed_top6": sum(max(0, (weeks[1] - weeks[0] + 1) - 1 - r["games"]) for r in top6),  # minus 1 for the bye
        "ghosts_drafted": sum(1 for r in pick_rows if r["ghost"]),
        "regret_same_pos_total": round(sum(r["regret_same_pos"] for r in pick_rows), 1),
        "regret_same_pos_top8": round(sum(r["regret_same_pos"] for r in top8), 1),
        "adp_value": round(sum((r["adp"] or r["ecr_rank"] or r["overall"]) - r["overall"] for r in pick_rows), 1),
        "actual_rounds_1_3": round(sum(r["actual"] for r in pick_rows if r["round"] <= 3), 1),
        "actual_rounds_4_8": round(sum(r["actual"] for r in pick_rows if 4 <= r["round"] <= 8), 1),
        "actual_rounds_9_plus": round(sum(r["actual"] for r in pick_rows if r["round"] >= 9), 1),
        "draft_order": " ".join(r["pos"] for r in pick_rows),
    }
    week_rows = [{"week": w["week"], "optimal": w["optimal"], "realistic": w["realistic"], "empty_slots": w["empty_slots"],
                  "roster_on_bye": w["roster_on_bye"],
                  "league_median_opt": round(statistics.median([summaries[t]["weeks"][i]["optimal"] for t in summaries if t != me]), 1)}
                 for i, w in enumerate(mine["weeks"])]
    return run, pick_rows, week_rows


def aggregate(runs: list[dict]) -> dict:
    def mean(xs):
        xs = [x for x in xs if x is not None]
        return round(statistics.mean(xs), 2) if xs else None

    def block(rows: list[dict]) -> dict:
        eng = [r for r in rows if r["strategy"] == "engine"]
        auto = [r for r in rows if r["strategy"] == "autopick"]
        pairs = {}
        for r in rows:
            pairs.setdefault((r["year"], r["slot"], r["seed"]), {})[r["strategy"]] = r
        deltas = [(p["engine"]["optimal_total"] - p["autopick"]["optimal_total"]) for p in pairs.values() if "engine" in p and "autopick" in p]
        deltas_real = [(p["engine"]["realistic_total"] - p["autopick"]["realistic_total"]) for p in pairs.values() if "engine" in p and "autopick" in p]
        out = {"n_runs": len(pairs), "delta_optimal_mean": mean(deltas), "delta_realistic_mean": mean(deltas_real),
               "delta_optimal_std": round(statistics.pstdev(deltas), 1) if len(deltas) > 1 else None,
               "engine_beats_autopick_pct": round(100 * sum(d > 0 for d in deltas) / len(deltas), 1) if deltas else None}
        for name, grp in (("engine", eng), ("autopick", auto)):
            out[name] = {k: mean([r[k] for r in grp]) for k in (
                "optimal_total", "realistic_total", "optimal_1_14", "realistic_1_14", "allplay_pct_opt", "rank_opt", "allplay_pct_real",
                "rank_real", "league_median_opt", "empty_slot_weeks", "empty_slots_total", "bye_conflict_weeks", "proj_top8", "actual_top8",
                "busts_top8", "games_missed_top6", "ghosts_drafted", "regret_same_pos_total", "regret_same_pos_top8", "adp_value",
                "actual_rounds_1_3", "actual_rounds_4_8", "actual_rounds_9_plus", "first_kdst_round",
                *[f"pts_{p}" for p in POSITIONS], *[f"n_{p}" for p in POSITIONS])}
            out[name]["starters_filled_pct"] = round(100 * sum(1 for r in grp if r["starters_filled"]) / len(grp), 1) if grp else None
        return out

    by_year = {str(y): block([r for r in runs if r["year"] == y]) for y in sorted({r["year"] for r in runs})}
    by_slot = {str(s): block([r for r in runs if r["slot"] == s]) for s in sorted({r["slot"] for r in runs})}
    overall = block(runs)
    yd = [b["delta_optimal_mean"] for b in by_year.values() if b["delta_optimal_mean"] is not None]
    sd = [b["delta_optimal_mean"] for b in by_slot.values() if b["delta_optimal_mean"] is not None]
    overall["consistency"] = {
        "delta_min_year": min(yd) if yd else None, "delta_max_year": max(yd) if yd else None,
        "years_positive": f"{sum(1 for d in yd if d > 0)}/{len(yd)}",
        "delta_min_slot": min(sd) if sd else None, "slots_positive": f"{sum(1 for d in sd if d > 0)}/{len(sd)}",
        "delta_optimal_std": overall.get("delta_optimal_std"),
    }
    return {"overall": overall, "by_year": by_year, "by_slot": by_slot}


def append_index(out_dir: Path, summary: dict, overrides: dict, note: str) -> None:
    path = RESULTS / "index.csv"
    o = summary["overall"]
    row = {"label": summary["label"], "when": time.strftime("%Y-%m-%d %H:%M"), "note": note, "overrides": json.dumps(overrides, sort_keys=True),
           "ecr_weight": summary["engine_config"].get("ecr_weight"), "adp_anchor": json.dumps(summary["engine_config"].get("adp_anchor")),
           "value_model": summary["engine_config"].get("value_model"), "n_pairs": o["n_runs"],
           "delta_opt": o["delta_optimal_mean"], "delta_real": o["delta_realistic_mean"], "win_pct": o["engine_beats_autopick_pct"],
           "allplay_eng": o["engine"]["allplay_pct_opt"], "allplay_auto": o["autopick"]["allplay_pct_opt"], "rank_eng": o["engine"]["rank_opt"],
           "delta_std": o["consistency"]["delta_optimal_std"], "min_year": o["consistency"]["delta_min_year"],
           "years_pos": o["consistency"]["years_positive"], "min_slot": o["consistency"]["delta_min_slot"], "slots_pos": o["consistency"]["slots_positive"],
           "by_year": json.dumps({y: b["delta_optimal_mean"] for y, b in summary["by_year"].items()}),
           "regret8_eng": o["engine"]["regret_same_pos_top8"], "busts8_eng": o["engine"]["busts_top8"],
           "pts_WR_eng": o["engine"]["pts_WR"], "pts_RB_eng": o["engine"]["pts_RB"], "pts_QB_eng": o["engine"]["pts_QB"], "pts_TE_eng": o["engine"]["pts_TE"]}
    new = not path.exists()
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(row.keys()))
        if new:
            w.writeheader()
        w.writerow(row)


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    keys = list(rows[0].keys())
    for r in rows[1:]:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=str)
    ap.add_argument("--slots", type=str, help="comma list or 'all'")
    ap.add_argument("--seeds", type=str)
    ap.add_argument("--label", type=str)
    ap.add_argument("--teams", type=int)
    ap.add_argument("--strategies", type=str, default="engine,autopick")
    ap.add_argument("--value-model", type=str, choices=["vor", "dropoff"], help="override the engine's value_model")
    ap.add_argument("--set", action="append", metavar="KEY=VALUE", help="override an engine config key (dotted keys ok); repeatable")
    ap.add_argument("--note", type=str, default="", help="free text stored with the run in results/index.csv")
    args = ap.parse_args()
    cfg = load_bt_config()
    if args.teams:
        cfg["teams"] = args.teams
    years = [int(x) for x in args.years.split(",")] if args.years else cfg["years"]
    slots_cfg = args.slots or cfg.get("my_slots", "all")
    slots = list(range(1, int(cfg["teams"]) + 1)) if slots_cfg == "all" else [int(x) for x in str(slots_cfg).replace("[", "").replace("]", "").split(",")]
    seeds = [int(x) for x in args.seeds.split(",")] if args.seeds else cfg["seeds"]
    label = args.label or cfg.get("label", "run")
    strategies = args.strategies.split(",")
    engine_cfg = load_engine_cfg(cfg)
    overrides = parse_set(args.set)
    if args.value_model:
        overrides["value_model"] = args.value_model
    apply_overrides(engine_cfg, overrides)
    weeks = tuple(cfg.get("weeks", [1, 17]))

    out_dir = RESULTS / label
    out_dir.mkdir(parents=True, exist_ok=True)
    runs, picks, weeks_rows = [], [], []
    t0 = time.time()
    total = len(years) * len(slots) * len(seeds) * len(strategies)
    done = 0
    for y in years:
        season = build_season(y, cfg, verbose=False)
        for slot in slots:
            for seed in seeds:
                for strat in strategies:
                    res = draft(season, cfg, engine_cfg, slot, seed, strat)
                    run, pick_rows, week_rows = evaluate(res, season, cfg, weeks)
                    key = {"label": label, "year": y, "slot": slot, "seed": seed, "strategy": strat}
                    runs.append({**key, **run})
                    picks += [{**key, **r} for r in pick_rows]
                    weeks_rows += [{**key, **r} for r in week_rows]
                    done += 1
                    if done % 10 == 0 or done == total:
                        print(f"  {done}/{total} drafts  ({time.time() - t0:.0f}s)  last: {y} slot {slot} seed {seed} {strat}: "
                              f"opt {run['optimal_total']} real {run['realistic_total']} rank {run['rank_opt']}")
    write_csv(out_dir / "runs.csv", runs)
    write_csv(out_dir / "picks.csv", picks)
    write_csv(out_dir / "weeks.csv", weeks_rows)
    summary = {"label": label, "generated": time.time(), "note": args.note, "overrides": overrides,
               "projection_source": season.get("projection_source", "ecr"),
               "years": years, "slots": slots, "seeds": seeds, "teams": cfg["teams"],
               "weeks": list(weeks), "engine_config": engine_cfg, "backtest_config": {k: v for k, v in cfg.items() if k != "scoring"},
               "scoring": cfg["scoring"], **aggregate(runs)}
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
    (out_dir / "config.json").write_text(json.dumps({"backtest": cfg, "engine": engine_cfg, "overrides": overrides}, indent=1, default=str))
    append_index(out_dir, summary, overrides, args.note)
    o = summary["overall"]
    print(f"\n== {label}: {o['n_runs']} paired drafts; engine vs autopick (optimal lineups): "
          f"{o['engine']['optimal_total']} vs {o['autopick']['optimal_total']} (delta {o['delta_optimal_mean']}), "
          f"engine wins {o['engine_beats_autopick_pct']}% of pairs; all-play {o['engine']['allplay_pct_opt']} vs {o['autopick']['allplay_pct_opt']}")
    print(f"   realistic lineups: {o['engine']['realistic_total']} vs {o['autopick']['realistic_total']} (delta {o['delta_realistic_mean']})")
    cst = o["consistency"]
    print(f"   consistency: std {cst['delta_optimal_std']}, worst year {cst['delta_min_year']} ({cst['years_positive']} positive), "
          f"worst slot {cst['delta_min_slot']} ({cst['slots_positive']} positive); by year "
          + ", ".join(f"{y}: {b['delta_optimal_mean']}" for y, b in summary["by_year"].items()))
    print(f"   files: {out_dir}/runs.csv picks.csv weeks.csv summary.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
