"""Console summary + plain HTML dashboard from backtest/results/<label>/summary.json.

  python backtest/report.py [--label dropoff]            one label -> results/<label>/dashboard.html
  python backtest/report.py --compare vor dropoff         A/B two labels -> results/compare_vor_dropoff.html
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backtest.data import HERE, load_bt_config  # noqa: E402

RESULTS = HERE / "results"
POSITIONS = ["QB", "RB", "WR", "TE", "K", "DST"]
METRICS = [  # (key, label, higher_is_better)
    ("optimal_total", "Season pts (optimal lineups, wk 1-17)", True),
    ("realistic_total", "Season pts (realistic lineups)", True),
    ("optimal_1_14", "Pts wk 1-14 (optimal)", True),
    ("allplay_pct_opt", "All-play win % (optimal)", True),
    ("rank_opt", "Rank in league (1=best)", False),
    ("league_median_opt", "League median team pts", None),
    ("starters_filled_pct", "Starters filled after draft %", True),
    ("empty_slots_total", "Empty starter slots over season", False),
    ("bye_conflict_weeks", "Weeks with 3+ rostered players on bye", False),
    ("proj_top8", "Top-8 picks: projected pts", None),
    ("actual_top8", "Top-8 picks: actual pts", True),
    ("busts_top8", "Top-8 busts (<60% of proj)", False),
    ("games_missed_top6", "Games missed by top-6 picks", False),
    ("ghosts_drafted", "Picks who never played", False),
    ("regret_same_pos_top8", "Regret top-8 (best same-pos left - mine)", False),
    ("regret_same_pos_total", "Regret all picks", False),
    ("adp_value", "ADP value captured (sum adp - pick)", True),
    ("actual_rounds_1_3", "Actual pts from rounds 1-3", True),
    ("actual_rounds_4_8", "Actual pts from rounds 4-8", True),
    ("actual_rounds_9_plus", "Actual pts from rounds 9+", True),
    ("first_kdst_round", "First K/DST round", None),
]


def print_index(n: int = 40) -> None:
    path = RESULTS / "index.csv"
    if not path.exists():
        print("no runs yet (results/index.csv missing)")
        return
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    rows.sort(key=lambda r: -float(r["delta_opt"] or -1e9))
    print(f"{'label':<14}{'ecr_w':>6}{'anchor':<34}{'d_opt':>7}{'d_real':>7}{'win%':>6}{'std':>6}{'minYr':>7}{'yrs+':>5}{'minSlot':>8}{'slots+':>7}  note")
    for r in rows[:n]:
        print(f"{r['label'][:13]:<14}{str(r['ecr_weight']):>6}{r['adp_anchor'][:33]:<34}{float(r['delta_opt']):>7.1f}{float(r['delta_real']):>7.1f}"
              f"{float(r['win_pct']):>6.1f}{str(r['delta_std']):>6}{str(r['min_year']):>7}{r['years_pos']:>5}{str(r['min_slot']):>8}{r['slots_pos']:>7}  {r['note'][:40]}")


def load_summary(label: str) -> dict:
    return json.loads((RESULTS / label / "summary.json").read_text())


def fmt(v) -> str:
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.1f}" if abs(v) >= 10 else f"{v:.2f}"
    return str(v)


def bar(a: float | None, b: float | None, higher_better) -> str:
    if a is None or b is None or higher_better is None:
        return ""
    d = a - b
    good = d > 0 if higher_better else d < 0
    if abs(d) < 1e-9:
        return "="
    return ("+" if d > 0 else "") + fmt(d) + (" ✓" if good else " ✗")


def table_block(title: str, blk: dict) -> str:
    rows = [f"<tr><th>metric</th><th>assistant</th><th>autopick</th><th>diff</th></tr>"]
    for key, label, hib in METRICS:
        a, b = blk["engine"].get(key), blk["autopick"].get(key)
        rows.append(f"<tr><td>{label}</td><td class=num>{fmt(a)}</td><td class=num>{fmt(b)}</td><td class=num>{bar(a, b, hib)}</td></tr>")
    for pos in POSITIONS:
        a, b = blk["engine"].get(f"pts_{pos}"), blk["autopick"].get(f"pts_{pos}")
        rows.append(f"<tr><td>Starter pts from {pos}</td><td class=num>{fmt(a)}</td><td class=num>{fmt(b)}</td><td class=num>{bar(a, b, True)}</td></tr>")
    for pos in POSITIONS:
        a, b = blk["engine"].get(f"n_{pos}"), blk["autopick"].get(f"n_{pos}")
        rows.append(f"<tr><td>Players drafted at {pos}</td><td class=num>{fmt(a)}</td><td class=num>{fmt(b)}</td><td class=num></td></tr>")
    cst = blk.get("consistency") or {}
    head = (f"<h3>{title}</h3><p>{blk['n_runs']} paired drafts · assistant beats autopick in <b>{fmt(blk['engine_beats_autopick_pct'])}%</b>"
            f" · mean delta optimal <b>{fmt(blk['delta_optimal_mean'])}</b> pts · realistic <b>{fmt(blk['delta_realistic_mean'])}</b> pts"
            + (f" · std {fmt(cst.get('delta_optimal_std'))} · worst year {fmt(cst.get('delta_min_year'))} ({cst.get('years_positive')} positive)"
               f" · worst slot {fmt(cst.get('delta_min_slot'))} ({cst.get('slots_positive')} positive)" if cst else "") + "</p>")
    return head + "<table>" + "".join(rows) + "</table>"


def split_table(title: str, blocks: dict, key: str) -> str:
    rows = [f"<tr><th>{key}</th><th>n</th><th>assistant pts</th><th>autopick pts</th><th>delta</th><th>wins %</th><th>all-play A</th><th>all-play B</th><th>rank A</th><th>rank B</th><th>regret8 A</th><th>regret8 B</th><th>busts8 A</th><th>busts8 B</th></tr>"]
    for k, b in blocks.items():
        e, a = b["engine"], b["autopick"]
        rows.append(f"<tr><td>{k}</td><td>{b['n_runs']}</td><td class=num>{fmt(e['optimal_total'])}</td><td class=num>{fmt(a['optimal_total'])}</td>"
                    f"<td class=num>{fmt(b['delta_optimal_mean'])}</td><td class=num>{fmt(b['engine_beats_autopick_pct'])}</td>"
                    f"<td class=num>{fmt(e['allplay_pct_opt'])}</td><td class=num>{fmt(a['allplay_pct_opt'])}</td><td class=num>{fmt(e['rank_opt'])}</td><td class=num>{fmt(a['rank_opt'])}</td>"
                    f"<td class=num>{fmt(e['regret_same_pos_top8'])}</td><td class=num>{fmt(a['regret_same_pos_top8'])}</td><td class=num>{fmt(e['busts_top8'])}</td><td class=num>{fmt(a['busts_top8'])}</td></tr>")
    return f"<h3>{title}</h3><table>" + "".join(rows) + "</table>"


def worst_picks(label: str, n: int = 25) -> str:
    path = RESULTS / label / "picks.csv"
    if not path.exists():
        return ""
    with open(path, newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["strategy"] == "engine"]
    rows.sort(key=lambda r: -float(r["regret_same_pos"] or 0))
    out = ["<tr><th>year</th><th>slot</th><th>rd</th><th>pick</th><th>player</th><th>pos</th><th>proj</th><th>actual</th><th>games</th><th>best same-pos left</th><th>pts</th><th>regret</th><th>reason</th><th>P(back)</th></tr>"]
    for r in rows[:n]:
        pa = f"{float(r['p_avail'])*100:.0f}%" if r.get("p_avail") else "-"
        out.append(f"<tr><td>{r['year']}</td><td>{r['slot']}</td><td>{r['round']}</td><td>{r['overall']}</td><td>{r['name']}</td><td>{r['pos']}</td>"
                   f"<td class=num>{fmt(float(r['proj']))}</td><td class=num>{fmt(float(r['actual']))}</td><td class=num>{r['games']}</td>"
                   f"<td>{r['best_same_pos']}</td><td class=num>{fmt(float(r['best_same_pos_pts']))}</td><td class=num>{fmt(float(r['regret_same_pos']))}</td>"
                   f"<td>{r['reason']}</td><td class=num>{pa}</td></tr>")
    # reasons summary: mean regret by reason
    by_reason: dict[str, list[float]] = {}
    for r in rows:
        by_reason.setdefault(r["reason"] or "-", []).append(float(r["regret_same_pos"] or 0))
    rs = ["<tr><th>reason shown at pick time</th><th>picks</th><th>mean regret (same pos)</th><th>mean actual pts</th></tr>"]
    for reason, vals in sorted(by_reason.items(), key=lambda kv: -len(kv[1]))[:15]:
        acts = [float(r["actual"]) for r in rows if (r["reason"] or "-") == reason]
        rs.append(f"<tr><td>{reason}</td><td>{len(vals)}</td><td class=num>{fmt(sum(vals)/len(vals))}</td><td class=num>{fmt(sum(acts)/len(acts))}</td></tr>")
    return ("<h3>Assistant's 25 most-regretted picks (best same-position player still available did much better)</h3><table>" + "".join(out) + "</table>"
            "<h3>Regret by the reason the assistant gave</h3><table>" + "".join(rs) + "</table>")


def round_table(label: str) -> str:
    path = RESULTS / label / "picks.csv"
    if not path.exists():
        return ""
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    out = ["<tr><th>round</th><th>assistant: mean actual</th><th>autopick: mean actual</th><th>assistant: mean regret</th><th>autopick: mean regret</th><th>assistant positions</th><th>autopick positions</th></tr>"]
    for rd in range(1, 17):
        e = [r for r in rows if r["strategy"] == "engine" and int(r["round"]) == rd]
        a = [r for r in rows if r["strategy"] == "autopick" and int(r["round"]) == rd]
        if not e and not a:
            continue

        def m(rs, k):
            return fmt(sum(float(r[k]) for r in rs) / len(rs)) if rs else "-"

        def posmix(rs):
            c: dict[str, int] = {}
            for r in rs:
                c[r["pos"]] = c.get(r["pos"], 0) + 1
            return " ".join(f"{p}{n}" for p, n in sorted(c.items(), key=lambda kv: -kv[1]))
        out.append(f"<tr><td>{rd}</td><td class=num>{m(e, 'actual')}</td><td class=num>{m(a, 'actual')}</td><td class=num>{m(e, 'regret_same_pos')}</td><td class=num>{m(a, 'regret_same_pos')}</td><td>{posmix(e)}</td><td>{posmix(a)}</td></tr>")
    return "<h3>By round: what each strategy drafted and what it was worth</h3><table>" + "".join(out) + "</table>"


def page(title: str, body: str) -> str:
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title}</title>
<style>body{{font-family:monospace;font-size:14px;margin:12px}} table{{border-collapse:collapse;margin-bottom:14px}}
th,td{{border:1px solid #999;padding:2px 6px;text-align:left;white-space:nowrap}} td.num{{text-align:right}} h3{{margin:10px 0 4px}}</style>
</head><body><h2>{title}</h2>{body}</body></html>"""


