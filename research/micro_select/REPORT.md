# Micro Select v0 research (2026-12-11 JST)

Paper only. No wagering, scheduling, deployment, or automatic adoption. Main and existing Micro/Value remain unchanged.

Source: data/mrt_odds/A_evaluation/latest.json checked 2026-12-10 09:58:12 UTC, 648 matched races (Nov 29–Dec 9). All race IDs and settlement arithmetic/flags checked with no discrepancies. Existing forward score: 1,017 races, original 55.16% hits, 81.72% ROI. Expanding third/pair/both candidates reduces ROI to 80.59/80.40/79.22%. Different cohort from the following comparison.

## First exploratory comparison

| Method | Races | Hits | Gami | Stake | Payout | ROI | Excluding largest payout race |
|---|---:|---:|---:|---:|---:|---:|---:|
| A original | 648 | 359 | 159 | 6480000 | 5328650 | 82.23% | 81.07% |
| A odds | 648 | 242 | 23 | 5246600 | 4529950 | 86.34% | 84.89% |
| Original outside mid band | 257 | 145 | 61 | 2570000 | 2268460 | 88.27% | 85.47% |
| A odds outside mid band | 257 | 94 | 6 | 2091600 | 1935420 | 92.53% | 89.07% |

Mid band is A_odds pre-race plan stake 7000–8999 yen per race. It is an exploratory proxy for the characteristics of the existing odds adjustment, not a standalone probability estimate. This band was identified after observing the available results. It is not a validated or deployable decision rule.

| Period | Races (all / outside band) | A odds all | A odds outside band | Outside band excluding largest payout |
|---|---:|---:|---:|---:|
| Nov 29–Dec 3 | 289 / 110 | 93.69% | 102.08% | 93.79% |
| Dec 4–9 | 359 / 147 | 80.56% | 85.75% | 79.70% |

Both intervals were already observed. Neither is an independent holdout. No method establishes profitability. Do not select new thresholds on subsequent observed results and describe them as prospective evidence.

## Next research stage

Freeze any prospective rule identity before its evaluation window, maintain same-race matched comparators, use only immutable odds plans made before the decision cutoff and verify identity, source hashes and timestamps. Include all eligible races in coverage denominators and record exclusions; report no selection separately from missing information. Distinguish the original, odds-only, race-level filtering alone and combined variants. Compare profit, ROI, coverage, hit rate, losing streak, drawdown and ROI excluding the largest payout race. Report by day, race class and field size, with day-block uncertainty. Minimum review target: 28 independent days and 1,000 matched eligible races; no promotion unless independently reviewed and explicitly approved. No real betting or automated adoption.

Reproduction: python research/micro_select/audit.py --input data/mrt_odds/A_evaluation/latest.json --out /tmp/micro_select.json

The numerical results above were recomputed independently with JavaScript directly from the GitHub JSON. Python CLI execution has not yet been verified in this environment.
