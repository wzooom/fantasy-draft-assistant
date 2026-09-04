import pytest

from draft_state import ReplayPickSource, build_state, parse_picks_log
from fixtures.fixture import CFG, ORDER, SLOTS, make_picks, make_players
from scoring import (
    blend_ecr,
    bye_penalty,
    dedicated_starters,
    expected_best_at_horizon,
    impute_projections,
    need_multiplier,
    rank_candidates,
    replacement_baselines,
    roster_needs,
    starters_by_pos,
    survival_prob,
    vor,
)


@pytest.fixture
def players():
    ps = make_players()
    impute_projections(ps)
    return ps


def test_starters_and_baselines(players):
    st = starters_by_pos(SLOTS, CFG)
    assert st["RB"] == pytest.approx(2.45) and st["WR"] == pytest.approx(2.45)
    assert st["TE"] == pytest.approx(1.1) and st["QB"] == 1 and st["DST"] == 1 and st["K"] == 1
    base = replacement_baselines(players, SLOTS, 12, CFG)
    # RB: round(12*2.45)=29 starters -> baseline is the 30th RB: 330 - 3.5*29
    assert base["RB"] == pytest.approx(330 - 3.5 * 29)
    assert base["QB"] == pytest.approx(380 - 6 * 12)
    rb1 = next(p for p in players if p["name"] == "RB Player1")
    assert vor(rb1, base) == pytest.approx(3.5 * 29, abs=0.1)


def test_impute_uses_ecr_neighbours():
    ps = make_players()
    target = next(p for p in ps if p["name"] == "WR Player10")
    target["espn_proj"] = None
    impute_projections(ps)
    assert target["proj_imputed"] and abs(target["proj"] - (320 - 2.8 * 9)) < 3.0


def test_survival_prob_shape():
    assert survival_prob(30, 5, current_pick=10, my_next_pick=10) == 1.0
    p22 = survival_prob(30, 5, 10, 22)
    p34 = survival_prob(30, 5, 10, 34)
    assert 0.9 < p22 < 1.0 and p34 < 0.3 and p34 < p22
    assert survival_prob(5, 3, 30, 42) < 0.01          # value faller: model says he is gone
    assert survival_prob(None, 5, 10, 22) is None
    assert survival_prob(30, 5, 10, None) is None


def test_need_multiplier_transitions():
    ded = dedicated_starters(SLOTS)
    felig = {"RB", "WR", "TE"}
    m, r = need_multiplier("RB", {"RB": 0}, ded, 1, felig, 3, CFG, scarcity=0.0)
    assert m == 1.0 and "starter open" in r
    m, r = need_multiplier("RB", {"RB": 0}, ded, 1, felig, 3, CFG, scarcity=0.3)
    assert m == pytest.approx(1.3) and "scarcity" in r
    m, r = need_multiplier("RB", {"RB": 2}, ded, 1, felig, 3, CFG)
    assert m == pytest.approx(0.9) and r == "flex open"
    m, r = need_multiplier("RB", {"RB": 3}, ded, 0, felig, 3, CFG)
    assert m == 0.8 and "depth" in r
    m, r = need_multiplier("RB", {"RB": 5}, ded, 0, felig, 3, CFG)
    assert m == 0.4 and "full" in r
    m, r = need_multiplier("K", {"K": 0}, ded, 0, felig, 3, CFG)
    assert m == 0.05 and "too early" in r
    m, r = need_multiplier("K", {"K": 0}, ded, 0, felig, 14, CFG)
    assert m == 1.0


def test_bye_penalty_same_position_only():
    ded = dedicated_starters(SLOTS)
    roster = [{"pos": "WR", "bye": 9}, {"pos": "WR", "bye": 9}, {"pos": "RB", "bye": 9}]
    pen, reason = bye_penalty({"pos": "WR", "bye": 9, "proj": 200.0}, roster, ded, CFG)
    assert pen == pytest.approx(2 * 0.05 * 200) and reason == "3rd WR on Wk 9 bye"
    pen, _ = bye_penalty({"pos": "TE", "bye": 9, "proj": 200.0}, roster, ded, CFG)
    assert pen == 0.0
    pen, _ = bye_penalty({"pos": "WR", "bye": 6, "proj": 200.0}, roster, ded, CFG)
    assert pen == 0.0


