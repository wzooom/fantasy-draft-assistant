import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backtest.season import all_play, best_lineup, score_week, season_summary  # noqa: E402

SLOTS = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "RB/WR/TE": 1, "D/ST": 1, "K": 1, "BE": 7}


def P(i, pos, team="AAA", proj=100.0, key=None):
    return {"espn_id": i, "name": f"p{i}", "pos": pos, "team": team, "proj": proj, "nfl_key": key or f"k{i}"}


def test_best_lineup_fills_dedicated_then_flex():
    cands = [(P(1, "RB"), 20.0), (P(2, "RB"), 15.0), (P(3, "RB"), 12.0), (P(4, "WR"), 18.0), (P(5, "WR"), 5.0),
             (P(6, "TE"), 7.0), (P(7, "QB"), 25.0), (P(8, "K"), 9.0), (P(9, "DST"), 6.0), (P(10, "WR"), 11.0)]
    total, rows = best_lineup(cands, SLOTS)
    by_slot = {}
    for slot, p, v in rows:
        by_slot.setdefault(slot, []).append(p["espn_id"] if p else None)
    assert by_slot["RB"] == [1, 2] and by_slot["WR"] == [4, 10] and by_slot["RB/WR/TE"] == [3]
    assert by_slot["QB"] == [7] and by_slot["K"] == [8] and by_slot["D/ST"] == [9] and by_slot["TE"] == [6]
    assert total == 20 + 15 + 18 + 11 + 12 + 7 + 25 + 9 + 6
    total2, rows2 = best_lineup(cands[:3], SLOTS)
    assert total2 == 20 + 15 + 12 and sum(1 for _, p, _ in rows2 if p is None) == 6


def test_score_week_realistic_skips_bye_and_out():
    roster = [P(1, "QB", "DET", proj=300), P(2, "QB", "KC", proj=250), P(3, "RB", "SF", proj=200), P(4, "RB", "NYJ", proj=180),
              P(5, "RB", "MIA", proj=150), P(6, "WR", "CIN", proj=220), P(7, "WR", "PHI", proj=210), P(8, "TE", "LV", proj=120),
              P(9, "K", "DAL", proj=140), P(10, "DST", "HOU", proj=110)]
    weekly = {f"k{i}": {"5": 10.0 * i} for i in range(1, 11)}
    weekly["k1"] = {}                     # QB1 has no stat line in week 5: did not play
    season = {"weekly": weekly, "injuries": {"k3": {"5": "Out"}}, "byes": {"NYJ": 5}}
    w = score_week(roster, 5, season, SLOTS)
    real = {slot: (p["espn_id"] if p else None) for slot, p, _ in w["realistic_rows"]}
    assert real["QB"] == 2                 # QB1 did not play -> QB2 starts
    assert 3 not in real.values() and 4 not in real.values()   # Out and bye are benched
    assert w["realistic"] == 20 + 50 + 60 + 70 + 80 + 90 + 100  # QB2, RB5, WR6, WR7, TE8, K9, DST10 (RB slot 2 empty, flex empty)
    assert w["empty_slots"] == 2
    assert w["optimal"] >= w["realistic"]


def test_season_summary_and_all_play():
    roster = [P(1, "QB"), P(2, "RB"), P(3, "RB"), P(4, "WR"), P(5, "WR"), P(6, "TE"), P(7, "K"), P(8, "DST")]
    weekly = {f"k{i}": {str(w): float(i) for w in range(1, 18)} for i in range(1, 9)}
    season = {"weekly": weekly, "injuries": {}, "byes": {}}
    s = season_summary(roster, season, SLOTS, (1, 17))
    assert s["optimal_total"] == 36 * 17 and s["optimal_1_14"] == 36 * 14
    assert s["empty_slot_weeks"] == 17  # flex is always empty with only 8 players
    ap = all_play({1: {w: 10.0 for w in range(1, 4)}, 2: {w: 5.0 for w in range(1, 4)}, 3: {w: 12.0 for w in range(1, 4)}}, me=1)
    assert ap["wins"] == 3 and ap["losses"] == 3 and ap["pct"] == 0.5 and ap["rank"] == 2
