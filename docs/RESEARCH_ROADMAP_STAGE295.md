# Horse Racing Research Roadmap — Stage 2.9.5

- P1: Ranking error attribution — completed.
- P2 evidence audit — completed.
- P2.1: Linked history — completed.
- P2.2: Class proxies — experimental, calibration unsupported.
- P2.3: Chronological horse ratings — research engine built.
- P2.4: Opponent/field-relative context — research engine built.
- P2.5: Challenger V2 with conservative opposition adjustment — offline research engine built.
- P2.6 / P2.6A: Historical backtest and sensitivity — executed, insufficient matched sample.
- P2.6B: Retrospective archived-form Challenger recovery — executed; **replayed != captured**.
- **P2.6C: Expanded original Challenger / opposition Challenger V2 evaluation, fair same-race matched cohorts, independent win/place returns, verified bookmaker terms when available — built; live run pending.**
- P2.7: Prospective V2 capture — next; append-only and original lock unchanged; no promotion.
- P3: Pace/distance/track/weight suitability research — planned.
- P4: Debutants/limited form — planned.

## Decision metrics

Do not optimize win strike rate alone. Evaluate placegetter accuracy, top-3 winner coverage, independent Win/Place returns, fixed $5 Win+$10 Place and $5 each-way strategies, bookmaker price coverage, and matched-race ROI. A $5 PLACE payout can exceed a $3 WIN payout for the same stake; **price alone does not establish EV**. Never substitute unavailable Sportsbet odds or assume actual place terms. Odds remain isolated from ability rankings; profitability analysis after lock. All experiments must be evaluated chronologically, strictly separated by genuine prospective vs retrospective replay, and never overwrite Production.
