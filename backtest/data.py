"""Download, cache and shape historical data for the backtest.

  python backtest/data.py --years 2024          build + report one season
  python backtest/data.py                       all years in backtest/config.yaml

Sources: nflverse (weekly player/team stats, schedules, injuries), FantasyFootballCalculator (ADP by
year), DynastyProcess mirror of FantasyPros ECR (weekly snapshots). Preseason projections are not
freely available for past years, so the engine gets a proxy: ECR positional rank mapped onto the
average points-by-rank curve of the previous seasons.
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import sys
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backtest.points import average_curves, dst_points, kicker_points, points_for_rank, rank_curve  # noqa: E402
from players import Matcher, format_report, norm_name, norm_pos, norm_team  # noqa: E402

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
UA = {"User-Agent": "Mozilla/5.0 (personal draft tool backtest)"}
NFLVERSE = "https://github.com/nflverse/nflverse-data/releases/download"
URLS = {
    "player_week": NFLVERSE + "/stats_player/stats_player_week_{y}.csv",
    "team_week": NFLVERSE + "/stats_team/stats_team_week_{y}.csv",
    "games": NFLVERSE + "/schedules/games.csv",
    "injuries": NFLVERSE + "/injuries/injuries_{y}.csv",
    "ffc": "https://fantasyfootballcalculator.com/api/v1/adp/{fmt}?teams={teams}&year={y}&position=all",
    "ecr": "https://github.com/dynastyprocess/data/raw/master/files/db_fpecr.parquet",
}
POS_KEEP = {"QB", "RB", "WR", "TE", "K"}
# Historical name aliases (ranking-site name -> nflverse name), applied to ECR/ADP rows before matching.
ALIASES = {"hollywood brown": "marquise brown", "michael badgley": "mike badgley", "joshua palmer": "josh palmer",
           "jeff wilson": "jeffery wilson", "drew ogletree": "andrew ogletree", "scotty miller": "scott miller",
           "rodney williams": "rod williams", "gabe davis": "gabriel davis", "dj moore": "d j moore",
           "kenneth walker": "kenneth walker", "chig okonkwo": "chigoziem okonkwo", "cam akers": "cam akers"}
WEEKS_REG = 18


def load_bt_config(path: Path = HERE / "config.yaml") -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


# ------------------------------------------------------------------ download / cache


def fetch(url: str, dest: Path, force: bool = False) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0 and not force:
        return dest
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        f.write(r.read())
    return dest


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def player_weeks(y: int) -> list[dict]:
    rows = read_csv(fetch(URLS["player_week"].format(y=y), DATA / str(y) / "player_week.csv"))
    return [r for r in rows if r.get("season_type") == "REG"]


def team_weeks(y: int) -> list[dict]:
    rows = read_csv(fetch(URLS["team_week"].format(y=y), DATA / str(y) / "team_week.csv"))
    return [r for r in rows if r.get("season_type", "REG") == "REG"]


def games(y: int) -> list[dict]:
    rows = read_csv(fetch(URLS["games"], DATA / "games.csv"))
    return [r for r in rows if r["season"] == str(y) and r["game_type"] == "REG"]


def injuries(y: int) -> list[dict]:
    try:
        return read_csv(fetch(URLS["injuries"].format(y=y), DATA / str(y) / "injuries.csv"))
    except Exception:  # noqa: BLE001 - injuries are optional
        return []


def ffc_adp(y: int, fmt: str, teams: int) -> list[dict]:
    dest = DATA / str(y) / f"ffc_{fmt}_{teams}.json"
    fetch(URLS["ffc"].format(y=y, fmt=fmt, teams=teams), dest)
    d = json.loads(dest.read_text())
    out = []
    for p in d.get("players", []):
        out.append({"player": p["name"], "norm": norm_name(p["name"]), "pos": norm_pos(p["position"]),
                    "team": norm_team(p.get("team")), "adp": float(p["adp"]), "adp_sd": float(p.get("stdev") or 0) or None,
                    "bye": p.get("bye")})
    return out


def ecr_snapshot(y: int, cutoff_md: str) -> tuple[list[dict], dict]:
    """Rows from the last redraft-overall snapshot on/before {y}-{cutoff}; plus K and DST positional lists."""
    dest = DATA / str(y) / "ecr.json"
    if dest.exists():
        d = json.loads(dest.read_text())
        return d["rows"], d["meta"]
    import pyarrow.parquet as pq

    pqp = fetch(URLS["ecr"], DATA / "db_fpecr.parquet")
    t = pq.read_table(pqp, columns=["page_type", "player", "pos", "team", "ecr", "sd", "scrape_date"]).to_pandas()
    t["scrape_date"] = t["scrape_date"].astype(str)
    lo, hi = f"{y}-08-10", f"{y}-{cutoff_md}"
    rows, meta = [], {}
    for page in ("redraft-overall", "redraft-k", "redraft-dst"):
        sub = t[(t.page_type == page) & (t.scrape_date >= lo) & (t.scrape_date <= hi)]
        if sub.empty:
            continue
        date = sub.scrape_date.max()
        snap = sub[sub.scrape_date == date]
        meta[page] = {"scrape_date": date, "rows": int(len(snap))}
        for r in snap.itertuples(index=False):
            rows.append({"page": page, "player": r.player, "norm": norm_name(r.player), "pos": norm_pos(r.pos),
                         "team": norm_team(r.team), "ecr": float(r.ecr), "sd": float(r.sd) if r.sd == r.sd else None})
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps({"rows": rows, "meta": meta}))
    return rows, meta


# ------------------------------------------------------------------ season tables


def team_byes(y: int) -> dict[str, int]:
    gm = games(y)
    teams = {norm_team(r["home_team"]) for r in gm} | {norm_team(r["away_team"]) for r in gm}
    played = collections.defaultdict(set)
    for r in gm:
        played[int(r["week"])].add(norm_team(r["home_team"]))
        played[int(r["week"])].add(norm_team(r["away_team"]))
    byes = {}
    for w in sorted(played):
        for tm in teams - played[w]:
            byes.setdefault(tm, w)
    return byes


def weekly_points(y: int, scoring: dict) -> tuple[dict[str, dict[int, float]], dict[str, dict]]:
    """Returns ({key: {week: pts}}, {key: meta}) for skill players, kickers (key = nflverse id) and
    D/ST (key = 'DST_<team>'). Skill points = nflverse standard points + receptions * reception_pts."""
    rec_pts = float(scoring.get("reception_pts", 1.0))
    pts: dict[str, dict[int, float]] = collections.defaultdict(dict)
    meta: dict[str, dict] = {}
    for r in player_weeks(y):
        pos = norm_pos(r["position"])
        if pos not in POS_KEEP:
            continue
        w = int(r["week"])
        if pos == "K":
            p = kicker_points(r, scoring.get("kicker"))
        else:
            p = float(r.get("fantasy_points") or 0) + float(r.get("receptions") or 0) * rec_pts
        key = r["player_id"]
        pts[key][w] = round(pts[key].get(w, 0.0) + p, 2)
        m = meta.setdefault(key, {"name": r["player_display_name"], "pos": pos, "team": norm_team(r["team"]), "first_week": w})
        if w < m["first_week"]:
            m["first_week"], m["team"] = w, norm_team(r["team"])
    # D/ST
    gm = games(y)
    score_of: dict[tuple[int, str], int] = {}
    for g in gm:
        w = int(g["week"])
        score_of[(w, norm_team(g["home_team"]))] = int(g["home_score"] or 0)
        score_of[(w, norm_team(g["away_team"]))] = int(g["away_score"] or 0)
    tw = team_weeks(y)
    yards = {(int(r["week"]), norm_team(r["team"])): float(r.get("passing_yards") or 0) + float(r.get("rushing_yards") or 0) for r in tw}
    for r in tw:
        w, tm, opp = int(r["week"]), norm_team(r["team"]), norm_team(r["opponent_team"])
        if (w, opp) not in score_of:
            continue
        key = f"DST_{tm}"
        pts[key][w] = dst_points(r, score_of[(w, opp)], yards.get((w, opp)), scoring.get("dst"))
        meta.setdefault(key, {"name": f"{tm} D/ST", "pos": "DST", "team": tm, "first_week": w})
    return pts, meta


def season_totals_by_pos(y: int, scoring: dict, weeks: tuple[int, int] = (1, 17)) -> dict[str, list[float]]:
    pts, meta = weekly_points(y, scoring)
    out: dict[str, list[float]] = collections.defaultdict(list)
    for key, wk in pts.items():
        out[meta[key]["pos"]].append(sum(v for w, v in wk.items() if weeks[0] <= w <= weeks[1]))
    return out


def projection_curves(y: int, scoring: dict, years_back: int) -> dict[str, list[float]]:
    return average_curves([rank_curve(season_totals_by_pos(y - k, scoring)) for k in range(1, years_back + 1)])


def build_season(y: int, cfg: dict, verbose: bool = True) -> dict:
    """Assemble everything one simulated season needs. Cached as backtest/data/{y}/season_<fmt>.json."""
    scoring = cfg["scoring"]
    source = str(cfg.get("projection_source", "adp"))
    tag = f"season_rec{scoring.get('reception_pts', 1.0)}_t{cfg['teams']}_{source}.json"
    dest = DATA / str(y) / tag
    if dest.exists():
        return json.loads(dest.read_text())

    pts, meta = weekly_points(y, scoring)
    byes = team_byes(y)
    curves = projection_curves(y, scoring, int(cfg.get("curve_years_back", 2)))
    ecr_rows, ecr_meta = ecr_snapshot(y, cfg.get("ecr_cutoff_month_day", "09-08"))
    adp_rows = ffc_adp(y, "ppr" if scoring.get("reception_pts", 1) >= 1 else ("half-ppr" if scoring.get("reception_pts", 1) > 0 else "standard"), int(cfg["teams"]))

    # Universe = everyone with a stat line that season (plus 32 D/ST); the engine's "espn_id" is a local int.
    pool = []
    key_of_id = {}
    for i, (key, m) in enumerate(sorted(meta.items(), key=lambda kv: kv[0]), start=1):
        pool.append({"espn_id": i, "name": m["name"], "pos": m["pos"], "team": m["team"], "pro_team_id": None,
                     "espn_proj": None, "espn_adp": None, "espn_rank": None, "injury": None, "pct_owned": 0.0,
                     "bye": byes.get(m["team"]), "ecr_rank": None, "ecr_sd": None, "ecr_pos_rank": None,
                     "adp": None, "adp_sd": None, "nfl_key": key})
        key_of_id[i] = key
    matcher = Matcher(pool, {}, threshold=88)
    for r in ecr_rows + adp_rows:
        r["norm"] = ALIASES.get(r["norm"], r["norm"])

    unmatched_ecr, unmatched_adp = [], []
    overall = sorted((r for r in ecr_rows if r["page"] == "redraft-overall"), key=lambda r: r["ecr"])
    pos_rank_counter: dict[str, int] = collections.Counter()
    for r in overall:
        p = matcher.match(r, "ecr")
        if p is None:
            unmatched_ecr.append({**r, "ecr_rank": r["ecr"], "ecr_pos_rank": None})
            continue
        if p["ecr_rank"] is None:
            pos_rank_counter[p["pos"]] += 1
            p["ecr_rank"], p["ecr_sd"], p["ecr_pos_rank"] = r["ecr"], r["sd"], pos_rank_counter[p["pos"]]
    for page, pos in (("redraft-k", "K"), ("redraft-dst", "DST")):
        for r in sorted((r for r in ecr_rows if r["page"] == page), key=lambda r: r["ecr"]):
            p = matcher.match({**r, "pos": pos}, "ecr")
            if p is None or p["ecr_pos_rank"] is not None:
                continue
            p["ecr_pos_rank"] = r["ecr"]
            if p["ecr_rank"] is None:
                p["ecr_rank"], p["ecr_sd"] = 250 + r["ecr"] * 4, r["sd"]  # deep, after the overall list
    for r in adp_rows:
        p = matcher.match(r, "adp")
        if p is None:
            unmatched_adp.append(r)
            continue
        if p["adp"] is None:
            p["adp"], p["adp_sd"] = r["adp"], r["adp_sd"]
    # Ranked preseason but no stat line that year (injured in camp, retired, cut): still draftable, 0 points.
    ghosts = {}
    for r in unmatched_ecr:
        if r["ecr_rank"] <= 300 and r["pos"] in POS_KEEP:
            ghosts[(r["norm"], r["pos"])] = {"name": r["player"], "pos": r["pos"], "team": r["team"], "ecr_rank": r["ecr_rank"], "ecr_sd": r["sd"]}
    for r in unmatched_adp:
        if r["pos"] in POS_KEEP:
            g = ghosts.setdefault((r["norm"], r["pos"]), {"name": r["player"], "pos": r["pos"], "team": r["team"], "ecr_rank": None, "ecr_sd": None})
            g["adp"], g["adp_sd"] = r["adp"], r["adp_sd"]
    for g in ghosts.values():
        i = len(pool) + 1
        if g.get("ecr_rank") is None and g.get("adp"):
            g["ecr_rank"] = g["adp"]
        pos_rank_counter[g["pos"]] += 1
        pool.append({"espn_id": i, "name": g["name"], "pos": g["pos"], "team": g["team"], "pro_team_id": None, "espn_proj": None,
                     "espn_adp": None, "espn_rank": None, "injury": "OUT", "pct_owned": 0.0, "bye": byes.get(g["team"]),
                     "ecr_rank": g["ecr_rank"], "ecr_sd": g.get("ecr_sd"), "ecr_pos_rank": pos_rank_counter[g["pos"]],
                     "adp": g.get("adp"), "adp_sd": g.get("adp_sd"), "nfl_key": f"GHOST_{i}", "ghost": True})
        key_of_id[i] = f"GHOST_{i}"
        pts[f"GHOST_{i}"] = {}
    # Projection proxy. "adp": market-implied points (ADP positional rank on the prior-seasons curve), ECR rank
    # as the fallback beyond the ADP list, kept monotonic. "ecr": ECR positional rank on the curve.
    by_pos_pool: dict[str, list[dict]] = collections.defaultdict(list)
    for p in pool:
        by_pos_pool[p["pos"]].append(p)
    for pos, ps in by_pos_pool.items():
        curve = curves.get(pos, [])
        if source == "adp":
            with_adp = sorted((q for q in ps if q["adp"]), key=lambda q: q["adp"])
            rest = sorted((q for q in ps if not q["adp"] and q["ecr_pos_rank"]), key=lambda q: q["ecr_pos_rank"])
            for i, q in enumerate(with_adp, start=1):
                q["proj_rank"] = float(i)
            for j, q in enumerate(rest, start=1):
                q["proj_rank"] = float(len(with_adp) + j)
        else:
            for q in ps:
                if q["ecr_pos_rank"]:
                    q["proj_rank"] = float(q["ecr_pos_rank"])
        for q in ps:
            if q.get("proj_rank"):
                q["espn_proj"] = round(points_for_rank(curve, q["proj_rank"]), 1)
            if q["espn_id"] in key_of_id:
                q["espn_rank"] = q["ecr_rank"]

    inj: dict[str, dict[int, str]] = collections.defaultdict(dict)
    for r in injuries(y):
        if r.get("game_type", "REG") != "REG" or not r.get("gsis_id"):
            continue
        st = (r.get("report_status") or "").strip()
        if st in ("Out", "Doubtful"):
            inj[r["gsis_id"]][int(r["week"])] = st

    unmatched_ecr = [r for r in unmatched_ecr if (r["norm"], r["pos"]) not in ghosts]
    unmatched_adp = [r for r in unmatched_adp if (r["norm"], r["pos"]) not in ghosts]
    report = {"unmatched_ecr": sorted(unmatched_ecr, key=lambda r: r["ecr"]), "unmatched_adp": sorted(unmatched_adp, key=lambda r: r["adp"]),
              "review": sorted(matcher.review, key=lambda r: r["score"]), "n_espn": len(pool),
              "n_ecr_matched": sum(1 for p in pool if p["ecr_rank"] is not None), "n_adp_matched": sum(1 for p in pool if p["adp"] is not None),
              "n_no_bye": sum(1 for p in pool if not p["bye"])}
    season = {"year": y, "players": [p for p in pool if p["ecr_rank"] is not None],
              "weekly": {key_of_id[p["espn_id"]]: pts[key_of_id[p["espn_id"]]] for p in pool if p["ecr_rank"] is not None},
              "injuries": {k: v for k, v in inj.items()}, "byes": byes, "ecr_meta": ecr_meta, "adp_rows": len(adp_rows),
              "curves": {k: v[:60] for k, v in curves.items()}, "report_text": format_report(report, 25),
              "ghosts": [g["name"] for g in ghosts.values()], "projection_source": source}
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(season))
    if verbose:
        print(f"[{y}] ECR snapshot {ecr_meta}; ADP rows {len(adp_rows)}; players with ECR {len(season['players'])}; "
              f"zero-point ghosts {len(ghosts)}: {', '.join(list(season['ghosts'])[:8])}")
        print(season["report_text"])
    return season


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=str, help="comma-separated, default from config")
    ap.add_argument("--force", action="store_true", help="rebuild season tables (downloads stay cached)")
    args = ap.parse_args()
    cfg = load_bt_config()
    years = [int(x) for x in args.years.split(",")] if args.years else cfg["years"]
    for y in years:
        if args.force:
            for f in (DATA / str(y)).glob("season_*.json"):
                f.unlink()
        s = build_season(y, cfg)
        top = sorted(s["players"], key=lambda p: p["ecr_rank"])[:5]
        print(f"  top by ECR: " + ", ".join(f"{p['name']} {p['pos']} proj {p['espn_proj']} adp {p['adp']}" for p in top))
        print(f"  curves: " + ", ".join(f"{k}1={v[0]:.0f}/{k}12={v[11]:.0f}" for k, v in s["curves"].items() if len(v) > 12))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
