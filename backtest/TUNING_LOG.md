# Tuning log — draft assistant weights

Method: every candidate changes ONE weight relative to the current accepted config (`config.yaml`), is run on the
full backtest grid (2022–2025, 12 slots, seeds 1–5 = 240 paired drafts), and is compared to the current
accepted config with `python backtest/ab.py <accepted> <candidate>`: a paired difference of the assistant's
season points on identical drafts (same year, slot, seed, opponents), with standard error and t-statistic.

Acceptance rule: paired mean improvement in optimal-lineup points with t >= 1.5 (roughly 90% one-sided
confidence), realistic-lineup points not worse, and no season's mean delta vs autopick falling by more than 15.
Metrics: "vs autopick" = mean season points over the autopick twin (optimal lineups); "paired" = candidate minus
accepted on identical drafts. Noise floor: SE ≈ 10–14 points on 240 pairs.

| # | label | change | vs autopick (opt / real) | paired diff (t) | years+ | decision |
|---|---|---|---|---|---|---|
| 0 | t00_base | accepted start: ecr_weight 0.5, adp_anchor {3, 0.5, 24}, bench_weight 0.8, full_weight 0.4, QB pos_weight 0.85 | +81.8 / +87.7 | — | 3/4 (2024 −21) | baseline, 240 pairs, all 12 slots positive |
| 1 | t01_ecr70 | ecr_weight 0.5 → 0.7 | +95.3 / +102.0 | +13.5 (t 1.43); realistic +15.8 (t 1.97) | 3/4 | borderline: optimal t just under 1.5, realistic clears it; hold decision until the ECR sweep (0.6, 0.85) shows the shape |
| 2 | t02_bench60 | bench_weight 0.8 → 0.6 | +73.7 / +80.7 | −8.2 (t −1.30); improved only 31% of drafts | 3/4 | REJECT: cheaper depth picks hurt (2022 −31, 2024 −40); depth is worth more than 0.6 |
| 3 | t03_ecr85 | ecr_weight 0.5 → 0.85 | +83.2 / +98.3 | +1.4 (t 0.14); realistic +12.8 (t 1.41) | 3/4 | REJECT: past the peak; 2024/2025 turn negative in optimal |
| 4 | t04_ecr60 | ecr_weight 0.5 → 0.6 | +89.1 / +92.5 | +7.2 (t 0.88) | 3/4 | not significant; together with #1 and #3 the ECR curve peaks near 0.7 |
| 5 | t05_bench90 | bench_weight 0.8 → 0.9 | +79.8 / +76.9 | −2.1 (t −0.38); realistic −10.1 (t −2.36) | 3/4 | REJECT: with #2 this brackets bench_weight — 0.8 stays |
| 6 | t06_full30 | full_weight default 0.4 → 0.3 | +90.3 / +93.3 | +8.4 (t 2.18); realistic +6.3 (t 2.07); positive in 3 of 4 years, 2024 +21 | 3/4 | **ACCEPT** (small, low-variance, consistent): once a position's bench target is met, extra players there are worth less than we assumed. config.yaml updated. |
| 7 | t07_acc1 | accepted config after #6 | +90.3 / +93.3 | — | 3/4 (2024 −0.4) | new baseline; all 12 slots positive, worst slot +40 |
| 8 | t08_ecr70b | ecr_weight 0.5 → 0.7 (on acc1) | +111.0 / +113.7 | +20.7 (t 2.30); realistic +21.1 (t 2.75); every season positive (2023 +34, 2024 +35) | 4/4 | **ACCEPT**: expert consensus deserves more weight than market-implied projections; the hump from #1/#3/#4 peaks here. config.yaml updated. |
| 9 | t09_full20 | full_weight default 0.3 → 0.2 (on acc1) | +106.2 / +104.4 | +15.9 (t 4.04); realistic +11.1 (t 3.51); almost all of it from 2024 (+51), other years ≈ 0 | 4/4 | promising but 2024-driven; re-test on top of #8 before accepting |
| 10 | t10_qbbench0 | bench_targets QB 1 → 0 (on acc1) | +97.3 / +87.5 | +7.1 (t 1.00); realistic −5.7 (t −1.07) | 3/4 | REJECT: a 2nd QB is worth keeping in realistic lineups (bye/injury cover) |
| 11 | t11_acc2 | accepted config after #8 | +111.0 / +113.7 | — | 4/4 (worst 2024 +35) | new baseline; 66% of drafts beat autopick; all-play 0.58 vs 0.50 |
| 12 | t12_full20b | full_weight default 0.3 → 0.2 (on acc2) | +128.5 / +124.1 | +17.5 (t 4.78); realistic +10.5 (t 4.33); every season positive | 4/4 | **ACCEPT**: hoarding a position past its bench target is nearly worthless; only ~25% of drafts change but they all move the same way. config.yaml updated. |
| 13 | t13_anchor70 | adp_anchor strength 0.5 → 0.7 (on acc2) | +111.7 / +115.5 | +0.7 (t 0.40); touches 1% of drafts | 4/4 | REJECT (no effect): at ECR 0.7 the engine rarely reaches in rounds 1–3 anyway |
| 14 | t14_anchor_r5 | adp_anchor rounds 3 → 5 (on acc2) | +110.8 / +115.6 | −0.1 (t −0.06); touches 3% of drafts | 4/4 | REJECT (no effect); anchor stays {3, 0.5, 24} |
| 15 | t15_acc3 | accepted config after #12 | +128.5 / +124.1 | — | 4/4 (worst 2022 +65) | new baseline; 69% of drafts beat autopick; worst slot +74 |
| 16 | t16_full10 | full_weight default 0.2 → 0.1 (on acc3) | +133.2 / +125.3 | +4.7 (t 1.87); realistic +1.1 (t 0.65); 2022/2023 flat or negative | 4/4 | REJECT (diminishing returns): passes the t-rule on optimal only; realistic gain is nil and the effect is 2024-only. full_weight stays 0.2. |
| 17 | t17_wr110 | pos_weight WR 1.0 → 1.1 (on acc3) | +119.7 / +118.0 | −8.8 (t −1.48); 2023 −31 | 4/4 | REJECT: the earlier WR-shortfall observation does not survive as a weight fix; forcing WRs displaces better value |
| 18 | t18_qb75 | pos_weight QB 0.85 → 0.75 (on acc3) | +119.8 / +119.5 | −8.7 (t −1.33); 2023 −39 | 4/4 | REJECT: further discounting QB hurts (elite QB tiers matter in 2023); try the other direction next |
| 19 | t19_qb100 | pos_weight QB 0.85 → 1.0 (on acc3) | +118.6 / +116.1 | −9.9 (t −1.84) | 4/4 | REJECT: with #18 this brackets QB — 0.85 is a local optimum |
| 20 | t20_te110 | pos_weight TE 1.0 → 1.1 (on acc3) | +113.6 / +114.5 | −14.9 (t −2.93); 2023 −40 | 4/4 | REJECT: over-paying for TE hurts; test 0.9 next |
| 21 | t21_kdst13 | kdst_earliest_round 12 → 13 (on acc3) | +121.2 / +112.7 | −7.3 (t −2.38); realistic −11.5 (t −5.39) | 4/4 | REJECT: holding K/DST later costs realistic points (worse K/DST + no better skill players left); test earlier (11) next |
| 22 | t22_sd5 | adp_sd_default 7 → 5 (on acc3) | +127.5 / +123.5 | −1.0 (t −0.71); touches 4% of drafts | 4/4 | REJECT (no effect): most players carry per-player FFC sd anyway |
| 23 | t23_kdst11 | kdst_earliest_round 12 → 11 (on acc3) | +127.3 / +127.8 | −1.2 (t −0.42); realistic +3.7 (t 2.05) | 4/4 | REJECT (mixed): with #21 this brackets K/DST timing — round 12 stays |
| 24 | t24_te90 | pos_weight TE 1.0 → 0.9 (on acc3) | +125.8 / +122.3 | −2.7 (t −0.78) | 4/4 | REJECT: with #20 TE 1.0 is bracketed |
| 25 | t25_bye10 | bye_penalty_pct 0.05 → 0.10 (on acc3) | +124.4 / +122.3 | −4.1 (t −1.24) | 4/4 | REJECT: a stronger bye penalty costs value; test 0.02 next |
| 26 | t26_urg150 | starter_urgency 1.25 → 1.5 (on acc3) | +131.9 / +126.5 | +3.5 (t 2.61); realistic +2.3 (t 2.13); every season positive; touches 6% of drafts | 4/4 | **ACCEPT** (small, consistent): pushing open starters harder when spare picks run low fills lineups with better players. config.yaml updated. |
| 27 | t27_acc4 | accepted config after #26 | +131.9 / +126.5 | — | 4/4 (worst 2022 +68) | new baseline; 70% of drafts beat autopick |
| 28 | t28_urg200 | starter_urgency 1.5 → 2.0 (on acc4) | +131.4 / +126.3 | −0.6 (t −1.12); touches 3% | 4/4 | REJECT (no effect): 1.5 is enough |
| 29 | t29_spare3 | starter_urgency_spare 2 → 3 (on acc4) | +129.9 / +126.8 | −2.1 (t −1.31) | 4/4 | REJECT: starting the push a pick earlier does not help |
| 30 | t30_bye02 | bye_penalty_pct 0.05 → 0.02 (on acc4) | +129.3 / +119.5 | −2.7 (t −0.44); realistic −6.9 (t −1.43); 2024 −28 | 4/4 | REJECT: with #25 the bye penalty is bracketed at 0.05 |
| 31 | t31_flex100 | flex_weight 0.9 → 1.0 (on acc4) | +130.7 / +122.4 | −1.3 (t −0.44); realistic −4.1 (t −1.50) | 4/4 | REJECT: a flex-filling pick is worth a little less than a dedicated starter; 0.9 stays |
| 32 | t32_rbbench4 | bench_targets RB 3 → 4 (on acc4) | +128.6 / +123.5 | −3.3 (t −1.71) | 4/4 | REJECT: a 4th bench RB is not worth 0.8 weight |
| 33 | t33_wrbench4 | bench_targets WR 3 → 4 (on acc4) | +130.2 / +123.4 | −1.7 (t −1.26); realistic −3.0 (t −2.44) | 4/4 | REJECT: same for WR |
| 34 | t34_kdst80 | pos_weight K/DST 0.6 → 0.8 (on acc4) | +129.8 / +126.4 | −2.2 (t −1.66) | 4/4 | REJECT: K/DST are already taken at the right time; extra weight only pulls them earlier |
| 35 | t35_rbbench2 | bench_targets RB 3 → 2 (on acc4) | +142.1 / +131.3 | +10.2 (t 3.02); realistic +4.8 (t 1.57); 2022 +18, 2025 +25, 2024 −6 | 4/4 | **ACCEPT**: two bench RBs is the right depth target; the 3rd was crowding out better value elsewhere. config.yaml updated. |
| 36 | t36_wrbench2 | bench_targets WR 3 → 2 (on acc4) | +133.2 / +131.3 | +1.3 (t 0.43); realistic +4.9 (t 2.06) | 4/4 | mixed; re-test on top of #35 |
| 37 | t37_anchor0 | adp_anchor strength 0.5 → 0 (remove) (on acc4) | +130.0 / +122.7 | −1.9 (t −0.68); realistic −3.8; 2024 −19 realistic | 4/4 | REJECT (keep the anchor): small but it protects the McCaffrey-type season |
| 38 | t38_acc5 | accepted config after #35 | +142.1 / +131.3 | — | 4/4 (worst 2024 +71) | new baseline; 72% of drafts beat autopick; all-play 0.60 vs 0.50; worst slot +83 |
| 39 | t39_wrbench2b | bench_targets WR 3 → 2 (on acc5) | +138.5 / +138.4 | −3.6 (t −1.02); realistic +7.3 (t 2.96) | 4/4 | REJECT (mixed, judgment call): realistic lineups like it, hindsight-optimal lineups do not; kept WR 3 to stay consistent with the rule. Worth revisiting if realistic becomes the primary metric. |
| 40 | t40_rbbench1 | bench_targets RB 2 → 1 (on acc5) | +132.8 / +126.3 | −9.3 (t −1.75) | 4/4 | REJECT: with #35 RB bench is bracketed at 2 |
| 41 | t41_tebench0 | bench_targets TE 1 → 0 (on acc5) | +135.1 / +128.3 | −7.0 (t −1.76) | 4/4 | REJECT: one backup TE is worth having |
| 42 | t42_ecr75 | ecr_weight 0.7 → 0.75 (on acc5) | +137.8 / +130.1 | −4.3 (t −0.91); 2023 −18 | 4/4 | REJECT |
| 43 | t43_ecr65 | ecr_weight 0.7 → 0.65 (on acc5) | +142.7 / +129.0 | +0.6 (t 0.14); realistic −1.8 | 4/4 | REJECT (flat): 0.7 confirmed as the ECR peak on the final config |
| 44 | t44_rb110 | pos_weight RB 1.0 → 1.1 (on acc5) | +132.9 / +123.4 | −9.2 (t −1.76); 2024 −20 | 4/4 | REJECT: no position wants a thumb on the scale beyond QB 0.85 and K/DST 0.6 |
| 45 | t45_win12 | adp_anchor window 24 → 12 (on acc5) | +138.9 / +131.2 | −3.2 (t −1.10); 2025 −18 | 4/4 | REJECT: a sharper anchor over-penalises modest reaches |

