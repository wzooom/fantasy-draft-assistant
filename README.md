# Fantasy draft assistant (ESPN, live snake drafts)

A local web app you run next to the ESPN draft room. It polls your league's draft every few seconds and
re-ranks the best available players for **your** roster: value that disappears before your next turn,
positional need, bye-week clashes, ESPN roster limits, and the probability each player is still there when
you pick again. It also ships with a historical backtester that drafts past seasons against emulated ESPN
autopick and scores the rosters with real weekly points.

## Backtest results

Same draft slot, same opponents, same season: one team follows the assistant's #1 recommendation every
turn, its twin autopicks. Rosters are scored with the points players actually scored that year.
2022–2025, all 12 draft slots, 5 opponent seeds → **240 paired drafts**.

| metric | assistant vs. autopick |
|---|---|
| drafts where the assistant's roster outscored autopick's | **72%** |
| season points, hindsight-optimal lineups (wk 1–17) | **+142 per season** (≈ 7% of a median team's 2,010) |
| season points, realistic lineups (start by projection, skip byes/Out/Doubtful) | **+131 per season** |
| all-play win % against the other 11 teams (autopick = 0.50) | **0.60** |
| seasons with a positive edge | **4 of 4** (worst: 2024, +71) |
| draft slots with a positive edge | **12 of 12** (worst: +83) |

Full numbers, per-season and per-slot tables, and the 45-run tuning history with paired A/B statistics:
[`backtest/TUNING_LOG.md`](backtest/TUNING_LOG.md), [`backtest/results/index.csv`](backtest/results/index.csv),
[`backtest/results/t38_acc5/dashboard.html`](backtest/results/t38_acc5/dashboard.html).

**Read the caveats.** Opponents are an *emulation* of ESPN autopick (best available by ADP with noise,
respecting roster limits, filling starters late), not ESPN's private algorithm. Past seasons have no free
preseason projections, so the backtest uses market-implied points (ADP rank on the prior seasons'
points-by-rank curve); on draft day the app uses ESPN's projections. Kicker and D/ST points use ESPN default
scoring. All of this applies equally to both strategies, so the *difference* is meaningful even where the
absolute totals are approximate.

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
