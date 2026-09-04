"""Pure scoring functions: replacement baselines, VOR, need multiplier, bye penalty, survival odds.

No I/O, no network. Players are plain dicts (see players.py / espn_client.py for keys).
"""
from __future__ import annotations

import math
from collections import defaultdict

from draft_state import FLEX_ELIGIBILITY

POSITIONS = ["QB", "RB", "WR", "TE", "K", "DST"]
SUPERFLEX_SLOTS = {"OP", "SUPERFLEX"}


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _pos_of_slot(slot: str) -> str:
    return "DST" if slot == "D/ST" else slot


# ------------------------------------------------------------ roster structure


def dedicated_starters(lineup_slots: dict[str, int]) -> dict[str, int]:
    out = {p: 0 for p in POSITIONS}
    for slot, n in lineup_slots.items():
        p = _pos_of_slot(slot)
        if p in out:
            out[p] += int(n)
    return out


def flex_slot_count(lineup_slots: dict[str, int]) -> int:
    return sum(int(n) for s, n in lineup_slots.items() if s in FLEX_ELIGIBILITY)


def flex_eligible_positions(lineup_slots: dict[str, int]) -> set[str]:
    out: set[str] = set()
    for s in lineup_slots:
        if s in FLEX_ELIGIBILITY:
            out |= FLEX_ELIGIBILITY[s]
    return out


def starters_by_pos(lineup_slots: dict[str, int], cfg: dict) -> dict[str, float]:
    """Dedicated starters plus each position's share of flex slots (fractional)."""
    out = {p: float(n) for p, n in dedicated_starters(lineup_slots).items()}
    for slot, n in lineup_slots.items():
        if slot not in FLEX_ELIGIBILITY:
            continue
        elig = FLEX_ELIGIBILITY[slot]
        share = cfg.get("superflex_share" if slot in SUPERFLEX_SLOTS else "flex_share", {}) or {}
        tot = sum(share.get(p, 0.0) for p in elig)
        for p in elig:
            out[p] += n * ((share.get(p, 0.0) / tot) if tot > 0 else 1.0 / len(elig))
    return out


# ------------------------------------------------------------ projections / VOR


def _points_at_rank(curve: list[float], rank: float) -> float:
    """Linear interpolation on a best-first points list; decays 3%/rank past the end."""
    if not curve:
        return 0.0
    if rank <= 1:
        return curve[0]
    if rank >= len(curve):
        return max(0.0, curve[-1] * (0.97 ** (rank - len(curve))))
    lo = int(rank)
    frac = rank - lo
    return curve[lo - 1] * (1 - frac) + curve[lo] * frac


def blend_ecr(players: list[dict], weight: float) -> None:
    """Convert ECR to points (rank r at a position -> the r-th best projection at that position) and
    blend: proj = (1 - w) * proj_espn + w * proj_ecr. Always sets proj_ecr; changes proj only if w > 0.
    Players without any ECR are treated as ranked just past the last ECR-ranked player at their position."""
    w = max(0.0, min(1.0, float(weight or 0.0)))
    by_pos: dict[str, list[dict]] = defaultdict(list)
    for p in players:
        by_pos[p["pos"]].append(p)
    for pos, ps in by_pos.items():
        curve = sorted((float(q.get("proj_espn") or 0.0) for q in ps if (q.get("proj_espn") or 0) > 0), reverse=True)
        ranked = sorted((q for q in ps if q.get("ecr_rank") is not None), key=lambda q: q["ecr_rank"])
        rank_of = {q["espn_id"]: i + 1 for i, q in enumerate(ranked)}
        for q in ps:
            if q["espn_id"] in rank_of:
                r = float(rank_of[q["espn_id"]])
            elif q.get("ecr_pos_rank"):
                r = max(float(q["ecr_pos_rank"]), len(ranked) + 1.0)
            else:
                r = len(ranked) + 1.0
            q["ecr_pos_rank_eff"] = r
            q["proj_ecr"] = round(_points_at_rank(curve, r), 1)
            if w > 0 and curve:
                q["proj"] = round((1 - w) * float(q.get("proj_espn") or 0.0) + w * q["proj_ecr"], 1)