## Result

> **Note, December 2026:** every number below comes from the same 2022–2025 seasons the weights were tuned on.
> On 2021, which was not used for tuning, the final config did not beat autopick (47% of 180 paired drafts,
> −30 points). See the README.

Final accepted config (`config.yaml`), changed from the start of the loop:

| weight | start | final | evidence |
|---|---|---|---|
| ecr_weight | 0.5 | **0.7** | #1/#3/#4/#8/#42/#43: clear hump peaking at 0.7 |
| full_weight.default | 0.4 | **0.2** | #6, #12 (both t > 2); 0.1 (#16) adds nothing |
| starter_urgency | 1.25 | **1.5** | #26 (t 2.6); 2.0 (#28) adds nothing |
| bench_targets.RB | 3 | **2** | #35 (t 3.0); 1 (#40) and 4 (#32) both worse |
| unchanged after bracketing | adp_anchor {3, 0.5, 24}, bench_weight 0.8, pos_weight {QB .85, K/DST .6, others 1.0}, bench_targets {QB 1, WR 3, TE 1}, kdst_earliest_round 12, bye_penalty_pct 0.05, starter_urgency_spare 2, flex_weight 0.9, adp_sd_default 7 | | each tested in both directions (see rows) |

Before vs after, same 240 paired drafts (2022–2025, 12 slots, seeds 1–5), assistant minus its autopick twin:

