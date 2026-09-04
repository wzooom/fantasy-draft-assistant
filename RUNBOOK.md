# RUNBOOK — draft day (Sunday Sept 6, 2026)

All commands run from this directory with the pyenv Python 3.11.

## 1. Start (do this ~10 minutes before the draft)

```
python server.py
```

Open http://127.0.0.1:8000 in a browser window next to the draft room. That's it.

What you should see in the terminal on startup:
- the unmatched-rankings report (a handful of deep names is normal; anything in the top 150 is not)
- `prepared: N players, rounds=16, baselines={...}`
- `pick log: logs/picks_<LEAGUE_ID>.log`
- `==> open http://127.0.0.1:8000`

Status bar meanings:
- `updated N s ago` in black: healthy.
- yellow bar: you are on the clock.
- red `STALE — last update N s ago`: no successful ESPN poll for 12+ s. See section 4.
- red `SERVER UNREACHABLE`: the Python process is gone. Restart it (section 5).
- `NO DATA YET`: first poll has not finished; wait 5 s.

Columns: `VOR` = projected points over the replacement player for that position (from your league's
slots). `ADP` = FantasyFootballCalculator ADP (falls back to ESPN ADP / ECR, shown with a suffix).
`P(back)` = chance the player is still there at your next turn (the pick after any back-to-back picks
you own). `TAKE NOW` = under 40% and in your top 8. `SAFE` = over 75%.

## 1b. Overlay window (stays on top of the draft room)

1. With the server running, open http://127.0.0.1:8000/overlay in a Chrome tab (Chrome 116 or newer).
2. Click **Pop out (always on top)**. A small window appears that stays above every other window, including
   Chrome, and keeps updating. Drag it over a quiet part of the draft room; drag its edges to resize.
3. Keep the overlay tab open (it can sit behind the draft room tab). If you close that tab the window closes.
   If the window disappears, click the tab and pop out again.
4. Tabs: Picks (top 10 with the one-line why; click a row for the score breakdown), Positions (top 3 each),
   Roster (slots, starter byes, needs), Safe / Take now.
5. Fallback if pop-out does not work on your machine: `pip install pywebview` then `python overlay_native.py`
   (a floating macOS window showing the same page).

## 2. Saturday night pre-flight (before the real league)

1. Point `.env` at the real league: `LEAGUE_ID`, `MY_TEAM_ID`, keep `SEASON=2026`, cookies as they are.
   Keep the throwaway values in `.env.throwaway` in case you want to rehearse again.
2. Confirm the client can read the real league and that your team id / draft slot is right:
   ```
   python scripts/probe.py
   ```
   Check: team count, lineup slots, scoring label, your team marked in the list, `draft order` shows
   ids (or `NOT SET YET`, see section 6), `my picks: [...]`.
3. Refresh the cache and the unmatched report against the real league's player pool:
   ```
   python scripts/match_report.py
   ```
   Fix anything important by adding rows to `data/name_overrides.csv` (`csv_name,pos,espn_id`;
   the espn_id is printed in the report for fuzzy matches, or look it up in `data/league_cache.json`).
4. The pick log is named by league id (`logs/picks_<LEAGUE_ID>.log`), so the real league gets a
   fresh file automatically. If you ever re-draft in the SAME league, move the old log first.
5. Run the tests once: `python -m pytest -q tests` (expect all green).

## 3. Sunday morning: refresh rankings (the only change allowed on draft day)

```
cd rankings
python refresh_rankings.py --format ppr --teams 12     # use the real league's format/size
cd ..
```

This writes `rankings/ffc_adp_ppr_12team.csv` and `rankings/fantasypros_ecr_redraft_ppr.csv`
(names without dates). Then edit the two paths under `rankings:` in `config.yaml` to point at
the new files, and run `python scripts/match_report.py --cached` to check names still match.
If the FantasyPros mirror is stale (the script warns), keep the old ECR file; ADP is what
matters most on draft day and ESPN's projections drive VOR anyway.

## 4. STALE banner: what to do

