import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest  # noqa: E402

from backtest.points import average_curves, dst_points, kicker_points, points_for_rank  # noqa: E402


def test_kicker_points_espn_default():
    row = {"fg_made_0_19": 0, "fg_made_20_29": 1, "fg_made_30_39": 1, "fg_made_40_49": 1, "fg_made_50_59": 1,
           "fg_made_60_": 0, "fg_missed": 1, "pat_made": 3, "pat_missed": 1}
    assert kicker_points(row) == 3 + 3 + 4 + 5 - 1 + 3 - 1


def test_dst_points_tiers():
    stats = {"def_sacks": 3, "def_interceptions": 1, "fumble_recovery_opp": 1, "def_tds": 1, "def_safeties": 0,
             "def_punt_blocks": 0, "def_pat_blocks": 0, "def_fg_blocks": 1, "special_teams_tds": 0}
    # 3 + 2 + 2 + 6 + 2 = 15, plus PA 10 -> 3, plus YA 250 -> 2
    assert dst_points(stats, points_allowed=10, yards_allowed=250) == 20
    assert dst_points({}, 0, 50) == 5 + 5
    assert dst_points({}, 46, 560) == -5 - 7
    assert dst_points({}, 20, None) == 0


def test_rank_curve_interpolation():
    curve = average_curves([{"RB": [300, 250, 200]}, {"RB": [280, 230, 220, 100]}])
    assert curve["RB"] == [290, 240, 210]
    assert points_for_rank(curve["RB"], 1) == 290
    assert points_for_rank(curve["RB"], 1.5) == 265
    assert points_for_rank(curve["RB"], 3) == 210
    assert points_for_rank(curve["RB"], 5) == pytest.approx(210 * 0.97 ** 2)
    assert points_for_rank([], 3) == 0.0
