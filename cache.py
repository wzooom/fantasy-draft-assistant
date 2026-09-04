"""Save/load the startup snapshot (league info, byes, ESPN pool) so replay works offline."""
from __future__ import annotations

import json
import time
from pathlib import Path

from config import ROOT

CACHE_PATH = ROOT / "data" / "league_cache.json"


def save_cache(info: dict, byes: dict, pool: list[dict], path: Path = CACHE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"saved_at": time.time(), "info": info, "byes": byes, "pool": pool}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload))
    tmp.replace(path)


def load_cache(path: Path = CACHE_PATH) -> dict | None:
    if not path.exists():
        return None
    d = json.loads(path.read_text())
    # JSON turns int keys into strings; restore the ones we index by int.
    d["info"]["teams"] = {int(k): v for k, v in d["info"]["teams"].items()}
    d["byes"]["by_id"] = {int(k): v for k, v in d["byes"].get("by_id", {}).items()}
    return d
