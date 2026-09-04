"""Local draft assistant server.

  python server.py                                   live: poll ESPN every few seconds
  python server.py --replay logs/picks_<id>.log --speed 20   offline replay from the cache
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse

from cache import load_cache, save_cache
from config import ROOT, load_config, load_secrets
from draft_state import Pick, ReplayPickSource, assign_slots, build_state, parse_picks_log, rounds_from_slots
from espn_client import EspnClient, describe_error
from players import build_player_db, format_report
from scoring import impute_projections, rank_candidates, replacement_baselines

log = logging.getLogger("server")
CAND_KEYS = ("espn_id", "name", "pos", "team", "bye", "proj", "proj_espn", "proj_ecr", "vor", "value", "anchor_discount", "adp_mu", "adp_src", "ecr_rank",
             "p_avail", "flag", "reason", "injury", "score", "mult", "bye_pen")


class DraftApp:
    def __init__(self, cfg: dict, my_team_id: int | None, mode: str = "live", log_path: Path | None = None):
        self.cfg = cfg
        self.my_team_id = my_team_id
        self.mode = mode
        self.log_path = log_path
        self.source = None
        self.info: dict = {}
        self.byes: dict = {}
        self.players: list[dict] = []
        self.by_id: dict[int, dict] = {}
        self.baselines: dict = {}
        self.rounds = 0
        self.unmatched = 0
        self.snapshot: dict | None = None
        self.last_success: float | None = None
        self.last_error: str | None = None
        self.error_count = 0
        self.logged: set[tuple[int, int]] = set()
        self._task: asyncio.Task | None = None
        self._stop = False

    # ------------------------------------------------------------ setup
    def prepare(self, info: dict, byes: dict, players: list[dict], source, report: dict | None = None) -> None:
        """Wire already-loaded inputs (no network). Used by startup and by tests."""
        self.info, self.byes, self.players, self.source = info, byes, players, source
        impute_projections(self.players, self.cfg)
        self.by_id = {p["espn_id"]: p for p in self.players}
        self.rounds = rounds_from_slots(info["lineup_slots"])
        self.baselines = replacement_baselines(self.players, info["lineup_slots"], info["team_count"], self.cfg)
        if report:
            self.unmatched = len([r for r in report["unmatched_ecr"] if r["ecr_rank"] is not None]) + len(report["unmatched_adp"])
        if self.log_path and self.log_path.exists():
            for p in parse_picks_log(self.log_path.read_text().splitlines()):
                self.logged.add((p.overall, p.player_id))
        log.info("prepared: %d players, rounds=%d, baselines=%s", len(self.players), self.rounds,
                 {k: round(v, 1) for k, v in self.baselines.items()})

    def startup_live(self, secrets) -> None:
        client = EspnClient(secrets.league_id, secrets.season, secrets.espn_s2, secrets.swid)
        cached = load_cache()
        try:
            info, byes, pool = client.league_info(), client.bye_weeks(), client.player_pool()
            save_cache(info, byes, pool)
            log.info("fetched league info + %d players from ESPN (cache updated)", len(pool))
        except Exception as e:  # noqa: BLE001
            if not cached:
                raise SystemExit(f"startup fetch failed and no cache available: {describe_error(e)}") from e
            info, byes, pool = cached["info"], cached["byes"], cached["pool"]
            self.last_error = f"startup fetch failed, using cache from {time.ctime(cached['saved_at'])}: {describe_error(e)}"
            log.warning(self.last_error)
        players, report = build_player_db(pool, byes, self.cfg)
        print(format_report(report, max_rows=25))
        self.prepare(info, byes, players, client, report)

    def startup_replay(self, replay_path: Path, speed: float) -> None:
        cached = load_cache()
        if not cached:
            raise SystemExit("replay needs data/league_cache.json; run the server live (or scripts/match_report.py) once first")
        picks = parse_picks_log(replay_path.read_text().splitlines())
        if not picks:
            raise SystemExit(f"no picks in {replay_path}")
        players, report = build_player_db(cached["pool"], cached["byes"], self.cfg)
        self.prepare(cached["info"], cached["byes"], players, ReplayPickSource(picks, speed=speed), report)
        log.info("replaying %d picks at %.0fx from %s", len(picks), speed, replay_path)

    # ------------------------------------------------------------ polling
    def poll_once(self) -> None:
        picks = self.source.get_picks()
        info = self.info
        st = build_state(picks, info["draft_order"], self.my_team_id, info["team_count"], self.rounds,
                         self.cfg.get("my_draft_slot"))
        roster_players = [self._player_view(p) for p in st.my_picks]
        ranked = rank_candidates(self.players, st.drafted_ids, roster_players, info["lineup_slots"], self.baselines,
                                 st.current_pick, st.horizon_pick, st.current_round, self.cfg,
                                 remaining_picks=st.my_remaining_picks, position_limits=info.get("position_limits"))
        self._log_new_picks(picks)
        teams = info.get("teams", {})

        def tname(tid):
            t = teams.get(tid) or teams.get(str(tid)) or {}
            return t.get("name") or (f"Team {tid}" if tid is not None else "")

        roster_rows = [{"slot": slot, **(p or {})} for slot, p in assign_slots(roster_players, info["lineup_slots"])]
        bye_counts: dict[int, list[str]] = {}
        for slot, p in assign_slots(roster_players, info["lineup_slots"]):
            if p and p.get("bye") and slot != "BN":
                bye_counts.setdefault(int(p["bye"]), []).append(p["pos"])
        recent = [{"overall": p.overall, "round": p.round, "team": tname(p.team_id), "mine": p.team_id == self.my_team_id,
                   **{k: self.by_id.get(p.player_id, {}).get(k, "") for k in ("name", "pos")},
                   "nfl": self.by_id.get(p.player_id, {}).get("team", "")} for p in st.picks[-12:]][::-1]
        self.snapshot = {
            "league": {"name": info.get("name"), "team_count": info["team_count"], "scoring": info.get("scoring_label"),
                       "rounds": self.rounds, "my_team_id": self.my_team_id, "my_team_name": tname(self.my_team_id),
                       "lineup_slots": info["lineup_slots"], "draft_order_known": bool(st.draft_order)},
            "draft": {"current_pick": st.current_pick, "current_round": st.current_round, "total_picks": st.total_picks,
                      "picks_made": len(st.picks), "on_the_clock_team": tname(st.on_the_clock_team),
                      "on_the_clock_is_me": st.on_the_clock_team == self.my_team_id and not st.complete,
                      "my_next_pick": st.my_next_pick, "picks_until_mine": st.picks_until_mine,
                      "horizon_pick": st.horizon_pick, "picks_until_horizon": st.picks_until_horizon,
                      "my_pick_numbers": st.my_pick_numbers, "complete": st.complete},
            "overall": [{k: c.get(k) for k in CAND_KEYS} for c in ranked["overall"]],
            "by_pos": {pos: [{k: c.get(k) for k in CAND_KEYS} for c in lst] for pos, lst in ranked["by_pos"].items()},
            "my_roster": roster_rows,
            "bye_clusters": {str(k): v for k, v in sorted(bye_counts.items())},
            "recent_picks": recent,
            "scarcity": {k: round(v, 2) for k, v in ranked["scarcity"].items()},
            "dropoff": ranked.get("dropoff") or {},
            "value_model": ranked.get("value_model"),
            "counts": ranked["counts"],
            "needs": ranked["needs"],
            "position_limits": info.get("position_limits") or {},
            "unmatched": self.unmatched,
        }
        self.last_success = time.time()
        self.last_error = None

    def _player_view(self, pick: Pick) -> dict:
        p = self.by_id.get(pick.player_id)
        if p:
            return {k: p.get(k) for k in ("espn_id", "name", "pos", "team", "bye", "proj", "ecr_rank")} | {"overall": pick.overall}
        return {"espn_id": pick.player_id, "name": f"id {pick.player_id}", "pos": "?", "team": "", "bye": None,
                "proj": 0.0, "overall": pick.overall}

    def _log_new_picks(self, picks: list[Pick]) -> None:
        if not self.log_path:
            return
        new = [p for p in picks if (p.overall, p.player_id) not in self.logged]
        if not new:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.log_path, "a") as f:
            for p in new:
                pl = self.by_id.get(p.player_id, {})
                row = p.to_dict() | {"player_name": pl.get("name", ""), "pos": pl.get("pos", ""), "nfl": pl.get("team", ""),
                                     "logged_at": time.time()}
                f.write(json.dumps(row) + "\n")
                self.logged.add((p.overall, p.player_id))
                log.info("pick #%d R%d team %s -> %s (%s)", p.overall, p.round, p.team_id, pl.get("name", p.player_id), pl.get("pos", ""))

    async def poll_loop(self) -> None:
        base = float(self.cfg.get("poll_interval_s", 4))
        delay = base
        while not self._stop:
            try:
                await asyncio.to_thread(self.poll_once)
                delay = base
            except Exception as e:  # noqa: BLE001
                self.error_count += 1
                self.last_error = describe_error(e)
                log.warning("poll failed (%d): %s", self.error_count, self.last_error)
                delay = min(15.0, delay * 1.5)
            await asyncio.sleep(delay)

    # ------------------------------------------------------------ output
    def state_json(self) -> dict:
        now = time.time()
        age = (now - self.last_success) if self.last_success else None
        stale = age is None or age > float(self.cfg.get("stale_after_s", 12))
        base = {"ok": self.snapshot is not None, "mode": self.mode, "server_time": now,
                "updated_at": self.last_success, "age_s": round(age, 1) if age is not None else None,
                "stale": stale, "last_error": self.last_error, "error_count": self.error_count}
        return base | (self.snapshot or {})


def create_app(dapp: DraftApp) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        dapp._task = asyncio.create_task(dapp.poll_loop())
        yield
        dapp._stop = True
        dapp._task.cancel()

    app = FastAPI(lifespan=lifespan)
    index = ROOT / "static" / "index.html"

    @app.get("/")
    def root():
        return FileResponse(index, headers={"Cache-Control": "no-store"})

    @app.get("/overlay")
    def overlay():
        return FileResponse(ROOT / "static" / "overlay.html", headers={"Cache-Control": "no-store"})

    @app.get("/state")
    def state():
        return JSONResponse(dapp.state_json(), headers={"Cache-Control": "no-store"})

    @app.post("/picks")
    async def picks(request: Request):  # Plan B hook; not built unless the live feed fails
        return JSONResponse({"error": "Plan B pick push is not enabled"}, status_code=501)

    return app


def setup_logging() -> None:
    (ROOT / "logs").mkdir(exist_ok=True)
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    logging.basicConfig(level=logging.INFO, format=fmt,
                        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(ROOT / "logs" / "app.log")])
    logging.getLogger("uvicorn.access").disabled = True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--replay", type=Path, help="picks log to replay (offline, uses data/league_cache.json)")
    ap.add_argument("--speed", type=float, default=20.0, help="replay speed multiplier")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--team", type=int, help="override MY_TEAM_ID")
    args = ap.parse_args()

    setup_logging()
    cfg = load_config()
    secrets = load_secrets()
    my_team = args.team if args.team is not None else secrets.my_team_id
    if my_team is None:
        raise SystemExit("MY_TEAM_ID is not set (in .env or --team)")

    if args.replay:
        dapp = DraftApp(cfg, my_team, mode="replay", log_path=None)
        dapp.startup_replay(args.replay, args.speed)
    else:
        log_path = ROOT / "logs" / f"picks_{secrets.league_id}.log"
        dapp = DraftApp(cfg, my_team, mode="live", log_path=log_path)
        dapp.startup_live(secrets)
        log.info("pick log: %s", log_path)

    print(f"\n==> open http://127.0.0.1:{args.port}   (mode: {dapp.mode}, my team id {my_team})\n")
    uvicorn.run(create_app(dapp), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
