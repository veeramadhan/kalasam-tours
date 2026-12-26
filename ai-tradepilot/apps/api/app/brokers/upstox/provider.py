from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import quote, urlsplit

from app.brokers.base import (
    INDEX_KEYS,
    IST,
    MINUTES,
    Candle,
    InstrumentMetadata,
    Interval,
    OptionLeg,
    OptionRow,
    OptionSnapshot,
    ProviderError,
    Quote,
    Source,
)
from app.brokers.upstox.client import UpstoxClient


def milliseconds(value) -> datetime:
    return datetime.fromtimestamp(int(value) / 1000, UTC)


class UpstoxProvider:
    source: Source = "upstox"

    def __init__(self, client: UpstoxClient):
        self.client = client

    def close(self):
        self.client.close()

    def instruments(self) -> list[InstrumentMetadata]:
        indexes = set(INDEX_KEYS.values())
        records = {}
        try:
            for row in self.client.master():
                key = row["instrument_key"]
                parent = row.get("underlying_key")
                if key in indexes:
                    instrument = InstrumentMetadata(provider_key=key, symbol=row["trading_symbol"])
                elif (
                    parent in indexes
                    and row.get("segment") == "NSE_FO"
                    and (side := row.get("instrument_type")) in ("CE", "PE")
                ):
                    instrument = InstrumentMetadata(
                        provider_key=key,
                        symbol=row["trading_symbol"],
                        underlying_key=parent,
                        expiry=milliseconds(row["expiry"]).astimezone(IST).date(),
                        strike=row["strike_price"],
                        option_side=side,
                        lot_size=row["lot_size"],
                        # Upstox NSE option master increments are in paise.
                        tick_size=Decimal(str(row["tick_size"])) / 100,
                    )
                else:
                    continue
                records[key] = instrument
        except (
            TypeError,
            KeyError,
            ValueError,
            AttributeError,
            OverflowError,
            OSError,
            ArithmeticError,
        ):
            raise ProviderError("malformed_response") from None
        if not indexes <= records.keys():
            raise ProviderError("missing_data")
        return list(records.values())

    def quote(self, key: str) -> Quote:
        data, received = self.client.api(
            "/v3/market-quote/quotes", params={"instrument_key": key}, ttl=3
        )
        try:
            if not isinstance(data, dict):
                raise TypeError
            item = data.get(key.replace("|", ":", 1))
            if item is None:
                item = next(
                    (row for row in data.values() if row.get("instrument_token") == key), None
                )
            if item is None:
                raise ProviderError("missing_data")
            if item.get("instrument_token", key) != key:
                raise ValueError
            return self.quote_item(key, item, received)
        except (TypeError, KeyError, ValueError, AttributeError, OverflowError, OSError):
            raise ProviderError("malformed_response") from None

    @staticmethod
    def quote_item(key, item, received):
        last = item.get("last_trade_time")
        stamp = None
        try:
            value = item["timestamp"]
            parsed = milliseconds(value) if str(value).isdigit() else datetime.fromisoformat(value)
            if parsed.utcoffset() is not None:
                stamp = parsed
        except (TypeError, ValueError, KeyError, OverflowError, OSError):
            pass
        raw_depth = item.get("depth")
        depth = None
        if isinstance(raw_depth, dict):
            levels = {"buy": [], "sell": []}
            for side, valid in levels.items():
                book = raw_depth.get(side)
                if not isinstance(book, list):
                    continue
                for level in book[:5]:
                    try:
                        price, quantity = Decimal(str(level["price"])), int(level["quantity"])
                        if price.is_finite() and price > 0 and quantity > 0:
                            valid.append({"price": str(price), "quantity": quantity})
                    except (TypeError, ValueError, KeyError, InvalidOperation, OverflowError):
                        continue
            if any(levels.values()):
                depth = levels
        return Quote(
            instrument_key=key, price=item["last_price"], received_at=received,
            observed_at=milliseconds(last) if last and int(last) > 0 else None,
            depth=depth, depth_observed_at=stamp if depth else None,
        )

    def intraday_window(
        self, key: str, interval: Interval, *, cache_date=None, min_requested_at=None
    ):
        unit, step = ("hours", 1) if interval == "1h" else ("minutes", MINUTES[interval])
        base = f"{quote(key, safe='')}/{unit}/{step}"
        data, received = self.client.api(
            f"/v3/historical-candle/intraday/{base}", ttl=15, cache_date=cache_date,
            min_requested_at=min_requested_at,
        )
        if not isinstance(data, dict) or not isinstance(data.get("candles"), list):
            raise ProviderError("malformed_response")
        return data["candles"], received

    def historical_window(
        self, key: str, interval: Interval, start: date, end: date, *, ttl: int = 0,
        min_requested_at=None,
    ):
        unit, step = ("hours", 1) if interval == "1h" else ("minutes", MINUTES[interval])
        base = f"{quote(key, safe='')}/{unit}/{step}"
        data, received = self.client.api(
            f"/v3/historical-candle/{base}/{end}/{start}", ttl=ttl,
            min_requested_at=min_requested_at,
        )
        if not isinstance(data, dict) or not isinstance(data.get("candles"), list):
            raise ProviderError("malformed_response")
        return data["candles"], received

    def candle_history(self, key, interval, start, end, expected_at):
        raw, received = self.historical_window(
            key, interval, start, end, ttl=45, min_requested_at=expected_at
        )
        return self.parse_candles(raw, received, interval, None)

    def candle_intraday(self, key, interval, day, expected_at):
        raw, received = self.intraday_window(
            key, interval, cache_date=day, min_requested_at=expected_at
        )
        return self.parse_candles(raw, received, interval, None)

    def candles(self, key: str, interval: Interval, now: datetime) -> list[Candle]:
        day = now.astimezone(IST).date()
        start = day - timedelta(days=7)
        raw, received = self.historical_window(key, interval, start, day, ttl=45)
        return self.parse_candles(raw, received, interval, now)

    def intraday_candles(self, key: str, interval: Interval, now: datetime) -> list[Candle]:
        raw, received = self.intraday_window(key, interval)
        return self.parse_candles(raw, received, interval, now)

    @staticmethod
    def parse_candles(raw, received, interval, now):
        try:
            records = {}
            for row in raw:
                if not isinstance(row, list) or len(row) < 5:
                    raise TypeError
                candle = Candle(
                    observed_at=row[0],
                    received_at=received,
                    open=row[1],
                    high=row[2],
                    low=row[3],
                    close=row[4],
                    volume=row[5] if len(row) > 5 else None,
                )
                if now is None or candle.observed_at + timedelta(minutes=MINUTES[interval]) <= now:
                    prior = records.get(candle.observed_at)
                    if prior is not None and prior != candle:
                        raise ValueError("Conflicting observed candle")
                    records[candle.observed_at] = candle
            ordered = sorted(records.values(), key=lambda candle: candle.observed_at)
            return ordered if now is None else ordered[-200:]
        except (TypeError, KeyError, ValueError):
            raise ProviderError("malformed_response") from None

    def options(self, key: str, expiry: date) -> OptionSnapshot:
        rows, received = self.client.api(
            "/v2/option/chain",
            params={"instrument_key": key, "expiry_date": expiry.isoformat()},
            ttl=12,
        )
        try:
            if not isinstance(rows, list):
                raise TypeError
            result = {}
            for row in rows:
                if row["underlying_key"] != key or row["expiry"] != expiry.isoformat():
                    raise ValueError
                contract = OptionRow(
                    strike=row["strike_price"],
                    call=option_leg(row.get("call_options")),
                    put=option_leg(row.get("put_options")),
                )
                if contract.call or contract.put:
                    result[contract.strike] = contract
            return OptionSnapshot(
                received_at=received, rows=sorted(result.values(), key=lambda row: row.strike)
            )
        except (TypeError, KeyError, ValueError, AttributeError):
            raise ProviderError("malformed_response") from None

    def session(self, now: datetime, exchange: str = "NSE") -> bool:
        return any(start <= now < end for start, end in self.session_windows(now, exchange))

    def session_windows(self, now: datetime, exchange: str) -> list[tuple[datetime, datetime]]:
        date_ist = now.astimezone(IST).date()
        data, _ = self.client.api(f"/v2/market/timings/{date_ist}", ttl=480)
        try:
            if not isinstance(data, list):
                raise TypeError
            intervals = [
                (milliseconds(row["start_time"]), milliseconds(row["end_time"]))
                for row in data
                if row["exchange"] == exchange
            ]
            if any(
                end <= start or start.astimezone(IST).date() != date_ist for start, end in intervals
            ):
                raise ValueError
            return intervals
        except (TypeError, KeyError, ValueError, OverflowError, OSError):
            raise ProviderError("malformed_response") from None

    def authorize_stream(self) -> str:
        data, _ = self.client.api("/v3/feed/market-data-feed/authorize")
        try:
            uri = data["authorized_redirect_uri"]
            url = urlsplit(uri)
            if (
                url.scheme != "wss"
                or not url.hostname
                or not url.hostname.endswith(".upstox.com")
                or url.username
                or url.password
                or url.port not in (None, 443)
                or not url.query
            ):
                raise ValueError
            return uri
        except (KeyError, TypeError, ValueError):
            raise ProviderError("malformed_response") from None


def option_leg(value: dict | None) -> OptionLeg | None:
    if value is None:
        return None
    market = value.get("market_data") or {}
    greeks = value.get("option_greeks") or {}
    return OptionLeg(
        instrument_key=value["instrument_key"],
        last_price=market.get("ltp"),
        bid=market.get("bid_price"),
        ask=market.get("ask_price"),
        open_interest=market.get("oi"),
        volume=market.get("volume"),
        iv=greeks.get("iv"),
        delta=greeks.get("delta"),
        gamma=greeks.get("gamma"),
        theta=greeks.get("theta"),
        vega=greeks.get("vega"),
    )