def test_rank_candidates_end_to_end(players):
    base = replacement_baselines(players, SLOTS, 12, CFG)
    picks = make_picks(players, 30)
    st = build_state(picks, ORDER, my_team_id=5, team_count=12, rounds=16)
    assert st.current_pick == 31 and st.my_next_pick == 44 and st.horizon_pick == 44
    by_id = {p["espn_id"]: p for p in players}
    roster = [by_id[p.player_id] for p in st.my_picks]
    assert [r["pos"] for r in roster]  # I have 2 players (picks 5 and 20)

    out = rank_candidates(players, st.drafted_ids, roster, SLOTS, base, st.current_pick, st.horizon_pick,
                          st.current_round, CFG)
    overall = out["overall"]
    assert len(overall) == 40 and all(c["espn_id"] not in st.drafted_ids for c in overall)
    assert all(len(v) <= 5 for v in out["by_pos"].values()) and len(out["by_pos"]["RB"]) == 5
    assert overall == sorted(overall, key=lambda c: -c["score"])
    for c in overall:
        assert 0.0 <= c["p_avail"] <= 1.0 and c["reason"] and "vor" in c
    # nobody in the top 40 at pick 31 should be a kicker or defense
    assert not any(c["pos"] in ("K", "DST") for c in overall)
    # the best available by ADP should be a low-survival TAKE NOW candidate
    best_adp = min(overall, key=lambda c: c["adp"])
    assert best_adp["p_avail"] < 0.4 and best_adp["flag"] == "TAKE NOW"
    assert any(c["flag"] == "SAFE" for c in overall)


def test_rank_candidates_on_the_clock_uses_next_turn(players):
    base = replacement_baselines(players, SLOTS, 12, CFG)
    picks = make_picks(players, 4)
    st = build_state(picks, ORDER, my_team_id=5, team_count=12, rounds=16)
    assert st.picks_until_mine == 0 and st.horizon_pick == 20
    out = rank_candidates(players, st.drafted_ids, [], SLOTS, base, st.current_pick, st.horizon_pick, 1, CFG)
    assert any(c["flag"] == "TAKE NOW" for c in out["overall"])
    assert any(c["p_avail"] < 0.5 for c in out["overall"])


def test_rank_candidates_no_horizon_means_no_odds(players):
    base = replacement_baselines(players, SLOTS, 12, CFG)
    out = rank_candidates(players, set(), [], SLOTS, base, 1, None, 1, CFG)
    assert all(c["p_avail"] is None and c["flag"] == "" for c in out["overall"])


def test_replay_source_and_log_parsing(players):
    picks = make_picks(players, 5)
    lines = [__import__("json").dumps(p.to_dict()) for p in picks] + ["", "not json"]
    parsed = parse_picks_log(lines)
    assert [p.overall for p in parsed] == [1, 2, 3, 4, 5]
    clock = {"t": 1000.0}
    src = ReplayPickSource(parsed, speed=10.0, default_gap_s=60.0, now_fn=lambda: clock["t"])
    assert src.get_picks() == parsed[:1]           # first pick immediately
    clock["t"] += 6.0                                # 60 s / speed 10 = 6 s per pick
    assert len(src.get_picks()) == 2
    clock["t"] += 100.0
    assert len(src.get_picks()) == 5


