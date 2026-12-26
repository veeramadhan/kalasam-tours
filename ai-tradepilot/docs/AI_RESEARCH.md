# Phase 6 index signal research

AI Signals fits majority-class, multinomial logistic regression, XGBoost, and LightGBM classifiers to completed NIFTY and BANK NIFTY candles. It supports 5m, 15m and 1h windows with 1, 3 or 5 candle targets. Dataset preparation reuses the verified Upstox archive synchronizer and reports missing or rejected sessions. The maximum date span is 366 calendar days. A dataset needs 35 complete sessions, at least 120 usable labels, and enough rows in every evaluation period. Specific higher-timeframe or longer-horizon configurations can need substantially more sessions to warm up and populate each period.

## Features and labels

Schema 1 contains 31 features from completed candles. These cover returns at 1/3/5/10 lags, EMA 9/20/50/200 and SMA20 relationships, RSI14, MACD and signal/histogram, ATR14, Bollinger position and width, trailing 20-return volatility and momentum, candle body and wick ratios, previous-session levels, opening-range position, candle and session gaps, IST minute of day, session progress, and trend and volatility regimes. Required features must be available simultaneously. Data gaps reset causal state. No forward returns, option prices, volume-derived features, or VWAP enter the feature matrix. This data represents the cash index as served by Upstox, with exchange session schedules, rather than a corporate-action-adjusted total-return or constituent dataset.

The label is future close divided by current close, minus one. A positive move above the neutral band is bullish, a negative move below its negative boundary is bearish, and moves within or on the boundaries are neutral. The default band is ±10 basis points. An optional volatility floor is current rolling 20-return volatility times the square root of the horizon. The floor uses information available at the input candle. Labels remain within the same verified NSE session. Feature and candle fingerprints are recorded, and training refuses a dataset whose historical inputs or feature schema changed.

## Training and evaluation

The chronological split allocates approximately 60% of trading sessions to training, 10% to configuration selection, 10% to calibration, and 20% to final holdout. One observed session is embargoed at each boundary. Rows whose labels touch the next boundary are purged. The logistic scaler, class weights, and drift reference use training only. Validation log loss selects up to three candidates per algorithm. Temperature scaling uses a separate chronological calibration segment. Fixed-configuration anchored walk-forward checks are confined to development data. Probabilities and classification metrics are evaluated on untouched held-out rows. Tuning repeatedly after inspecting holdout results can overfit.

Accuracy intervals resample moving blocks of five observed sessions over 250 seeded replicates. Balanced accuracy averages recall over represented classes. Macro F1 uses the three defined classes. Missing precision or recall is reported as unavailable. Multiclass Brier score sums squared errors across all three probabilities. Coverage is reported at maximum calibrated probability ≥0.50. Feature importance uses standardized coefficient magnitudes for logistic regression and gain for tree models. The majority baseline has no importance measure. Models are compared on the same dataset. Cross-index or cross-timeframe comparisons require separately trained scopes.

Where at least ten held-out sessions exist, the Phase 5 opening-range strategy runs unfiltered and with a strictly held-out bullish probability filter at 0.50. The comparison uses modeled index-reference fills, no option prices, and no paper orders. A few trades cannot establish a reliable trading edge.

## Registry and inference

PostgreSQL stores model artifacts as application-generated text with SHA-256 checksums. Majority priors and logistic coefficients/scaler use plain JSON. XGBoost uses native JSON and LightGBM uses its native model string. An outer JSON envelope includes feature schema, field ordering, drift reference, and calibration temperature. No artifact upload, pickle, or user executable is accepted. The registry records package versions. The existing worker lock permits one active training or research job globally. Native fits use two CPU threads and bounded rounds. Cancellation is cooperative between fit operations and before result commit.

All trained versions start as drafts. Approval and deactivation require an authenticated, CSRF-protected action with a reason. One version can be approved per owner, index, timeframe and horizon. The dashboard only requests predictions for its NIFTY 15m three-candle scope and never writes a prediction or an order. Manual inference can record an available prediction. Inference requires the latest expected completed intraday candle inside a verified open session, continuous warm-up data, valid schema and checksum, and sufficient probability. It abstains on detected distribution shift using training 1st/99th percentile bands. Shift checks reject extreme rows or substantial sustained departures across features. These checks are research heuristics with false-positive and false-negative risk. ML approval has no connection to paper risk or execution permissions.

[Upstox V3 intraday candles](https://upstox.com/developer/api-documentation/v3/get-intra-day-candle-data/) · [XGBoost model format](https://xgboost.readthedocs.io/en/stable/tutorials/saving_model.html) · [LightGBM Booster serialization](https://lightgbm.readthedocs.io/en/latest/pythonapi/lightgbm.Booster.html)

## Verified first run

Actual Upstox NIFTY 15m candles from 2025-11-24 through 2026-11-23 supplied 248 complete sessions, 6,180 candles, and 5,020 labels after warm-up and horizon checks. The archive included 117 closed dates and no excluded sessions. The ±10 bps band yielded 1,317 bearish, 2,459 neutral and 1,244 bullish samples. All four draft models share dataset fingerprint `51ff4f576582fe7be7b4e6bbd8c76b3e7e19e8be8c49b2e39dc2185e6ee8a434`. The holdout ran 2026-09-16 through 2026-11-23 with 967 labels over 47 sessions.

| Model | Accuracy | Balanced accuracy | Macro F1 | Log loss | Brier | Coverage ≥0.50 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Majority | 41.26% | 33.33% | 0.195 | 1.118 | 0.681 | 100.00% |
| Logistic | 35.57% | 34.27% | 0.343 | 1.163 | 0.704 | 33.82% |
| XGBoost | 31.02% | 31.00% | 0.309 | 1.171 | 0.713 | 21.30% |
| LightGBM | 30.82% | 30.69% | 0.305 | 1.212 | 0.734 | 34.85% |

Both boosted models underperformed logistic regression on these core metrics. The unfiltered modeled opening-range comparison lost ₹916.75 on 44 trades. The logistic and LightGBM filters lost ₹217.32 on nine trades and ₹148.68 on three trades respectively. XGBoost produced a ₹24.81 gain from one modeled trade. The majority filter produced zero trades. These samples do not establish profitability or eligibility for automatic promotion.