def impute_projections(players: list[dict], cfg: dict | None = None) -> None:
    """Set p['proj'] for everyone: ESPN projection, else mean of ECR neighbours at the position, else 0.
    Then, if cfg['ecr_weight'] > 0, blend expert consensus rank into the projection (see blend_ecr)."""
    by_pos: dict[str, list[dict]] = defaultdict(list)
    for p in players:
        if p.get("espn_proj"):
            p["proj"] = float(p["espn_proj"])
            p["proj_imputed"] = False
        else:
            p["proj"] = 0.0
            p["proj_imputed"] = True
        by_pos[p["pos"]].append(p)
    for pos, ps in by_pos.items():
        known = sorted((q for q in ps if not q["proj_imputed"] and q.get("ecr_rank") is not None), key=lambda q: q["ecr_rank"])
        if not known:
            continue
        for p in ps:
            if not p["proj_imputed"] or p.get("ecr_rank") is None:
                continue
            r = p["ecr_rank"]
            above = [q for q in known if q["ecr_rank"] <= r]
            below = [q for q in known if q["ecr_rank"] > r]
            neigh = ([above[-1]] if above else []) + ([below[0]] if below else [])
            p["proj"] = sum(q["proj"] for q in neigh) / len(neigh)
    for p in players:
        p["proj_espn"] = p["proj"]
    blend_ecr(players, float((cfg or {}).get("ecr_weight", 0.0) or 0.0))


def replacement_baselines(players: list[dict], lineup_slots: dict[str, int], team_count: int, cfg: dict) -> dict[str, float]:
    """Projected points of the first player past the league's starter count at each position."""
    starters = starters_by_pos(lineup_slots, cfg)
    out = {}
    for pos in POSITIONS:
        projs = sorted((p["proj"] for p in players if p["pos"] == pos and p.get("proj", 0) > 0), reverse=True)
        n = int(round(team_count * starters.get(pos, 0)))
        if not projs:
            out[pos] = 0.0
        elif n < len(projs):
            out[pos] = projs[n]
        else:
            out[pos] = projs[-1]
    return out


def vor(p: dict, baselines: dict[str, float]) -> float:
    return round(p.get("proj", 0.0) - baselines.get(p["pos"], 0.0), 1)


# ------------------------------------------------------------ survival odds


def adp_mu_sigma(p: dict, cfg: dict) -> tuple[float | None, float, str]:
    default_sd = float(cfg.get("adp_sd_default", 7))
    min_sd = float(cfg.get("adp_sd_min", 3))
    if p.get("adp"):
        sd = p.get("adp_sd")
        return float(p["adp"]), max(float(sd) if sd else default_sd, min_sd), "FFC"
    if p.get("espn_adp"):
        return float(p["espn_adp"]), default_sd, "ESPN"
    if p.get("ecr_rank"):
        return float(p["ecr_rank"]), default_sd, "ECR"
    if p.get("espn_rank"):
        return float(p["espn_rank"]), default_sd, "ESPNrank"
    return None, default_sd, "-"


def survival_prob(mu: float | None, sigma: float, current_pick: int, my_next_pick: int | None) -> float | None:
    """P(still available at my next pick | available now), normal ADP model."""
    if mu is None or my_next_pick is None:
        return None
    if my_next_pick <= current_pick:
        return 1.0

    def s(x: float) -> float:  # P(drafted after pick x)
        return 0.5 * math.erfc((x - mu) / (sigma * math.sqrt(2)))

    den = s(current_pick - 0.5)
    if den < 1e-12:
        return 0.0
    return max(0.0, min(1.0, s(my_next_pick - 0.5) / den))


# ------------------------------------------------------------ roster need


def my_counts(my_roster: list[dict]) -> dict[str, int]:
    out = {p: 0 for p in POSITIONS}
    for r in my_roster:
        out[r["pos"]] = out.get(r["pos"], 0) + 1
    return out


