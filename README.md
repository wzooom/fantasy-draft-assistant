# Fantasy draft assistant (ESPN, live snake drafts)

A local web app you run next to the ESPN draft room. It polls your league's draft every few seconds and
re-ranks the best available players for **your** roster: value that disappears before your next turn,
positional need, bye-week clashes, ESPN roster limits, and the probability each player is still there when
you pick again. It also ships with a historical backtester that drafts past seasons against emulated ESPN
autopick and scores the rosters with real weekly points.

**Status:** built for a September 2026 league draft that didn't happen, so it has never been used in a real
league draft. The results below are all simulated.

## Backtest results

**Short version: it beat autopick on the four seasons it was tuned on, but not on the one season it wasn't.**
Treat it as a draft helper, not a proven edge.

Same draft slot, same opponents, same season: one team follows the assistant's #1 recommendation every
turn, its twin autopicks. Rosters are scored with the points players actually scored that year, across all
12 draft slots.

| metric (assistant vs. autopick) | 2022–2025, used for tuning | 2021, not used for tuning |
|---|---|---|
| paired drafts | 240 | 180 |
| drafts where the assistant's roster outscored autopick's | 72% | **47%** |
| season points, hindsight-optimal lineups (wk 1–17) | +142 | **−30** |
| season points, realistic lineups (start by projection, skip byes/Out/Doubtful) | +131 | **about 0** |
| all-play win % against the other 11 teams (autopick = 0.50) | 0.60 | **0.48** |

- The weights were picked over 45 runs on 2022–2025, so that column is optimistic.
- 2021 is only one season. It doesn't show the assistant is worse than autopick, but it doesn't back up the
  tuned result either.
- Re-running 2022–2025 in December 2026 with freshly downloaded data gave 68% and +122 points, not 72% and
  +142. The cause of the difference hasn't been tracked down.

To repeat the 2021 test:

```
python backtest/data.py --years 2021
python backtest/run.py --years 2021 --seeds 1,2,3,4,5,6,7,8,9,10,11,12,13,14,15 --label unseen_2021
```

Per-season and per-slot tables for 2022–2025, and the 45-run tuning history with paired A/B statistics:
[`backtest/TUNING_LOG.md`](backtest/TUNING_LOG.md), [`backtest/results/index.csv`](backtest/results/index.csv),
[`backtest/results/t38_acc5/dashboard.html`](backtest/results/t38_acc5/dashboard.html).

**Read the caveats.** Opponents are an *emulation* of ESPN autopick (best available by ADP with noise,
respecting roster limits, filling starters late), not ESPN's private algorithm. Past seasons have no free
preseason projections, so the backtest uses market-implied points (ADP rank on the prior seasons'
points-by-rank curve); on draft day the app uses ESPN's projections. Kicker and D/ST points use ESPN default
scoring. All of this applies equally to both strategies, but real leagues have human drafters, so results
there could differ.

## What it does during the draft

- **Live pick feed** from ESPN every 4 s, rebuilt from the full pick list each time (a restart re-syncs),
  with a loud STALE banner when the feed dies. Every pick is appended to a JSONL log.
- **Player database**: ESPN's pool (league-scored projections, ADP) merged with FantasyPros ECR and
  FantasyFootballCalculator ADP by robust name matching, with a manual override file and an unmatched report.
- **Scoring** (`scoring.py`, pure functions, tested): value = projected points lost by waiting until your
  next turn (survival-probability weighted), blended with expert consensus (`ecr_weight`), then shaped by
  roster need (open starters, flex, bench targets), bye clashes, an early-round ADP anchor, ESPN position
  limits, and a hard must-fill rule so starting slots never stay empty. Weights live in `config.yaml` and
  were tuned with the backtest, one change at a time.
- **"Will he make it back to me"**: snake-order aware, including back-to-back picks at the turn; per-player
  ADP spread; TAKE NOW / SAFE flags.
- **Two views**: a full page (`/`) and a compact always-on-top overlay (`/overlay`, Chrome Document
  Picture-in-Picture) with the top 10 and one-line justifications.

## Quick start

```
pip install -r requirements.txt
cp .env.example .env            # LEAGUE_ID, ESPN_S2, SWID, MY_TEAM_ID (see RUNBOOK.md §7 for cookies)
cd rankings && python refresh_rankings.py --format ppr --teams 12 && cd ..   # rankings CSVs (not in the repo)
python scripts/probe.py          # verify league settings, teams, draft order
python server.py                 # open http://127.0.0.1:8000
```

Offline rehearsal: `python scripts/make_fake_log.py` then `python server.py --replay logs/fake_picks.log --speed 20`.
Operations guide: [`RUNBOOK.md`](RUNBOOK.md).

## Backtest

```
python backtest/data.py                    # downloads nflverse stats, schedules, injuries, FFC ADP, ECR archive
python backtest/run.py --label mine        # 2022-2025 x 12 slots x seeds, assistant vs autopick
python backtest/report.py --label mine     # console summary + dashboard.html
python backtest/ab.py t38_acc5 mine        # paired A/B against the shipped weights
```

`--set key=value` overrides any engine weight for one run. See [`backtest/README.md`](backtest/README.md).

## Layout

```
server.py         FastAPI app, background poller, /state, / and /overlay
espn_client.py    the only module that talks to ESPN (via espn_api's authenticated requests)
players.py        CSV loading, name normalisation, fuzzy matching, merge
scoring.py        pure scoring: drop-off value, ECR blend, need, bye, anchor, limits, survival odds
draft_state.py    pure draft state: snake order, my picks, horizon pick, roster slots, replay source
autopick.py       emulated ESPN autopick (shared by rehearsal and backtest)
static/           index.html (full page), overlay.html (always-on-top window)
backtest/         data.py, points.py, simulate.py, season.py, run.py, report.py, ab.py, TUNING_LOG.md
scripts/          probe.py (league check / feed watcher), match_report.py, make_fake_log.py (self-play)
tests/            scoring, draft state and server tests on synthetic fixtures
```

Python 3.11, FastAPI, [espn_api](https://github.com/cwendt94/espn-api), rapidfuzz, vanilla JS. No build step.

## Data credits

Weekly stats and schedules: [nflverse](https://github.com/nflverse/nflverse-data). ADP:
[FantasyFootballCalculator](https://fantasyfootballcalculator.com). Expert consensus rankings: FantasyPros,
via the [DynastyProcess](https://github.com/dynastyprocess/data) archive. Rankings CSVs are not
redistributed here; `rankings/refresh_rankings.py` fetches them. Personal use only.
