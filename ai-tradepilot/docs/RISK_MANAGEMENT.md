# Risk management

The initial paper policy starts with ₹10,000, ₹100 maximum planned risk per trade, a ₹200 daily loss threshold, three trades per day, and one open position. It permits long options in whole exchange lots with no leverage or overnight exposure.

Reject stale or incomplete quotes, invalid contracts, excessive spread, failed affordability after fees, quantity below one lot, closed sessions, daily limit breaches, and attempts made during a kill switch. Track limits against committed positions and pending reservations. A stop describes planned risk. Gaps, liquidity, and slippage can increase realized losses.

Include deterministic tests for exact boundaries, concurrency, duplicate delivery, stale timestamps, price gaps, and daily resets using the exchange calendar. Phase 1 settings are browser-local preferences.