def flex_open(counts: dict[str, int], dedicated: dict[str, int], lineup_slots: dict[str, int]) -> int:
    elig = flex_eligible_positions(lineup_slots)
    used = sum(max(0, counts.get(p, 0) - dedicated.get(p, 0)) for p in elig)
    return max(0, flex_slot_count(lineup_slots) - used)


def scarcity_bonus(avail_at_pos: list[dict], cfg: dict) -> float:
    """Drop-off from the best available now to the best one likely (>=50%) to survive to my next pick."""
    if not avail_at_pos:
        return 0.0
    ranked = sorted(avail_at_pos, key=lambda q: -q.get("proj", 0))
    best = ranked[0]["proj"]
    survivors = [q for q in ranked if (q.get("p_avail") or 0) >= 0.5]
    expected = survivors[0]["proj"] if survivors else 0.0
    drop = max(0.0, best - expected)
    return min(float(cfg.get("scarcity_max", 0.5)), drop / float(cfg.get("scarcity_scale", 40)))


def roster_needs(counts: dict[str, int], dedicated: dict[str, int], lineup_slots: dict[str, int],
                 remaining_picks: int | None) -> dict:
    """Open dedicated starters per position, open flex slots, and how many spare picks I have
    beyond what is needed to fill every starting slot (None when remaining_picks is unknown)."""
    open_ = {pos: max(0, dedicated.get(pos, 0) - counts.get(pos, 0)) for pos in POSITIONS}
    fopen = flex_open(counts, dedicated, lineup_slots)
    open_total = sum(open_.values()) + fopen
    spare = (remaining_picks - open_total) if remaining_picks is not None else None
    return {"open": open_, "flex_open": fopen, "open_total": open_total, "spare": spare, "remaining": remaining_picks}


def expected_best_at_horizon(avail_at_pos: list[dict]) -> float:
    """E[projection of the best player at this position still available at my next turn].

    Walk players best-first: P(best available is player i) = P(i survives) * prod(1 - P(j survives)) for
    all better j. Players with no ADP information are treated as certain to survive.
    """
    ranked = sorted(avail_at_pos, key=lambda q: -q.get("proj", 0.0))
    exp, mass = 0.0, 1.0
    for q in ranked:
        pa = q.get("p_avail")
        pa = 1.0 if pa is None else pa
        exp += mass * pa * q.get("proj", 0.0)
        mass *= (1.0 - pa)
        if mass < 1e-9:
            break
    if ranked and mass > 0:
        exp += mass * ranked[-1].get("proj", 0.0)
    return exp


def need_multiplier(pos: str, counts: dict[str, int], dedicated: dict[str, int], flex_open_n: int,
                    flex_elig: set[str], current_round: int, cfg: dict, scarcity: float = 0.0,
                    spare: int | None = None) -> tuple[float, str]:
    """Multiplier on VOR from my roster situation.

    spare = my remaining picks minus my open starting slots (None if unknown). When spare <= 0 every
    pick must fill a starter ("must-fill"); when spare is small, open starters get an urgency boost;
    K/DST are held back until the configured round unless picks are getting tight.
    """
    have = counts.get(pos, 0)
    need = dedicated.get(pos, 0)
    starter_open = have < need
    flex_ok = flex_open_n > 0 and pos in flex_elig
    urgency_spare = int(cfg.get("starter_urgency_spare", 2))
    if spare is not None and spare <= 0:
        if not (starter_open or flex_ok):
            return 0.0, "blocked: fill starters first"   # rank_candidates sorts these below every eligible pick
    elif pos in ("K", "DST") and current_round < int(cfg.get("kdst_earliest_round", 12)) \
            and (spare is None or spare > urgency_spare):
        return 0.05, f"too early for {pos}"
    bench_t = int((cfg.get("bench_targets") or {}).get(pos, 0))
    scarce = scarcity >= 0.15
    if starter_open:
        mult = 1.0 + scarcity
        reason = f"{pos} scarcity" if scarce else f"{pos} starter open"
        if spare is not None and spare <= urgency_spare:
            mult *= float(cfg.get("starter_urgency", 1.25))
            reason = f"{pos} starter needed"
        return round(mult, 3), reason
    if flex_ok:
        return round(float(cfg.get("flex_weight", 0.9)) + scarcity, 3), (f"{pos} scarcity" if scarce else "flex open")
    if have < need + bench_t:
        return float(cfg.get("bench_weight", 0.8)), f"{pos} depth"
    fw = cfg.get("full_weight") or {}
    return float(fw.get(pos, fw.get("default", 0.4))), f"{pos} full"


