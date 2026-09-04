# Backtest: the draft assistant vs. ESPN autopick, on past seasons

Drafts a full league in a past season with the assistant making every pick for one team, scores the
roster with what players actually scored that year, and compares it to autopicking from the same slot
against the same opponents.

## Run

```
python backtest/data.py                 # download + cache data for the years in config.yaml (once)
python backtest/run.py                  # full grid: years x slots x seeds x {assistant, autopick}
python backtest/report.py               # console summary + results/<label>/dashboard.html
python backtest/run.py --value-model vor --label vor        # A/B: same grid with the legacy scorer
python backtest/report.py --compare dropoff vor             # side-by-side page
```

Smaller runs: `--years 2024 --slots 1,6,12 --seeds 1 --label quick`. Everything else (team count,
lineup slots, position limits, scoring, weeks, autopick noise) is in `backtest/config.yaml`; the
assistant's own tunables come from the live app's `config.yaml`.

## What it simulates

- **Opponents:** emulated ESPN autopick (ADP + noise, ESPN position limits, fills open starters when
  picks run out, at most one K and one D/ST and only late). ESPN's real algorithm and its historical
  ranks are not public, so this is an approximation.
- **Assistant team:** at each of its picks, the live engine (`scoring.rank_candidates`) is called with
  exactly what it would see on draft day and its #1 row is taken.
- **Autopick twin:** the same slot, seed, and opponents, but the team autopicks. The difference between
  the two is the headline metric.
- **Season scoring:** weeks 1–17 (also 1–14). *Optimal* lineups = best possible each week with
  hindsight. *Realistic* lineups = start by preseason projection, skipping byes, players listed
  Out/Doubtful, and players who did not play that week.
- **All-play:** my weekly score against every other team every week (win % and rank), which removes
  schedule luck.

## Data (cached under backtest/data/)

| Need | Source |
|---|---|
| Weekly points QB/RB/WR/TE | nflverse `stats_player_week_{year}.csv` (standard points + receptions x reception_pts) |
| Kicker points | same file, computed from FG distance / PAT columns with the K table in config |
| D/ST points | nflverse `stats_team_week_{year}.csv` + `games.csv` (points allowed, yards allowed), D/ST table in config |
| Byes | `games.csv` |
| Injuries | nflverse `injuries_{year}.csv` (Out / Doubtful) |
| Preseason ADP + sd | FantasyFootballCalculator `?year=` |
| Preseason ECR | DynastyProcess archive of FantasyPros ECR, last snapshot before Sept 8 |
| Preseason projections | **proxy**: ECR positional rank mapped onto the previous two seasons' points-by-rank curve |

Players ranked preseason who never recorded a stat line that season (camp injuries, retirements) are
kept as zero-point "ghosts" so drafting them costs what it should.

## Tuning loop

```
python backtest/run.py --label ecr30_a60 --set ecr_weight=0.3 --set adp_anchor.strength=0.6 --note "more anchor"
python backtest/report.py --index                    # every run so far, best first, with consistency columns
python backtest/report.py --compare base ecr30_a60   # side-by-side page in results/
```

`--set` overrides any engine key for that run only (dotted keys for nested blocks). `results/index.csv` keeps
one line per run: settings, mean delta vs autopick (optimal/realistic), win %, all-play, delta std, worst
season and worst slot, seasons/slots positive, per-year deltas. Consistency means: positive in every season
and most slots, low std, not just a high mean.

In the backtest the engine's "projection" is **market-implied points** (`projection_source: adp` in
backtest/config.yaml: FantasyFootballCalculator ADP positional rank on the prior-seasons points curve,
ECR as fallback beyond the ADP list). ECR enters only through `ecr_weight`, so both `ecr_weight` and
`adp_anchor` are measurable. On draft day the projection is ESPN's.

## Output files (results/<label>/)

- `runs.csv` — one row per draft: totals, all-play, rank, roster-construction and draft-quality metrics.
- `picks.csv` — one row per pick of my team (both strategies): projection, actual points, games,
  best same-position player still available and the resulting *regret*, the assistant's reason,
  survival probability and value at pick time, and the next three alternatives it considered.
- `weeks.csv` — weekly optimal/realistic points, empty starter slots, league median.
- `summary.json` — all aggregates (overall, by year, by slot) that the dashboard shows.

## Metric glossary

- **regret_same_pos**: actual points of the best same-position player still on the board at that pick,
  minus the pick's actual points. Large values = the engine chose the wrong player at that position.
- **busts_top8**: top-8 picks scoring under 60% of their projection. Mostly luck, but a high number with
  low regret means the projections were wrong, not the choice.
- **games_missed_top6**: injury exposure among the premium picks.
- **empty_slots_total**: starter slots left empty in realistic lineups over the season (byes, injuries,
  thin roster construction).
- **adp_value**: sum of (ADP − pick number); positive means players were taken later than the market.
- **actual_rounds_x**: where the season's points came from by draft round.
- **anchor_discount** (picks.csv): how much of the pick's value the early-round ADP anchor removed (0-1).
- **delta_optimal_std / delta_min_year / years_positive**: consistency of the edge over autopick.

## Caveats

Projections are a proxy, opponents are an emulation, and K/D/ST scoring uses ESPN defaults; all three
apply equally to both strategies, so the *difference* is meaningful even where absolute totals are not.
