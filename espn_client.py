"""The only module that talks to ESPN.

Uses espn_api for auth, URLs, cookies and error handling (League + its EspnFantasyRequests),
but reads the raw JSON views itself because the library:
  - drops draft picks until the draft is finished (`draftDetail.drafted` gate),
  - exposes no ADP, bye week, draft order or team count.
Cookie values are never logged.
"""
from __future__ import annotations

import json
import logging
import time

from espn_api.football import League
from espn_api.football.constant import POSITION_MAP, PRO_TEAM_MAP
from espn_api.requests.espn_requests import ESPNAccessDenied, ESPNInvalidLeague

from draft_state import Pick

log = logging.getLogger("espn")

# player.defaultPositionId -> our position codes
DEFAULT_POS = {1: "QB", 2: "RB", 3: "WR", 4: "TE", 5: "K", 16: "DST"}
# statId 53 = receptions in ESPN scoring settings
RECEPTION_STAT_ID = 53


class EspnClient:
    def __init__(self, league_id: int, season: int, espn_s2: str | None, swid: str | None):
        self.league_id = league_id
        self.season = season
        # fetch_league=False: we do not want the library's full pre-draft fetch (fragile on
        # empty leagues); we only need its authenticated request object.
        self.league = League(league_id=league_id, year=season, espn_s2=espn_s2, swid=swid, fetch_league=False)
        self.req = self.league.espn_request
        self.swid = swid

    # ------------------------------------------------------------ raw views
    def _view(self, view: str | list[str], headers: dict | None = None, **params) -> dict:
        p = {"view": view}
        p.update(params)
        return self.req.league_get(params=p, headers=headers)

    # ------------------------------------------------------------ league info
    def league_info(self) -> dict:
        data = self._view(["mSettings", "mTeam"])
        s = data["settings"]
        counts = s["rosterSettings"]["lineupSlotCounts"]
        lineup_slots = {POSITION_MAP.get(int(k), str(k)): int(v) for k, v in counts.items() if int(v) > 0}
        # Max roster count per position (ESPN rejects picks over these); -1 means unlimited.
        position_limits = {}
        for k, v in (s["rosterSettings"].get("positionLimits") or {}).items():
            pos = DEFAULT_POS.get(int(k))
            if pos:
                position_limits[pos] = int(v) if int(v) >= 0 else None

        rec_pts = 0.0
        for item in s.get("scoringSettings", {}).get("scoringItems", []):
            if item.get("statId") == RECEPTION_STAT_ID:
                rec_pts = float(item.get("points", 0))
        scoring_label = "PPR" if rec_pts >= 1 else ("HALF-PPR" if rec_pts > 0 else "STANDARD")

        teams = {}
        for t in data.get("teams", []):
            name = t.get("name") or f"{t.get('location', '')} {t.get('nickname', '')}".strip()
            teams[int(t["id"])] = {
                "name": name,
                "abbrev": t.get("abbrev", ""),
                "owners": [str(o) for o in t.get("owners", [])],
                "mine": bool(self.swid and self.swid.upper() in [str(o).upper() for o in t.get("owners", [])]),
            }

        ds = s.get("draftSettings", {})
        return {
            "league_id": self.league_id,
            "season": self.season,
            "name": s.get("name", ""),
            "team_count": len(teams) or int(s.get("size", 0)),
            "lineup_slots": lineup_slots,
            "position_limits": position_limits,
            "scoring_label": scoring_label,
            "reception_points": rec_pts,
            "teams": teams,
            "draft_order": [int(t) for t in ds.get("pickOrder", [])],
            "draft_type": ds.get("type"),
            "draft_order_type": ds.get("orderType"),
            "draft_date_ms": ds.get("date"),
            "seconds_per_pick": ds.get("timePerSelection"),
            "draft_status": data.get("draftDetail", {}),
        }

    # ------------------------------------------------------------ draft detail
    def draft_detail(self) -> dict:
        data = self._view("mDraftDetail")
        dd = data.get("draftDetail", {})
        picks = []
        now = time.time()
        for p in dd.get("picks", []):
            pid = int(p.get("playerId", 0) or 0)
            if pid <= 0:
                continue  # placeholder rows for future picks, if ESPN ever sends them
            picks.append(Pick(
                overall=int(p["overallPickNumber"]),
                round=int(p["roundId"]),
                round_pick=int(p["roundPickNumber"]),
                team_id=int(p["teamId"]),
                player_id=pid,
                ts=now,
            ))
        return {"picks": picks, "in_progress": bool(dd.get("inProgress")), "drafted": bool(dd.get("drafted"))}

    def get_picks(self) -> list[Pick]:
        """PickSource protocol."""
        return self.draft_detail()["picks"]

    # ------------------------------------------------------------ players
    def player_pool(self, size: int = 1200) -> list[dict]:
        """All relevant players (drafted or not) with league-scored projections and ESPN ADP."""
        filters = {"players": {
            "limit": size,
            "sortDraftRanks": {"sortPriority": 1, "sortAsc": True, "value": "PPR"},
            "filterRanksForScoringPeriodIds": {"value": [1]},
            "filterStatsForTopScoringPeriodIds": {"value": 2, "additionalValue": [f"00{self.season}", f"10{self.season}"]},
        }}
        data = self._view("kona_player_info", headers={"x-fantasy-filter": json.dumps(filters)})
        out = []
        for row in data.get("players", []):
            pl = row.get("player", {})
            proj = None
            for st in pl.get("stats", []):
                if (st.get("seasonId") == self.season and st.get("statSourceId") == 1
                        and st.get("statSplitTypeId") == 0 and st.get("scoringPeriodId", 0) == 0):
                    proj = float(st.get("appliedTotal", 0.0))
            own = pl.get("ownership", {}) or {}
            ranks = pl.get("draftRanksByRankType", {}) or {}
            espn_rank = None
            for key in ("PPR", "STANDARD"):
                if key in ranks and ranks[key].get("rank"):
                    espn_rank = int(ranks[key]["rank"])
                    break
            out.append({
                "espn_id": int(pl["id"]),
                "name": pl.get("fullName", ""),
                "pos": DEFAULT_POS.get(pl.get("defaultPositionId"), str(pl.get("defaultPositionId"))),
                "team": PRO_TEAM_MAP.get(pl.get("proTeamId"), "FA"),
                "pro_team_id": pl.get("proTeamId"),
                "espn_proj": proj,
                "espn_adp": (round(float(own["averageDraftPosition"]), 1)
                             if own.get("averageDraftPosition") else None),
                "espn_rank": espn_rank,
                "pct_owned": round(float(own.get("percentOwned", 0.0)), 1),
                "injury": pl.get("injuryStatus"),
                "drafted_espn": row.get("onTeamId", 0) not in (0, None),
            })
        return out

    # ------------------------------------------------------------ bye weeks
    def bye_weeks(self) -> dict:
        """Returns {'by_id': {proTeamId: bye}, 'by_abbrev': {'KC': bye, ...}}."""
        data = self.req.get_pro_schedule()
        by_id, by_ab = {}, {}
        for t in data.get("settings", {}).get("proTeams", []):
            bye = t.get("byeWeek")
            if not bye:
                continue
            by_id[int(t["id"])] = int(bye)
            by_ab[str(t.get("abbrev", "")).upper()] = int(bye)
        return {"by_id": by_id, "by_abbrev": by_ab}


def describe_error(e: Exception) -> str:
    if isinstance(e, ESPNAccessDenied):
        return "ESPN denied access (401). Cookies missing or expired: refresh ESPN_S2 and SWID in .env."
    if isinstance(e, ESPNInvalidLeague):
        return "ESPN says league not found (404). Check LEAGUE_ID and SEASON."
    return f"{type(e).__name__}: {e}"
