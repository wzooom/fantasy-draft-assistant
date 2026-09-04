# Fantasy Draft Assistant — project constraints

Read this before doing anything. These rules come from the project owner and survive across sessions.

## Working agreement
- Work in the order Explore → Plan → Implement → Verify.
- Before every implementation phase, show a short summary of what will be created or changed and WAIT for explicit go-ahead before writing files.
- Scope discipline is the top priority. If a feature is not under "Must have" below, do not build it.
- If a must-have is running over its estimate, say so and propose a cut (from the bottom of the must-have list, never the top) rather than silently continuing.
- Prefer the boring, already-working library. Use `espn_api` (cwendt94/espn-api) for ESPN access. Do not hand-roll auth or endpoint discovery unless the library fails.
- Zero effort on aesthetics: plain HTML, default styling, monospace tables, no CSS framework, no dark mode, no animations. Readable from three feet under a 90-second pick clock.
- No live scraping of analyst sites during the draft. Rankings load from local CSVs at startup.
- Secrets live in `.env` (LEAGUE_ID, ESPN_S2, SWID, MY_TEAM_ID, SEASON), gitignored. Never print cookie values to logs or console.
- `scoring.py` and `draft_state.py` must contain no network calls or I/O so they can be tested against fixtures without ESPN.
- Pick source is pluggable from day one: `PickSource.get_picks() -> list[Pick]` returning the FULL pick list every call. State is always rebuilt from the full list, never from an in-memory diff.
- No code changes Sunday morning (draft day) except swapping the rankings files.

## Deadline
- Everything working by Saturday night, Sept 5, 2026. Real draft is Sunday morning, Sept 6, 2026.
- Platform: ESPN Fantasy Football, private League Manager league, live snake draft, 2026 season.

## Must have (priority order — cut from the bottom only)
1. Live pick feed from ESPN: poll draft detail every 3–5 s, rebuild drafted set from full pick list, "last updated N s ago / STALE" indicator.
2. Player database: ESPN player list (id, name, team, pos, projected points, ADP) merged with local rankings CSVs. Robust name matching (case, punctuation, suffixes, fuzzy) plus manual override file. Print unmatched names at startup.
3. Best-available ranking with roster awareness: VOR using replacement baseline from ESPN league roster settings (starting slots × teams, never hardcoded); positional need multiplier with configurable bench targets; bye-week penalty. Output: one ranked list plus top 3–5 per position with name, pos, team, bye, proj, VOR, ADP, one-phrase reason.
4. "Will he make it back to me": picks until my next turn from snake order + my slot; per-candidate probability of being gone before then via ADP with normal spread (per-player sd where available, configurable default). Flag take-now vs. safe-to-wait.
5. My roster panel by slot with bye weeks.
6. Reliability: survive ESPN errors for several polls, browser refresh, and server restart mid-draft (re-sync from full pick list). Log every new pick to `logs/picks.log` as it arrives.

