"""Fetch the ESPN pool, save data/league_cache.json, merge with rankings CSVs, print unmatched report.

  python scripts/match_report.py            live fetch + cache
  python scripts/match_report.py --cached   use the existing cache (no ESPN calls)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cache import CACHE_PATH, load_cache, save_cache  # noqa: E402
from config import ROOT, load_config, load_secrets  # noqa: E402
from espn_client import EspnClient, describe_error  # noqa: E402
from players import build_player_db, format_report  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cached", action="store_true")
    ap.add_argument("--max-rows", type=int, default=60)
    args = ap.parse_args()
    cfg = load_config()

    if args.cached:
        c = load_cache()
        if not c:
            print("no cache at", CACHE_PATH)
            return 1
        info, byes, pool = c["info"], c["byes"], c["pool"]
    else:
        sec = load_secrets()
        try:
            client = EspnClient(sec.league_id, sec.season, sec.espn_s2, sec.swid)
            info, byes, pool = client.league_info(), client.bye_weeks(), client.player_pool()
        except Exception as e:  # noqa: BLE001
            print("FAILED:", describe_error(e))
            return 1
        save_cache(info, byes, pool)
        print(f"cached {len(pool)} players -> {CACHE_PATH}")

    players, report = build_player_db(pool, byes, cfg)
    text = format_report(report, args.max_rows)
    print(text)
    out = ROOT / "data" / "unmatched.txt"
    out.write_text(text)
    print(f"\n(report also written to {out})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
