# AI research plan

Inventory licensed data covering approximately 2016–2025, with availability and missing segments recorded by symbol and interval. Keep index candles and options contract observations in distinct datasets. Label synthetic examples and exclude them from measured performance.

Start with rule-based EMA/VWAP and regime-aware strategies. Compute features on completed observations and record their availability timestamps. Backtest chronologically with spread, slippage, fees, and walk-forward evaluation. Keep the final evaluation period isolated from parameter selection. Report drawdown, expectancy, net return, and insufficient sample sizes.

Add XGBoost and LightGBM experiments after a baseline exists. Track dataset and feature versions, parameters, timestamps, calibration, and artifacts with MLflow. Inference returns evidence and uncertainty. Strategy selection and deterministic risk approval remain separate. The Ollama analyst retrieves timestamped records and cites its evidence. Phase 1 shows scripted research examples and a synthetic chart.
