# Rankings data for the draft assistant

## Files

| File | Source | Freshness | Scope |
|---|---|---|---|
| `fantasypros_ecr_redraft_ppr_2026-08-28.csv` | FantasyPros Expert Consensus Rankings (100+ analysts), via the DynastyProcess public mirror | scraped 2026-08-28 | 517 overall PPR + positional lists (QB/RB/WR/TE/K/DST); includes `sd`, `best`, `worst`, `bye` |
| `ffc_adp_ppr_12team_2026-09-02.csv` | FantasyFootballCalculator ADP, human picks only | mock drafts 2026-08-26 to 2026-09-02 (8,007 drafts) | 264 players, 12-team PPR; includes `adp_sd`, `high`, `low`, `bye` |
| `refresh_rankings.py` | pulls fresh copies of both | run Sunday morning | supports ppr / half-ppr / standard, 8–14 teams |

## Why these two

- **ECR is the "what should I want" signal.** FantasyPros aggregates the largest pool of analysts of any public source; consensus beats any single expert on average. Its `sd` column tells you how contested a player is.
- **ADP is the "when will he actually go" signal.** FFC is the best free ADP with per-player standard deviation, which is exactly what the survival-probability model needs (use `adp_sd` per player instead of a global default). FantasyPros also publishes an ADP composite, but you cannot download it without a paid account.

## Caveats

1. **Scoring format.** Both files are PPR. If the league is half-PPR or standard, run `refresh_rankings.py --format half-ppr` (or `standard`) for ADP. The ECR mirror only carries the PPR overall list; positional lists are still usable for within-position ordering, and ESPN's own projections (pulled via the API) should be the point source for VOR anyway.
2. **ECR is a week old.** A lot happens in the final preseason week (cuts, injuries, depth-chart news). Re-run the script Sunday; if the mirror hasn't updated, the fresher fallback is ESPN's own projections and rank from the API, with this ECR file as a tiebreaker.
3. **13 players in the ECR file have no bye.** Fill bye from the ESPN player data or from the ADP file (join on normalized name).
4. **Name formats differ** between the two files and ESPN (e.g. "Kenneth Walker" vs "Kenneth Walker III", "LA Rams Defense" vs "Rams D/ST"). This is why the Claude Code prompt requires fuzzy matching plus a manual override file. Team defenses are the worst offenders; match those on team abbreviation, not name.
5. FFC asks for attribution if ADP data is shown in an app; a line in the UI footer is enough.