## Explicitly out of scope
Opponent roster modeling beyond "these players are gone"; auction/keeper/dynasty/IDP; trades/waivers/anything post-draft; screen capture/OCR; auth, deployment, Docker, CI; test suites beyond scoring-math fixtures. (The always-on-top overlay was originally out of scope; the owner added it Thu night Sept 3 — implemented as `static/overlay.html` via Chrome's Document Picture-in-Picture, served at `/overlay`; no Electron. Optional `overlay_native.py` pywebview fallback.)

## Stack and layout
- Python 3.11 (pyenv 3.11.8), FastAPI + uvicorn, one background polling task, `espn_api`, `rapidfuzz`, pyyaml, python-dotenv.
- Frontend: single `static/index.html` served by FastAPI, vanilla JS fetching `/state` every 3 s. No build step, no framework.
- Files: `espn_client.py` (only file that talks to ESPN), `players.py` (merge + matching), `scoring.py` (pure), `draft_state.py` (picks, snake order, my next pick; pure), `server.py`, `config.py`, `static/index.html`, `config.yaml`, `data/name_overrides.csv`, `data/league_cache.json`, `rankings/*.csv`, `logs/`, `tests/`, `scripts/probe.py`.
- Run: `python server.py`; replay: `python server.py --replay logs/picks.log --speed 20`.

## espn_api facts that shape the code (verified against library source)
- `league.draft` is empty until `draftDetail.drafted` is true, so it is useless mid-draft. Poll `league.espn_request.league_get(params={'view': 'mDraftDetail'})` and read `draftDetail.picks`.
- Library `Player` has no ADP or bye week. ADP: raw `kona_player_info` view → `ownership.averageDraftPosition`. Byes: `espn_request.get_pro_schedule()` → `settings.proTeams[].byeWeek`.
- Library `Settings` has `position_slot_counts` and `scoring_format` but no team count or draft order. Team count = `len(league.teams)`; draft order = raw `mSettings` view → `settings.draftSettings.pickOrder`.
- 401 → `ESPNAccessDenied` (cookies); 404 → `ESPNInvalidLeague`.

## Rankings inputs (already in `rankings/`)
- FantasyPros ECR: `ranking_type,player,pos,team,bye,ecr_rank,sd,...` — use `OVERALL_PPR` rows; positional lists as fallback. No projected points.
- FFC ADP: `adp_rank,player,pos,team,bye,adp,adp_sd,...` — per-player `adp_sd` drives survival odds. Positions `DEF`/`PK` (ECR: `DST`/`K`; ESPN: `D/ST`/`K`).
- `rankings/refresh_rankings.py` regenerates both; run Sunday morning with the league's real scoring format.

## Scoring model (decided Thu Sept 3 after self-play + backtest)
- `value_model: dropoff` in config.yaml: a candidate's value = projection minus the expected best available at
  that position at my next turn (survival-probability weighted). Static VOR (`value_model: vor`) left starting
  slots empty mid-draft because whole positions go below the fixed baseline; it is kept only for A/B.
- `ecr_weight` blends ECR-implied points into projections; `adp_anchor` discounts early-round reaches past ADP.
  Tune both with the backtest (`python backtest/run.py --set key=val`, `report.py --index`), never by feel.
- Weights were tuned Thu night Sept 3 in a 45-run loop; every accepted/rejected change with its paired A/B
  evidence is in backtest/TUNING_LOG.md. Final: ecr_weight 0.7, full_weight 0.2, starter_urgency 1.5, RB bench 2.
  Result vs autopick on 240 paired past drafts: +142 pts/season (was +82), 72% of drafts won. Do not change a
  weight without a new row in that log.
- Hard rules on top: ESPN position limits (never recommend a pick the room rejects), must-fill when spare picks
  <= 0, urgency boost when spare <= 2, K/DST held until `kdst_earliest_round` unless picks get tight.

## Backtest (backtest/, see backtest/README.md)
- `python backtest/run.py --label X [--value-model vor]` drafts 2022-2025 with the engine vs emulated autopick and
  scores rosters with real nflverse weekly points; `python backtest/report.py [--compare A B]` builds dashboards.
- Re-run after every engine change; results live in backtest/results/<label>/ (runs.csv, picks.csv, weeks.csv,
  summary.json, dashboard.html). Baseline Thu night: dropoff +104 pts/season vs autopick (66.7% of 144 pairs),
  vor -63.

## Milestones
M1 Thu night (2.5 h): repo, .env, CLAUDE.md, ESPN client + probe, snake math + test.
M2 Fri day (4 h): player merge + matching + unmatched report, scoring on fixture, replay mode.
M3 Fri draft window (1 h): verify draft detail updates live. If not, STOP and report; Plan B = userscript POSTing picks to `POST /picks`.
M4 Fri night / Sat (4 h): server, /state, HTML tables, stale indicator, roster panel, survival odds.
M5 Sat (2 h): replay dress rehearsal, fixes, final rankings, RUNBOOK.md.
