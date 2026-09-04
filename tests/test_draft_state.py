from draft_state import (
    Pick,
    horizon_pick,
    assign_slots,
    build_state,
    infer_draft_order,
    my_pick_numbers,
    pick_numbers_for_slot,
    rounds_from_slots,
    team_on_pick,
)

ORDER = list(range(101, 113))  # 12 teams, ids 101..112
SLOTS = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "RB/WR/TE": 1, "D/ST": 1, "K": 1, "BE": 7, "IR": 1}


def mk(overall, team_id, player_id=None, team_count=12):
    rnd = (overall - 1) // team_count + 1
    return Pick(overall=overall, round=rnd, round_pick=(overall - 1) % team_count + 1,
                team_id=team_id, player_id=player_id or overall * 10)


def test_rounds_exclude_ir():
    assert rounds_from_slots(SLOTS) == 16


def test_snake_turns():
    assert team_on_pick(ORDER, 1) == 101
    assert team_on_pick(ORDER, 12) == 112
    assert team_on_pick(ORDER, 13) == 112  # same team picks 12 and 13
    assert team_on_pick(ORDER, 24) == 101
    assert team_on_pick(ORDER, 25) == 101


def test_pick_numbers_for_slot():
    assert pick_numbers_for_slot(1, 12, 4) == [1, 24, 25, 48]
    assert pick_numbers_for_slot(5, 12, 4) == [5, 20, 29, 44]
    assert pick_numbers_for_slot(12, 12, 3) == [12, 13, 36]


def test_my_pick_numbers_from_order_and_fallback():
    assert my_pick_numbers(ORDER, 105, 3, 12) == [5, 20, 29]
    assert my_pick_numbers([], 105, 3, 12) == []
    assert my_pick_numbers([], 105, 3, 12, fallback_slot=5) == [5, 20, 29]


def test_infer_order_from_round_one():
    picks = [mk(i, ORDER[::-1][i - 1]) for i in range(1, 13)]
    assert infer_draft_order(picks, 12) == ORDER[::-1]
    assert infer_draft_order(picks[:11], 12) == []


def test_build_state_mid_draft():
    picks = [mk(i, team_on_pick(ORDER, i)) for i in range(1, 8)]  # 7 picks made
    st = build_state(picks, ORDER, my_team_id=105, team_count=12, rounds=16)
    assert st.current_pick == 8
    assert st.current_round == 1
    assert st.on_the_clock_team == 108
    assert st.my_next_pick == 20
    assert st.picks_until_mine == 12
    assert st.horizon_pick == 20 and st.picks_until_horizon == 12
    assert st.my_remaining_picks == 15
    assert st.drafted_ids == {i * 10 for i in range(1, 8)}
    assert [p.overall for p in st.my_picks] == [5]


def test_build_state_on_the_clock_and_dedupe():
    picks = [mk(i, team_on_pick(ORDER, i)) for i in range(1, 5)]
    picks += picks[:2]  # duplicate entries must not double count
    st = build_state(picks, ORDER, my_team_id=105, team_count=12, rounds=16)
    assert len(st.picks) == 4
    assert st.current_pick == 5 and st.picks_until_mine == 0
    assert st.horizon_pick == 20  # on the clock: the horizon is my NEXT turn


def test_horizon_skips_back_to_back_picks():
    mine = [1, 24, 25, 48, 49, 72]
    assert horizon_pick(mine, 1) == 24
    assert horizon_pick(mine, 24) == 48   # 25 is also mine: nobody picks in between
    assert horizon_pick(mine, 25) == 48
    assert horizon_pick(mine, 30) == 48
    assert horizon_pick(mine, 48) == 72
    assert horizon_pick(mine, 72) is None
    assert horizon_pick([], 5) is None


def test_build_state_complete_and_unknown_order():
    picks = [mk(i, team_on_pick(ORDER, i)) for i in range(1, 12 * 16 + 1)]
    st = build_state(picks, ORDER, my_team_id=105, team_count=12, rounds=16)
    assert st.complete and st.my_next_pick is None and st.on_the_clock_team is None
    st2 = build_state([], [], my_team_id=105, team_count=12, rounds=16)
    assert st2.my_pick_numbers == [] and st2.my_next_pick is None
    st3 = build_state([], [], my_team_id=105, team_count=12, rounds=16, fallback_slot=3)
    assert st3.my_next_pick == 3


def test_assign_slots_flex_and_bench():
    players = [{"pos": "RB", "n": 1}, {"pos": "RB", "n": 2}, {"pos": "RB", "n": 3},
               {"pos": "RB", "n": 4}, {"pos": "QB", "n": 5}, {"pos": "DST", "n": 6}]
    rows = assign_slots(players, SLOTS)
    by_label = {}
    for label, p in rows:
        by_label.setdefault(label, []).append(p["n"] if p else None)
    assert by_label["RB"] == [1, 2]
    assert by_label["FLEX"] == [3]
    assert by_label["BN"][0] == 4
    assert by_label["QB"] == [5]
    assert by_label["DST"] == [6]
    assert by_label["WR"] == [None, None]
    assert "IR" not in by_label
