# Micro Value validation protocol (2026-12-04 JST)

Research only. No automatic promotion, real betting, or production changes.

## Historical development cohort
2026-11-29 to 2026-12-03; 288 matched races, 4,647 original candidates. One calibration-ineligible race excluded. The original allocation ROI was 86.0153%, equal-unit original candidates ROI 86.8195%, and A odds ROI 92.9545%. These are retrospective comparisons, not independently validated performance.

Run 47150443859: candidate-plus-outside-class race log loss: MARKET 2.06320666; VALUE FUSION 2.03135916; TWO-STAGE FUSION 2.03565880. Five days only. Model choice based on these results is exploratory.

Run 47207310837: retrospective paper replay, results pending when this protocol was written.

## Independent holdout
- Reserve dates from 2026-12-04 onward; do not use their outcomes to choose the probability-model weights, bins, or paper policies for this holdout.
- Fixed primary probability comparator: 50:50 coherent VALUE FUSION and MARKET. Secondary: TWO-STAGE FUSION. No post-hoc winner selection on this period.
- Train calibration using only prior dates whose final results were observed before the test day starts in JST. Freeze the model version and research rule identity before each prediction; any revision starts a new separately identified evaluation.
- Require identity-matched complete pre-close odds, selected as of the fixed ten-minute decision cutoff. Retain original timestamps and hashes. Exclude ambiguous settlements and record reasons.
- Report coverage and daily/aggregate paired log loss and Brier score, including outside-candidate category. These metrics do not establish profitability.
- Historical paper-policy rules are exploratory; independent profitability evaluation requires prospectively persisted predictions and settlement after the race, not retrospective reconstruction.
- Review after at least 28 distinct evaluation days and 200 eligible races. Report uncertainty, daily variation, and results excluding the highest payout. No automatic adoption.
- The current research branch is pinned to its historical data snapshot; fresh holdout data must be supplied separately. This document alone does not enable scheduling or prospective prediction.