def render_label(label: str) -> Path:
    s = load_summary(label)
    o = s["overall"]
    notes = ("<p><b>How to read.</b> Each draft is run twice from the same slot with the same opponents (emulated ESPN autopick, "
             "ADP-driven): once taking the assistant's #1 recommendation every turn, once autopicking. Rosters are then scored with "
             "the points players actually scored that season. <i>Optimal</i> lineups use hindsight each week; <i>realistic</i> lineups "
             "start players by preseason projection, skipping byes and players listed Out/Doubtful or who did not play. "
             "Preseason projections are a proxy (ECR positional rank mapped onto the previous two seasons' points-by-rank curve), "
             "identical for both strategies.</p>")
    cfg = s.get("backtest_config", {})
    ec = s.get("engine_config", {})
    meta = (f"<p>label <b>{label}</b> · years {s['years']} · {s['teams']} teams · slots {s['slots']} · seeds {s['seeds']} · weeks {s['weeks']}"
            f" · value_model <b>{ec.get('value_model', 'vor')}</b> · ecr_weight <b>{ec.get('ecr_weight', 0)}</b> · adp_anchor <b>{ec.get('adp_anchor')}</b>"
            f" · projection source <b>{s.get('projection_source', 'ecr')}</b> · overrides {s.get('overrides')} · {s.get('note', '')}"
            f" · lineup slots {cfg.get('lineup_slots')}</p>")
    body = meta + notes + table_block("Overall", o) + split_table("By season", s["by_year"], "year") + split_table("By draft slot", s["by_slot"], "slot")
    body += round_table(label) + worst_picks(label)
    out = RESULTS / label / "dashboard.html"
    out.write_text(page(f"Draft assistant backtest — {label}", body))
    return out