def test_pos_weight_scales_score(players):
    base = replacement_baselines(players, SLOTS, 12, CFG)
    plain = rank_candidates(players, set(), [], SLOTS, base, 1, 24, 1, CFG)
    weighted = rank_candidates(players, set(), [], SLOTS, base, 1, 24, 1, CFG | {"pos_weight": {"QB": 0.5}})
    qb_plain = next(c for c in plain["overall"] if c["pos"] == "QB")
    qb_w = next(c for c in weighted["by_pos"]["QB"] if c["espn_id"] == qb_plain["espn_id"])
    assert qb_w["score"] == pytest.approx(qb_plain["score"] * 0.5, abs=0.1)
    rb_plain = next(c for c in plain["overall"] if c["pos"] == "RB")
    rb_w = next(c for c in weighted["overall"] if c["espn_id"] == rb_plain["espn_id"])
    assert rb_w["score"] == rb_plain["score"]


def _roster(players, spec):
    """spec: {'WR': 6, ...} -> that many fixture players per position (the best ones)."""
    out = []
    for pos, n in spec.items():
        out += [p for p in players if p["pos"] == pos][:n]
    return out


def test_roster_needs_spare():
    ded = dedicated_starters(SLOTS)
    n = roster_needs({"QB": 1, "RB": 3, "WR": 2, "TE": 1, "K": 0, "DST": 0}, ded, SLOTS, remaining_picks=5)
    assert n["open"] == {"QB": 0, "RB": 0, "WR": 0, "TE": 0, "K": 1, "DST": 1}
    assert n["flex_open"] == 0 and n["open_total"] == 2 and n["spare"] == 3
    assert roster_needs({p: 0 for p in ded}, ded, SLOTS, None)["spare"] is None


def test_must_fill_forces_open_starters(players):
    base = replacement_baselines(players, SLOTS, 12, CFG)
    roster = _roster(players, {"QB": 1, "RB": 4, "WR": 6, "TE": 1})  # 12 players, K/DST empty, 2 picks left
    drafted = {p["espn_id"] for p in roster}
    out = rank_candidates(players, drafted, roster, SLOTS, base, 170, 190, 15, CFG, remaining_picks=2)
    assert out["needs"]["spare"] == 0
    assert {out["overall"][0]["pos"], out["overall"][1]["pos"]} == {"K", "DST"}
    wr = out["by_pos"]["WR"][0]
    assert wr["reason"] == "blocked: fill starters first" and wr["blocked"] and wr["score"] < -1e5
    assert "too early" not in out["by_pos"]["K"][0]["reason"]


def test_urgency_boost_when_spare_is_small(players):
    base = replacement_baselines(players, SLOTS, 12, CFG)
    roster = _roster(players, {"QB": 1, "RB": 4, "WR": 6, "K": 1, "DST": 1})  # only TE open, 2 picks left -> spare 1
    drafted = {p["espn_id"] for p in roster}
    out = rank_candidates(players, drafted, roster, SLOTS, base, 170, 190, 15, CFG, remaining_picks=2)
    te = out["by_pos"]["TE"][0]
    assert out["needs"]["spare"] == 1
    # urgency multiplies the (1 + scarcity) starter multiplier
    assert te["reason"] == "TE starter needed"
    assert te["mult"] == pytest.approx((1 + out["scarcity"]["TE"]) * 1.25, abs=0.01)
    assert out["overall"][0]["pos"] == "TE"


def test_position_limit_excludes_position(players):
    base = replacement_baselines(players, SLOTS, 12, CFG)
    roster = _roster(players, {"WR": 8})
    drafted = {p["espn_id"] for p in roster}
    out = rank_candidates(players, drafted, roster, SLOTS, base, 100, 120, 9, CFG, remaining_picks=8,
                          position_limits={"WR": 8, "TE": 3})
    assert out["needs"]["at_limit"] == ["WR"]
    assert out["by_pos"]["WR"] == [] and not any(c["pos"] == "WR" for c in out["overall"])


