from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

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
    Quote,
    Source,
)


class OfflineProvider:
    source: Source = "offline"

    def instruments(self) -> list[InstrumentMetadata]:
        records = []
        for index, key in INDEX_KEYS.items():
            records.append(InstrumentMetadata(provider_key=key, symbol=key.split("|")[1]))
            for contract_side in ("CE", "PE"):
                records.append(
                    InstrumentMetadata(
                        provider_key=f"DEMO|{index}|{contract_side}",
                        symbol=f"Demo {index} {contract_side}",
                        underlying_key=key,
                        expiry=date(2025, 1, 30),
                        strike=Decimal(24000 if index == "nifty" else 50000),
                        option_side=contract_side,
                        lot_size=25,
                        tick_size=Decimal("0.05"),
                    )
                )
        return records

    def quote(self, key: str) -> Quote:
        timestamp = datetime(2025, 1, 6, 9, 15, tzinfo=IST)
        return Quote(
            instrument_key=key,
            price=self.candles(key, "5m", timestamp)[-1].close,
            observed_at=timestamp,
            received_at=datetime.now(UTC),
        )

    def candles(self, key: str, interval: Interval, now: datetime) -> list[Candle]:
        step = MINUTES[interval]
        initial = datetime(2025, 1, 6, 9, 15, tzinfo=IST)
        base = 24000 if key == INDEX_KEYS["nifty"] else 50000
        rows = []
        for index in range(45):
            day, bar = divmod(index, 375 // step)
            price = Decimal(base + (index * 17 % 83) + (step * 2))
            close = price + Decimal((index * 13 % 25) - 12)
            rows.append(
                Candle(
                    received_at=now,
                    observed_at=initial + timedelta(days=day + 2 * (day // 5), minutes=bar * step),
                    open=price,
                    high=max(price, close) + 5,
                    low=min(price, close) - 5,
                    close=close,
                    volume=100 + index * 7,
                )
            )
        return rows

    def options(self, key: str, expiry: date) -> OptionSnapshot:
        legs = [
            item
            for item in self.instruments()
            if item.underlying_key == key and item.expiry == expiry
        ]
        if not legs:
            return OptionSnapshot(rows=[], received_at=datetime.now(UTC))
        return OptionSnapshot(
            received_at=datetime.now(UTC),
            rows=[
                OptionRow(
                    strike=legs[0].strike,
                    call=OptionLeg(
                        instrument_key=legs[0].provider_key,
                        bid=Decimal("99.50"),
                        ask=Decimal("100.00"),
                        open_interest=Decimal(250),
                    ),
                    put=OptionLeg(
                        instrument_key=legs[1].provider_key,
                        bid=Decimal("79.50"),
                        ask=Decimal("80.00"),
                        open_interest=Decimal(200),
                    ),
                )
            ],
        )

    def session(self, now: datetime, exchange: str = "NSE") -> bool:
        return False

    def close(self) -> None:
        pass