def render_compare(labels: list[str]) -> Path:
    sums = {lb: load_summary(lb) for lb in labels}
    rows = ["<tr><th>metric</th>" + "".join(f"<th>{lb} assistant</th>" for lb in labels) + "<th>autopick (ref)</th></tr>"]
    ref = sums[labels[0]]["overall"]["autopick"]
    for key, label, hib in METRICS:
        rows.append(f"<tr><td>{label}</td>" + "".join(f"<td class=num>{fmt(sums[lb]['overall']['engine'].get(key))}</td>" for lb in labels)
                    + f"<td class=num>{fmt(ref.get(key))}</td></tr>")
    rows.append("<tr><td>assistant beats autopick %</td>" + "".join(f"<td class=num>{fmt(sums[lb]['overall']['engine_beats_autopick_pct'])}</td>" for lb in labels) + "<td></td></tr>")
    rows.append("<tr><td>mean delta vs autopick (optimal)</td>" + "".join(f"<td class=num>{fmt(sums[lb]['overall']['delta_optimal_mean'])}</td>" for lb in labels) + "<td></td></tr>")
    for ck, cl in (("delta_optimal_std", "delta std across pairs"), ("delta_min_year", "worst season delta"), ("years_positive", "seasons positive"),
                   ("delta_min_slot", "worst slot delta"), ("slots_positive", "slots positive")):
        rows.append(f"<tr><td>{cl}</td>" + "".join(f"<td class=num>{fmt((sums[lb]['overall'].get('consistency') or {}).get(ck))}</td>" for lb in labels) + "<td></td></tr>")
    rows.insert(1, "<tr><td>settings</td>" + "".join(f"<td>ecr_w {sums[lb]['engine_config'].get('ecr_weight', 0)} · anchor {sums[lb]['engine_config'].get('adp_anchor')} · {sums[lb]['engine_config'].get('value_model')}</td>" for lb in labels) + "<td></td></tr>")
    by_year = ["<tr><th>year</th>" + "".join(f"<th>{lb} delta</th>" for lb in labels) + "</tr>"]
    for y in sums[labels[0]]["by_year"]:
        by_year.append(f"<tr><td>{y}</td>" + "".join(f"<td class=num>{fmt(sums[lb]['by_year'].get(y, {}).get('delta_optimal_mean'))}</td>" for lb in labels) + "</tr>")
    body = "<table>" + "".join(rows) + "</table><h3>Delta vs autopick by year</h3><table>" + "".join(by_year) + "</table>"
    out = RESULTS / ("compare_" + "_".join(labels) + ".html")
    out.write_text(page("Backtest A/B: " + " vs ".join(labels), body))
    return out


