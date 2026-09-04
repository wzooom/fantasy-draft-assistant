"""Load secrets from .env and tunables from config.yaml. Never log secret values."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent


@dataclass
class Secrets:
    league_id: int
    season: int
    espn_s2: str | None
    swid: str | None
    my_team_id: int | None

    def missing(self) -> list[str]:
        out = []
        if not self.espn_s2:
            out.append("ESPN_S2")
        if not self.swid:
            out.append("SWID")
        if self.my_team_id is None:
            out.append("MY_TEAM_ID")
        return out


def _int_or_none(v: str | None) -> int | None:
    v = (v or "").strip()
    return int(v) if v else None


def load_secrets(env_path: Path = ROOT / ".env") -> Secrets:
    load_dotenv(env_path, override=True)
    league_id = _int_or_none(os.getenv("LEAGUE_ID"))
    if league_id is None:
        raise SystemExit("LEAGUE_ID missing from .env")
    swid = (os.getenv("SWID") or "").strip()
    if swid and not swid.startswith("{"):
        swid = "{" + swid.strip("{}") + "}"  # ESPN expects the braces
    return Secrets(
        league_id=league_id,
        season=_int_or_none(os.getenv("SEASON")) or 2026,
        espn_s2=(os.getenv("ESPN_S2") or "").strip() or None,
        swid=swid or None,
        my_team_id=_int_or_none(os.getenv("MY_TEAM_ID")),
    )


def load_config(path: Path = ROOT / "config.yaml") -> dict:
    with open(path) as f:
        cfg = yaml.safe_load(f) or {}
    # resolve relative paths against project root
    for key, val in list(cfg.get("rankings", {}).items()):
        cfg["rankings"][key] = str((ROOT / val).resolve())
    if cfg.get("overrides"):
        cfg["overrides"] = str((ROOT / cfg["overrides"]).resolve())
    return cfg
