# Risk management

The policy starts with ₹10,000 in virtual capital. It permits a maximum ₹100 of planned risk per trade, ₹200 of daily loss, three new entries per trading day, and one simultaneous open position. It permits only long NIFTY and BANK NIFTY CE and PE contracts in whole exchange lots. It requires a stop below the current bid and stops new entries five minutes before session close. There is no leverage, averaging down, automated entry, or naked option selling.

Planned risk is estimated entry cost less modeled stop proceeds, plus the estimated stop-exit charge. Entry and stop prices both include adverse slippage and tick rounding. The engine checks buying power, the per-trade limit, the remaining daily budget, displayed liquidity, book spread and freshness, the instrument master, the current derivatives session, and the kill switch again at submission. A minimum lot that fails a limit is rejected.

Daily P&L is current marked equity minus opening equity for the Asia/Kolkata calendar day. Equity is available cash plus the position valued at its latest verified bid. Opening equity carries the latest previous recorded equity into the day. Incurred charges reduce cash. A daily loss breach latches until the next trading day while exits remain allowed. Stops and loss thresholds cannot guarantee a maximum realized loss during price gaps, illiquidity, or outages.

The authenticated kill switch blocks new entries and cancels pending entry records, if any. Its state, time, and reason persist in PostgreSQL. Clearing it requires an explicit authenticated action with a reason. Neither activation nor release closes a position. The normal exit supervisor remains active while the switch is engaged.