def console(label: str) -> None:
    s = load_summary(label)
    o = s["overall"]
    print(f"== {label}: {o['n_runs']} paired drafts, years {s['years']}, slots {len(s['slots'])}, seeds {s['seeds']}")
    print(f"   {'metric':<46}{'assistant':>11}{'autopick':>11}{'diff':>12}")
    for key, lab, hib in METRICS:
        a, b = o["engine"].get(key), o["autopick"].get(key)
        print(f"   {lab[:45]:<46}{fmt(a):>11}{fmt(b):>11}{bar(a, b, hib):>12}")
    print("   by year (delta optimal): " + ", ".join(f"{y}: {fmt(b['delta_optimal_mean'])}" for y, b in s["by_year"].items()))
    cst = o.get("consistency") or {}
    print(f"   consistency: std {fmt(cst.get('delta_optimal_std'))}, worst year {fmt(cst.get('delta_min_year'))} ({cst.get('years_positive')} positive), "
          f"worst slot {fmt(cst.get('delta_min_slot'))} ({cst.get('slots_positive')} positive)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", type=str)
    ap.add_argument("--compare", nargs="+")
    ap.add_argument("--index", action="store_true", help="print results/index.csv (all runs), best first")
    args = ap.parse_args()
    if args.index:
        print_index()
        return 0
    if args.compare:
        out = render_compare(args.compare)
        for lb in args.compare:
            console(lb)
        print("compare page:", out)
        return 0
    label = args.label or load_bt_config().get("label", "run")
    console(label)
    print("dashboard:", render_label(label))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