def bye_penalty(p: dict, my_roster: list[dict], dedicated: dict[str, int], cfg: dict) -> tuple[float, str]:
    bye = p.get("bye")
    if not bye:
        return 0.0, ""
    same = [r for r in my_roster if r.get("bye") == bye and r["pos"] == p["pos"]]
    n = min(len(same), dedicated.get(p["pos"], 0) + 1)
    if n == 0:
        return 0.0, ""
    pen = round(n * float(cfg.get("bye_penalty_pct", 0.05)) * p.get("proj", 0.0), 1)
    return pen, f"{_ordinal(len(same) + 1)} {p['pos']} on Wk {int(bye)} bye"


# ------------------------------------------------------------ main entry


def rank_candidates(players: list[dict], drafted_ids: set[int], my_roster: list[dict], lineup_slots: dict[str, int],
                    baselines: dict[str, float], current_pick: int, horizon_pick: int | None, current_round: int,
                    cfg: dict, remaining_picks: int | None = None, position_limits: dict | None = None) -> dict:
    """Return {'overall': [...], 'by_pos': {pos: [...]}, 'needs': {...}} of candidate dicts, best first.

    horizon_pick: my next turn that others pick before (DraftState.horizon_pick).
    remaining_picks: my picks left including the current one (DraftState.my_remaining_picks).
    position_limits: ESPN max roster count per position; candidates at the limit are excluded.
    """
    dedicated = dedicated_starters(lineup_slots)
    counts = my_counts(my_roster)
    needs = roster_needs(counts, dedicated, lineup_slots, remaining_picks)
    fopen, spare = needs["flex_open"], needs["spare"]
    felig = flex_eligible_positions(lineup_slots)
    limits = position_limits or {}
    at_limit = {pos for pos, lim in limits.items() if lim is not None and lim >= 0 and counts.get(pos, 0) >= lim}
    needs["at_limit"] = sorted(at_limit)

    avail = [p for p in players if p["espn_id"] not in drafted_ids and p["pos"] not in at_limit
             and (p.get("proj", 0) > 0 or p.get("ecr_rank"))]
    cands = []
    for p in avail:
        mu, sd, src = adp_mu_sigma(p, cfg)
        pa = survival_prob(mu, sd, current_pick, horizon_pick)
        cands.append({**p, "adp_mu": mu, "adp_src": src, "p_avail": pa})

    by_pos_avail: dict[str, list[dict]] = defaultdict(list)
    for c in cands:
        by_pos_avail[c["pos"]].append(c)
    scarcity = {pos: scarcity_bonus(by_pos_avail[pos], cfg) if horizon_pick and horizon_pick > current_pick else 0.0
                for pos in POSITIONS}

    # Value model. "dropoff": how many projected points I lose at this position by waiting until my
    # next turn (projection minus the expected best available then). Never goes negative for a whole
    # position, unlike static VOR, so an open starting slot always keeps a real value.
    # "vor": legacy static value over replacement (kept for A/B backtests).
    use_dropoff = str(cfg.get("value_model", "dropoff")) == "dropoff" and bool(horizon_pick) and horizon_pick > current_pick
    exp_next = {pos: expected_best_at_horizon(by_pos_avail[pos]) for pos in POSITIONS} if use_dropoff else {}
    dropoff = {pos: round(max(0.0, (by_pos_avail[pos][0]["proj"] if by_pos_avail[pos] else 0.0) - exp_next.get(pos, 0.0)), 1)
               for pos in POSITIONS} if use_dropoff else {}
    if use_dropoff:
        scarcity = {pos: 0.0 for pos in POSITIONS}  # drop-off already is the scarcity signal
    for pos in POSITIONS:
        by_pos_avail[pos].sort(key=lambda q: -q.get("proj", 0.0))

    # A position only earns the "scarcity" label when it is notably scarcer than the others.
    open_pos = [pos for pos in POSITIONS if pos not in ("K", "DST")]
    vals = sorted(scarcity[pos] for pos in open_pos)
    median = vals[len(vals) // 2] if vals else 0.0
    pos_weight = cfg.get("pos_weight") or {}
    anchor = cfg.get("adp_anchor") or {}
    a_rounds = int(anchor.get("rounds", 0) or 0)
    a_window = max(1.0, float(anchor.get("window", 24) or 24))
    a_strength = float(anchor.get("strength", 0.0) or 0.0) * (max(0.0, (a_rounds - current_round + 1) / a_rounds) if a_rounds > 0 else 0.0)

    for c in cands:
        v = vor(c, baselines)
        mult, need_reason = need_multiplier(c["pos"], counts, dedicated, fopen, felig, current_round, cfg,
                                            scarcity[c["pos"]], spare)
        pw = float(pos_weight.get(c["pos"], 1.0))
        pen, bye_reason = bye_penalty(c, my_roster, dedicated, cfg)
        value = round(c.get("proj", 0.0) - exp_next[c["pos"]], 1) if use_dropoff else v
        # early-round ADP anchor: discount reaches (ADP later than the current pick)
        disc = 0.0
        if a_strength > 0 and value > 0 and c.get("adp_mu") is not None:
            reach = max(0.0, float(c["adp_mu"]) - current_pick)
            disc = a_strength * min(1.0, reach / a_window)
        value_used = value * (1 - disc) if value > 0 else value
        blocked = mult <= 0.0
        m_eff = max(mult, 1e-6)
        score = (value_used * m_eff * pw if value_used >= 0 else value_used / (m_eff * pw)) - pen
        if blocked:
            score = -1e6 + value_used  # hard exclusion: every eligible candidate ranks above
        notably_scarce = scarcity[c["pos"]] - median >= 0.1
        default_reason = "best value now" if use_dropoff else "best VOR"
        if pen and pen >= 0.1 * max(abs(value), 1.0):
            reason = bye_reason
        elif "needed" in need_reason or "blocked" in need_reason:
            reason = need_reason
        elif disc >= 0.15:
            reason = f"reach vs ADP {float(c['adp_mu']):.0f}"
        elif "scarcity" in need_reason and not notably_scarce:
            reason = default_reason if mult >= 1.0 else "flex open"
        elif "needed" in need_reason or "blocked" in need_reason:
            reason = need_reason
        elif mult != 1.0 or "scarcity" in need_reason:
            reason = need_reason
        else:
            reason = default_reason
        c.update({"vor": v, "value": value, "anchor_discount": round(disc, 3), "mult": mult, "bye_pen": pen,
                  "score": round(score, 1), "reason": reason, "proj": round(c.get("proj", 0.0), 1), "blocked": blocked})

    cands.sort(key=lambda c: (-c["score"], c.get("ecr_rank") or 9e9))
    take_top = int(cfg.get("take_now_top_n", 8))
    lo, hi = float(cfg.get("take_now_below", 0.4)), float(cfg.get("safe_above", 0.75))
    for i, c in enumerate(cands):
        pa = c["p_avail"]
        if pa is None or horizon_pick is None or horizon_pick <= current_pick or c.get("blocked") or str(c.get("reason", "")).startswith("too early"):
            c["flag"] = ""
        elif pa < lo and i < take_top:
            c["flag"] = "TAKE NOW"
        elif pa > hi:
            c["flag"] = "SAFE"
        else:
            c["flag"] = ""

    n_all, n_pos = int(cfg.get("top_n_overall", 40)), int(cfg.get("top_n_pos", 5))
    by_pos = {pos: [c for c in cands if c["pos"] == pos][:n_pos] for pos in POSITIONS}
    return {"overall": cands[:n_all], "by_pos": by_pos, "scarcity": scarcity, "dropoff": dropoff,
            "value_model": "dropoff" if use_dropoff else "vor", "flex_open": fopen, "counts": counts, "needs": needs}
