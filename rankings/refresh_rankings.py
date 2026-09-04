"""Refresh both rankings files. Run Sunday morning before the draft.

  python refresh_rankings.py --format ppr --teams 12
  format: ppr | half-ppr | standard    teams: 8 | 10 | 12 | 14

Sources (both free for personal use):
  - FantasyFootballCalculator ADP API (attribution requested by FFC)
  - DynastyProcess mirror of FantasyPros Expert Consensus Rankings
"""
import argparse, csv, json, sys, urllib.request

FFC = "https://fantasyfootballcalculator.com/api/v1/adp/{fmt}?teams={teams}&year=2026&position=all"
DP  = "https://raw.githubusercontent.com/dynastyprocess/data/master/files/db_fpecr_latest.csv"
UA  = {"User-Agent": "Mozilla/5.0 (personal draft tool)"}

def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read()

def refresh_adp(fmt, teams):
    d = json.loads(get(FFC.format(fmt=fmt, teams=teams)))
    out = f"ffc_adp_{fmt}_{teams}team.csv"
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["adp_rank","player","pos","team","bye","adp","adp_sd","high","low","times_drafted"])
        for i, p in enumerate(d["players"], 1):
            w.writerow([i, p["name"], p["position"], p["team"], p.get("bye"), p["adp"],
                        p.get("stdev"), p.get("high"), p.get("low"), p.get("times_drafted")])
    print(f"ADP: {len(d['players'])} players -> {out}  (drafts {d['meta'].get('start_date')} to {d['meta'].get('end_date')})")

def refresh_ecr():
    rows = list(csv.DictReader(get(DP).decode().splitlines()))
    keep = {"redraft-overall":"OVERALL_PPR","redraft-qb":"QB","redraft-rb":"RB","redraft-wr":"WR",
            "redraft-te":"TE","redraft-k":"K","redraft-dst":"DST"}
    out = "fantasypros_ecr_redraft_ppr.csv"
    n = 0
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ranking_type","player","pos","team","bye","ecr_rank","sd","best","worst","fantasypros_id","scrape_date"])
        for r in rows:
            if r["page_type"] in keep:
                w.writerow([keep[r["page_type"]], r["player"], r["pos"], r["team"], r["bye"], r["ecr"],
                            r["sd"], r["best"], r["worst"], r["id"], r["scrape_date"]]); n += 1
    dates = {r["scrape_date"] for r in rows}
    print(f"ECR: {n} rows -> {out}  (FantasyPros scrape date: {', '.join(sorted(dates))})")
    if len(dates) == 1 and max(dates) < "2026-09-01":
        print("  WARNING: ECR mirror is stale; consider exporting fresh rankings from fantasypros.com by hand.")

if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("--format", default="ppr"); a.add_argument("--teams", default="12")
    args = a.parse_args()
    for fn, argv in ((refresh_adp, (args.format, args.teams)), (refresh_ecr, ())):
        try: fn(*argv)
        except Exception as e: print(f"{fn.__name__} failed: {e}", file=sys.stderr)