def test_kdst_timing_depends_on_spare():
    ded = dedicated_starters(SLOTS)
    counts = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "K": 0, "DST": 0}
    m, r = need_multiplier("K", counts, ded, 0, {"RB", "WR", "TE"}, 6, CFG, spare=8)
    assert m == 0.05 and "too early" in r
    m, r = need_multiplier("K", counts, ded, 0, {"RB", "WR", "TE"}, 6, CFG, spare=2)
    assert m == pytest.approx(1.25) and r == "K starter needed"
    m, r = need_multiplier("K", counts, ded, 0, {"RB", "WR", "TE"}, 6, CFG, spare=None)
    assert m == 0.05


def test_expected_best_at_horizon_math():
    ps = [{"proj": 100.0, "p_avail": 0.0}, {"proj": 90.0, "p_avail": 0.5}, {"proj": 80.0, "p_avail": 1.0}]
    # best is surely gone; 50% the 90 survives, else the 80
    assert expected_best_at_horizon(ps) == pytest.approx(0.5 * 90 + 0.5 * 80)
    assert expected_best_at_horizon([{"proj": 50.0, "p_avail": None}]) == 50.0
    assert expected_best_at_horizon([]) == 0.0


def test_dropoff_model_keeps_open_starter_ahead_of_bench(players):
    """Realistic mid-draft board: everything with ADP under 80 is gone plus 40 WRs in total, my WR slots
    are empty. Every remaining WR is below the static baseline, so VOR buries them; the drop-off model
    must keep the best WR near the top with a positive value."""
    base = replacement_baselines(players, SLOTS, 12, CFG)
    roster = _roster(players, {"QB": 1, "RB": 3, "TE": 2})
    top_wr = [p for p in players if p["pos"] == "WR"][:40]
    gone = {p["espn_id"] for p in players if p["adp"] < 80} | {p["espn_id"] for p in top_wr}
    drafted = gone | {p["espn_id"] for p in roster}
    args = (players, drafted, roster, SLOTS, base, 80, 104, 7)
    vor_out = rank_candidates(*args, CFG | {"value_model": "vor"}, remaining_picks=10)
    drop_out = rank_candidates(*args, CFG | {"value_model": "dropoff"}, remaining_picks=10)
    assert vor_out["by_pos"]["WR"][0]["vor"] < 0                  # the board really is drained
    vor_rank = next((i for i, c in enumerate(vor_out["overall"]) if c["pos"] == "WR"), 999)  # buried or absent
    drop_rank = next(i for i, c in enumerate(drop_out["overall"]) if c["pos"] == "WR")
    assert drop_rank < vor_rank and drop_rank <= 4                 # the fix: WR back near the top
    assert drop_out["overall"][drop_rank]["value"] > 0
    assert drop_out["value_model"] == "dropoff" and drop_out["dropoff"]["WR"] >= 0
    assert all("value" in c for c in drop_out["overall"])


def test_dropoff_model_falls_back_to_vor_without_horizon(players):
    base = replacement_baselines(players, SLOTS, 12, CFG)
    out = rank_candidates(players, set(), [], SLOTS, base, 192, None, 16, CFG | {"value_model": "dropoff"}, remaining_picks=1)
    assert out["value_model"] == "vor"
    assert all(c["value"] == c["vor"] for c in out["overall"])


def test_ecr_blend_math():
    ps = make_players()
    star = next(p for p in ps if p["name"] == "WR Player10")   # proj 320 - 2.8*9 = 294.8, ECR says WR1
    star["ecr_rank"] = 0.5
    impute_projections(ps, {"ecr_weight": 0.0})
    assert star["proj"] == pytest.approx(294.8) and star["proj_ecr"] == pytest.approx(320.0)
    impute_projections(ps, {"ecr_weight": 1.0})
    assert star["proj"] == pytest.approx(320.0)
    wr1 = next(p for p in ps if p["name"] == "WR Player1")     # pushed to ECR WR2 -> 2nd best projection
    assert wr1["proj"] == pytest.approx(317.2)
    impute_projections(ps, {"ecr_weight": 0.3})
    assert star["proj"] == pytest.approx(0.7 * 294.8 + 0.3 * 320.0, abs=0.1)
    ghost = next(p for p in ps if p["name"] == "WR Player50")
    ghost["ecr_rank"] = None
    ghost["ecr_pos_rank"] = None
    blend_ecr(ps, 1.0)
    n_ranked = sum(1 for p in ps if p["pos"] == "WR" and p["ecr_rank"] is not None)
    assert ghost["ecr_pos_rank_eff"] == n_ranked + 1 and ghost["proj"] < 320 - 2.8 * 40


