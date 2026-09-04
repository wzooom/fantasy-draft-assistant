"""Pure draft-state logic: picks, snake order, my next pick, roster slot assignment.

No network calls, no file I/O. Everything here is testable against fixtures.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Protocol

# ESPN lineup-slot labels (from espn_api POSITION_MAP) that accept several positions.
FLEX_ELIGIBILITY: dict[str, set[str]] = {
    "RB/WR/TE": {"RB", "WR", "TE"},
    "FLEX": {"RB", "WR", "TE"},
    "RB/WR": {"RB", "WR"},
    "WR/TE": {"WR", "TE"},
    "OP": {"QB", "RB", "WR", "TE"},
    "SUPERFLEX": {"QB", "RB", "WR", "TE"},
}
SLOT_DISPLAY = {"RB/WR/TE": "FLEX", "OP": "SFLEX", "D/ST": "DST", "BE": "BN"}
NON_DRAFT_SLOTS = {"IR", ""}
BENCH_SLOT = "BE"
# Display / fill order for the roster panel.
SLOT_ORDER = ["QB", "RB", "WR", "TE", "RB/WR/TE", "FLEX", "RB/WR", "WR/TE", "OP", "SUPERFLEX", "D/ST", "K", "BE"]


@dataclass(frozen=True)
class Pick:
    overall: int
    round: int
    round_pick: int
    team_id: int
    player_id: int
    player_name: str = ""
    ts: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Pick":
        return cls(
            overall=int(d["overall"]),
            round=int(d["round"]),
            round_pick=int(d["round_pick"]),
            team_id=int(d["team_id"]),
            player_id=int(d["player_id"]),
            player_name=d.get("player_name") or "",
            ts=d.get("ts"),
        )


class PickSource(Protocol):
    """Anything that can return the FULL list of picks so far (never a diff)."""

    def get_picks(self) -> list[Pick]: ...


# ---------------------------------------------------------------- snake math


def rounds_from_slots(lineup_slots: dict[str, int]) -> int:
    """Draft rounds = roster size excluding IR."""
    return sum(n for slot, n in lineup_slots.items() if slot not in NON_DRAFT_SLOTS)


def slot_index_for_pick(overall: int, team_count: int) -> tuple[int, int]:
    """Return (round, 0-based index into the round-1 order) for an overall pick number."""
    rnd = (overall - 1) // team_count + 1
    pos = (overall - 1) % team_count
    if rnd % 2 == 0:
        pos = team_count - 1 - pos
    return rnd, pos


def team_on_pick(draft_order: list[int], overall: int) -> int:
    _, idx = slot_index_for_pick(overall, len(draft_order))
    return draft_order[idx]


def pick_numbers_for_slot(slot: int, team_count: int, rounds: int) -> list[int]:
    """All overall pick numbers for a 1-based draft slot in a snake draft."""
    out = []
    for rnd in range(1, rounds + 1):
        pos = slot if rnd % 2 == 1 else team_count + 1 - slot
        out.append((rnd - 1) * team_count + pos)
    return out


def my_pick_numbers(
    draft_order: list[int],
    my_team_id: int | None,
    rounds: int,
    team_count: int,
    fallback_slot: int | None = None,
) -> list[int]:
    if draft_order and my_team_id in draft_order:
        return pick_numbers_for_slot(draft_order.index(my_team_id) + 1, team_count, rounds)
    if fallback_slot:
        return pick_numbers_for_slot(fallback_slot, team_count, rounds)
    return []


def infer_draft_order(picks: list[Pick], team_count: int) -> list[int]:
    """Once round 1 is complete, the order is simply the round-1 team ids in pick order."""
    r1 = sorted((p for p in picks if p.round == 1), key=lambda p: p.overall)
    if len(r1) == team_count and len({p.team_id for p in r1}) == team_count:
        return [p.team_id for p in r1]
    return []


def horizon_pick(mine: list[int], current: int) -> int | None:
    """My next turn that other teams pick before: skips a run of my own consecutive picks
    starting at the current pick (snake turn), so 'will he make it back' means something."""
    mine_set = set(mine)
    later = [n for n in mine if n > current]
    for n in later:
        if n - 1 == current or (n - 1 in mine_set and n - 1 > current and (n - 1) - 1 >= current):
            # consecutive with the current pick (or with a chain that starts at it)
            if all(k in mine_set or k == current for k in range(current, n)):
                continue
        return n
    return None


# ---------------------------------------------------------------- state


@dataclass
class DraftState:
    picks: list[Pick]
    drafted_ids: set[int]
    draft_order: list[int]
    team_count: int
    rounds: int
    total_picks: int
    current_pick: int
    current_round: int
    on_the_clock_team: int | None
    my_pick_numbers: list[int]
    my_next_pick: int | None
    picks_until_mine: int | None
    horizon_pick: int | None
    picks_until_horizon: int | None
    my_remaining_picks: int
    my_picks: list[Pick]
    complete: bool = False

    def to_dict(self) -> dict:
        d = asdict(self)
        d["drafted_ids"] = sorted(self.drafted_ids)
        return d


def dedupe_picks(picks: list[Pick]) -> list[Pick]:
    by_overall: dict[int, Pick] = {}
    for p in picks:
        by_overall.setdefault(p.overall, p)
    return [by_overall[k] for k in sorted(by_overall)]


def build_state(
    picks: list[Pick],
    draft_order: list[int],
    my_team_id: int | None,
    team_count: int,
    rounds: int,
    fallback_slot: int | None = None,
) -> DraftState:
    picks = dedupe_picks(picks)
    order = list(draft_order) if draft_order else infer_draft_order(picks, team_count)
    total = team_count * rounds
    current = (max(p.overall for p in picks) + 1) if picks else 1
    complete = current > total
    mine = my_pick_numbers(order, my_team_id, rounds, team_count, fallback_slot)
    future = [n for n in mine if n >= current]
    next_pick = future[0] if future else None
    horizon = horizon_pick(mine, current)
    on_clock = team_on_pick(order, current) if (order and not complete) else None
    return DraftState(
        picks=picks,
        drafted_ids={p.player_id for p in picks},
        draft_order=order,
        team_count=team_count,
        rounds=rounds,
        total_picks=total,
        current_pick=current,
        current_round=min(rounds, (current - 1) // team_count + 1) if team_count else 1,
        on_the_clock_team=on_clock,
        my_pick_numbers=mine,
        my_next_pick=next_pick,
        picks_until_mine=(next_pick - current) if next_pick is not None else None,
        horizon_pick=horizon,
        picks_until_horizon=(horizon - current) if horizon is not None else None,
        my_remaining_picks=len(future),
        my_picks=[p for p in picks if p.team_id == my_team_id],
        complete=complete,
    )


# ---------------------------------------------------------------- roster slots


def assign_slots(players: list[dict], lineup_slots: dict[str, int]) -> list[tuple[str, dict | None]]:
    """Greedily place players (dicts with a 'pos' key, in draft order) into lineup slots.

    Dedicated slot first, then any eligible flex slot, then bench. Returns one row per
    slot in display order, with None for empty slots, so bye clustering is visible.
    """
    remaining = {s: n for s, n in lineup_slots.items() if s not in NON_DRAFT_SLOTS}
    filled: dict[str, list[dict]] = {s: [] for s in remaining}
    overflow: list[dict] = []

    def place(slot: str, p: dict) -> bool:
        if remaining.get(slot, 0) > len(filled[slot]):
            filled[slot].append(p)
            return True
        return False

    for p in players:
        pos = p.get("pos")
        if pos in remaining and place(pos, p):
            continue
        if pos == "DST" and "D/ST" in remaining and place("D/ST", p):
            continue
        if any(place(s, p) for s in SLOT_ORDER if s in FLEX_ELIGIBILITY and s in remaining and pos in FLEX_ELIGIBILITY[s]):
            continue
        if BENCH_SLOT in remaining and place(BENCH_SLOT, p):
            continue
        overflow.append(p)

    rows: list[tuple[str, dict | None]] = []
    ordered = [s for s in SLOT_ORDER if s in remaining] + [s for s in remaining if s not in SLOT_ORDER]
    for slot in ordered:
        label = SLOT_DISPLAY.get(slot, slot)
        got = filled[slot]
        for i in range(remaining[slot]):
            rows.append((label, got[i] if i < len(got) else None))
    for p in overflow:
        rows.append(("??", p))
    return rows


# ---------------------------------------------------------------- replay source


def parse_picks_log(lines) -> list[Pick]:
    """JSONL lines (one Pick.to_dict per line) -> deduped Pick list. Blank/bad lines skipped."""
    import json

    out = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            out.append(Pick.from_dict(json.loads(line)))
        except (ValueError, KeyError, TypeError):
            continue
    return dedupe_picks(out)


class ReplayPickSource:
    """Releases recorded picks on a clock, compressed by `speed`. Pure: clock is injected."""

    def __init__(self, picks: list[Pick], speed: float = 20.0, default_gap_s: float = 60.0,
                 max_gap_s: float = 120.0, now_fn=None):
        import time

        self.picks = dedupe_picks(picks)
        self.now_fn = now_fn or time.time
        self.offsets: list[float] = []
        t = 0.0
        prev_ts = None
        for p in self.picks:
            gap = default_gap_s
            if p.ts is not None and prev_ts is not None:
                gap = min(max(0.0, p.ts - prev_ts), max_gap_s)
            if self.offsets:
                t += gap / max(speed, 1e-6)
            self.offsets.append(t)
            prev_ts = p.ts if p.ts is not None else prev_ts
        self.start = self.now_fn()

    def get_picks(self) -> list[Pick]:
        elapsed = self.now_fn() - self.start
        return [p for p, off in zip(self.picks, self.offsets) if off <= elapsed]