| metric | start (t00_base) | final (t38_acc5) |
|---|---|---|
| season points vs autopick, optimal lineups | +81.8 | **+142.1** |
| season points vs autopick, realistic lineups | +87.7 | **+131.3** |
| drafts where the assistant beats autopick | 60.4% | **72.1%** |
| all-play win % (autopick = 0.50) | 0.56 | **0.60** |
| worst season | 2024: −21 | 2024: **+71** (every season ≥ +70) |
| worst draft slot | +25 (12/12 positive) | **+83** (12/12 positive) |
| mean league rank of 12 (autopick 6.5) | 4.6 | **4.1** |

For scale: a 12-team league median team scores ~2010 points over weeks 1–17, so +142 is about 7% more points than
the same slot autopicking, and the assistant's paired improvement over its own starting weights is +60 points
(sum of accepted paired diffs: 8.4 + 20.7 + 17.5 + 3.5 + 10.2).

## Limitations (why the number cannot be pushed much further with weights alone)

1. **The edge is information, not weights.** With market-implied projections and no ECR the engine ties autopick
   (+2). Almost all of the gain comes from letting expert consensus in (ECR 0.7) and from roster-construction
   rules that autopick lacks. The remaining dials move results by single digits, and every one is now bracketed
   (worse in both directions) at the 240-pair resolution (SE ≈ 3–10 points per paired test).
2. **Projection proxy.** Past seasons have no free preseason projections; the backtest uses ADP-implied points.
   On Sunday the projections are ESPN's, which are richer, so the true best `ecr_weight` against ESPN projections
   may be lower than 0.7. Treat 0.7 as an upper bound and 0.5–0.7 as the sensible band.
3. **Opponent model.** Opponents are an ADP-following emulation of ESPN autopick; real leagues have humans who reach
   for QBs and TEs earlier and take K/DST later, which changes what survives to your pick.
4. **Busts are not predictable from these inputs.** 2024 is the weakest season in every configuration because the
   consensus #1 (McCaffrey) played four games; no weight on rank, projection or ADP avoids that. Injury/age
   discounts would need new inputs, not new weights.
5. **Optimal vs realistic disagreement.** Two candidates (#23 K/DST 11, #39 WR bench 2) improved realistic
   lineups (t ≈ 2–3) but not hindsight-optimal ones. They were rejected under the rule as written; if you care most
   about points a manager would actually score, both are reasonable to adopt (+4 and +7 realistic).
6. **Sample.** 4 seasons × 12 slots × 5 seeds. Differences under ~10 points per season are within noise; the
   accepted changes are the ones that cleared it.
