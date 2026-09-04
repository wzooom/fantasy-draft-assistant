from fastapi.testclient import TestClient

from draft_state import ReplayPickSource
from fixtures.fixture import CFG, ORDER, SLOTS, make_picks, make_players
from server import DraftApp, create_app

INFO = {"name": "Fixture League", "team_count": 12, "lineup_slots": SLOTS, "scoring_label": "PPR",
        "position_limits": {"QB": 4, "RB": 8, "WR": 8, "TE": 3, "K": 3, "DST": 3},
        "draft_order": ORDER, "teams": {i: {"name": f"Team {i}"} for i in ORDER}}


def make_app(n_picks=30, my_team=5):
    players = make_players()
    picks = make_picks(players, n_picks)
    dapp = DraftApp(CFG | {"stale_after_s": 12}, my_team_id=my_team, mode="replay")
    dapp.prepare(INFO, {"by_id": {}, "by_abbrev": {}}, players, ReplayPickSource(picks, speed=1e9))
    return dapp


def test_state_before_first_poll_is_stale():
    dapp = make_app()
    s = dapp.state_json()
    assert s["ok"] is False and s["stale"] is True and s["age_s"] is None


def test_poll_and_state_endpoint():
    dapp = make_app()
    dapp.poll_once()
    with TestClient(create_app(dapp)) as client:
        r = client.get("/state")
        assert r.status_code == 200
        s = r.json()
        assert s["ok"] and not s["stale"]
        assert s["draft"]["current_pick"] == 31 and s["draft"]["my_next_pick"] == 44
        assert s["draft"]["on_the_clock_team"] == "Team 7"
        assert len(s["overall"]) == 40 and set(s["by_pos"]) == {"QB", "RB", "WR", "TE", "K", "DST"}
        assert len(s["my_roster"]) == 16  # every draftable slot has a row
        assert sum(1 for r in s["my_roster"] if r.get("name")) == 3
        assert len(s["recent_picks"]) == 12 and s["recent_picks"][0]["overall"] == 30
        assert s["needs"]["remaining"] == 13 and s["needs"]["spare"] >= 0
        assert client.get("/").status_code == 200
        assert client.get("/overlay").status_code == 200 and b"documentPictureInPicture" in client.get("/overlay").content
        assert client.post("/picks", json=[]).status_code == 501