1. Look at the terminal. The last line tells you why the poll failed:
   - `ESPN denied access (401)`: cookies expired. Section 7, then restart (section 5). ~2 minutes.
   - `ESPN says league not found (404)`: wrong `LEAGUE_ID`/`SEASON` in `.env`.
   - connection / timeout errors: your network or ESPN hiccup. The server keeps retrying with backoff
     (4 s up to 15 s); the banner clears on its own when a poll succeeds. Check wifi if it lasts > 30 s.
2. The tables still show the last good state, so you can keep drafting off them; just remember they
   don't know about picks made since the timestamp. Cross-check the draft room's recent picks.
3. If the terminal shows a traceback instead of a one-line error, restart the server (section 5).

## 5. Restarting mid-draft (safe at any time)

Ctrl-C the server, then `python server.py` again. It re-reads the FULL pick list from ESPN on the
first poll, so nothing is lost. New picks continue to append to the same log. The browser tab can be
refreshed at any time; it holds no state.

If ESPN is failing at startup, the server falls back to `data/league_cache.json` (the pool and
settings from the last good startup) and logs a warning; the poll loop keeps trying.

## 6. Draft order not published yet

ESPN sets `pickOrder` when the commissioner sets it or when the draft room opens (randomized leagues).
Until then the banner shows no next pick. Two options:
- set `my_draft_slot: N` (1-based) in `config.yaml` if you already know your slot, then restart;
- or just wait: once round 1 is complete the server infers the order from the picks.

## 7. Refreshing ESPN cookies

1. In Chrome, log in to fantasy.espn.com and open your league.
2. DevTools (Cmd-Opt-I) → Application tab → Cookies → `https://fantasy.espn.com`.
3. Copy the `espn_s2` value (long, URL-encoded, keep it exactly as shown) and the `SWID` value
   (a GUID in curly braces).
4. Paste into `.env` as `ESPN_S2=...` and `SWID={...}`. Never paste these anywhere else.
5. Restart the server. `python scripts/probe.py` is a quick check that they work.

## 8. Rehearsal / replay (Saturday)

Replay Friday's throwaway draft log at 20x speed with no ESPN calls (needs `data/league_cache.json`):

```
python server.py --replay logs/picks_<LEAGUE_ID>.log --speed 20
```

For a full synthetic draft in ADP order: `python scripts/make_fake_log.py` then
`python server.py --replay logs/fake_picks.log --speed 20`. Replay never writes to the pick log.

Watching the raw feed without the web app (used for the Friday go/no-go):
`python scripts/probe.py --watch`

Evaluating an engine/tunable change before trusting it on Sunday:
`python backtest/run.py --label mychange` then `python backtest/report.py --compare dropoff mychange`
(see backtest/README.md).

## 9. Tunables (config.yaml; restart after editing)

- `poll_interval_s` 4, `stale_after_s` 12
- `adp_sd_default` 7 (used when a player has no FFC sd), `take_now_below` 0.40, `safe_above` 0.75
- `bench_targets` per position (RB 2, WR 3, QB 1, TE 1 after tuning); `bench_weight` 0.8 once starters are full;
  `full_weight` 0.2 once bench targets are met; `kdst_earliest_round` 12 (K/DST are near-zero before this round)
- `value_model` dropoff (recommended) or vor; `pos_weight` (QB 0.85 by default)
- `ecr_weight` 0-1: how much expert consensus rank is blended into projections (tuned to 0.7; see backtest/TUNING_LOG.md)
- `adp_anchor` {rounds, strength, window}: discount early-round reaches past ADP
- `starter_urgency` 1.25 / `starter_urgency_spare` 2: boost open starters when spare picks run low; must-fill at 0
- `bye_penalty_pct` 0.05 per same-position starter sharing the bye
- `flex_share` how FLEX slots count toward each position's replacement baseline

## 10. Plan B (only if the Friday test showed picks do not update live)

`POST /picks` on the server is a stub returning 501. Plan B is a browser userscript that reads the
draft room's pick list and posts it there; the scoring engine needs no change. Not built.

## 11. Known limits

- Players ESPN does not rank at all (and unsigned free agents) are missing from the pool; a few deep
  rankings rows will always be "unmatched".
- Projections are ESPN's, scored with the league's settings. Injured/suspended players are shown with
  a tag but not down-weighted beyond what ESPN's projection already reflects.
- Snake order assumes standard snake (ESPN `type=SNAKE`); no third-round reversal.
