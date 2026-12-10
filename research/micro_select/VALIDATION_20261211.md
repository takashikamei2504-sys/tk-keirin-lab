# Micro Select research checkpoint, 2026-12-11 JST

Paper-only research; no wagering, production changes, scheduling, or automatic promotion.

## Verified in this session

- audit.py Git blob 4ec5dbee952b740068d757f97f30d3e040823b89 matches the local Python source byte-for-byte.
- test_audit.py Git blob 93968d11d33f1851bdead9d208979c0b4fe619ae matches the executed test source byte-for-byte.
- All 8 unittest tests passed locally using synthetic fixtures, including boundary values, date split, zero stake, duplicate IDs, inconsistent settlement, high-payout exclusion, and CLI no-overwrite behavior.
- The real 648-race data was previously independently recomputed in JavaScript. Full real-data Python CLI execution is not established by the synthetic tests.
- The new class_diagnostic_20261211.json reproduces the 1,017-race source summary exactly by reconciling all 24 class aggregates (race count, hit count, stake and payout). It retains the source Git blob and time.

## Class diagnostic

| Group | Races | Hits | Hit rate | ROI |
|---|---:|---:|---:|---:|
| Challenge | 211 | 127 | 60.19% | 82.46% |
| A excluding Challenge | 501 | 267 | 53.29% | 76.74% |
| S | 305 | 167 | 54.75% | 89.40% |

Retrospective, not a selection rule. The source aggregate does not support class-by-day, matched odds/class cross-tabs, or class-level largest-payout removal. No class is deemed profitable from this evidence.

## Independent research prerequisites

1. Use only fresh dates after this research checkpoint; target 2026-12-12 onward once a verifiable pre-decision record mechanism is operational. No backfill into the prospective cohort.
2. Preserve original race identity, protocol/model/engine version, plan digest, pre-decision timestamp, complete odds quote digest, and source class; record missing inputs and exclusions rather than imputing post-race.
3. Treat the previously explored stake band only as a preregistered comparator after it is frozen; separately measure class differences descriptively. Never optimize on a holdout then report it as independent.
4. Maintain a common eligible denominator for paired comparisons and track both selected and unselected races, with missing data distinguished from intentional abstention. Compare coverage, hit rate, ROI, net, drawdown, and same-race high-payout exclusions, with uncertainty by date. Record exact decision order for drawdown.
5. Review only after at least 28 distinct days and 1,000 matched eligible races, without automatic promotion. Insufficient coverage or data integrity prevents review. No profitability guarantee.
6. Actual independent collection is not connected by this checkpoint. A new capture/verification mechanism, actual end-to-end tests and an explicit human adoption decision are still necessary.

Local test command: `cd research/micro_select && python -m unittest -v test_audit.py`.