def test_adp_anchor_discounts_early_reaches():
    """Plant two players the projections love but the market does not (ADP far later than the pick):
    the anchor must discount them by strength * reach/window in round 1 and not at all after round 3."""
    ps = make_players()
    # (a reach the market is *certain* to leave until my next turn has zero drop-off value by design, so the
    # planted reaches carry enough ADP spread that some of their value is at risk before pick 22)
    far = next(p for p in ps if p["name"] == "WR Player30")
    far["espn_proj"], far["adp"], far["adp_sd"] = 345.0, 27.0, 15.0    # projected WR1, market says pick 27 +/- 15
    near = next(p for p in ps if p["name"] == "WR Player31")
    near["espn_proj"], near["adp"] = 335.0, 15.0                        # projected WR2, market says pick 15
    impute_projections(ps, CFG)
    base = replacement_baselines(ps, SLOTS, 12, CFG)
    plain_cfg = CFG | {"value_model": "dropoff"}
    anchor_cfg = plain_cfg | {"adp_anchor": {"rounds": 3, "strength": 0.5, "window": 24}}
    plain = rank_candidates(ps, set(), [], SLOTS, base, 3, 22, 1, plain_cfg)
    anch = rank_candidates(ps, set(), [], SLOTS, base, 3, 22, 1, anchor_cfg)
    pf = next(c for c in plain["by_pos"]["WR"] if c["espn_id"] == far["espn_id"])
    af = next(c for c in anch["by_pos"]["WR"] if c["espn_id"] == far["espn_id"])
    an = next(c for c in anch["by_pos"]["WR"] if c["espn_id"] == near["espn_id"])
    assert pf["value"] > 0
    assert af["anchor_discount"] == pytest.approx(0.5) and af["reason"].startswith("reach vs ADP 27")
    assert af["score"] == pytest.approx(pf["score"] * 0.5, abs=0.2)
    assert an["anchor_discount"] == pytest.approx(0.5 * 12 / 24, abs=0.01)
    late = rank_candidates(ps, set(), [], SLOTS, base, 40, 60, 4, anchor_cfg)
    assert all(c["anchor_discount"] == 0 for c in late["overall"])
    r2 = rank_candidates(ps, set(), [], SLOTS, base, 15, 34, 2, anchor_cfg)
    assert max(c["anchor_discount"] for c in r2["overall"] + r2["by_pos"]["WR"]) <= 0.5 * 2 / 3 + 1e-6


def test_must_fill_is_hard_even_with_negative_vor(players):
    """Last pick, TE slot open, every TE left is below replacement; a filled DST with positive VOR must NOT win."""
    base = replacement_baselines(players, SLOTS, 12, CFG)
    roster = _roster(players, {"QB": 1, "RB": 4, "WR": 6, "K": 1, "DST": 1})
    top_te = [p for p in players if p["pos"] == "TE"][:20]
    drafted = {p["espn_id"] for p in roster} | {p["espn_id"] for p in top_te}
    out = rank_candidates(players, drafted, roster, SLOTS, base, 192, None, 16, CFG | {"value_model": "dropoff"}, remaining_picks=1)
    assert out["needs"]["spare"] == 0
    assert out["overall"][0]["pos"] == "TE" and out["overall"][0]["vor"] < 0
    assert all(c["blocked"] for c in out["overall"] if c["pos"] != "TE")
    assert out["by_pos"]["DST"][0]["vor"] > 0 and out["by_pos"]["DST"][0]["blocked"]
