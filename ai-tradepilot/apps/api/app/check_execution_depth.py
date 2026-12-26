"""Bounded, read-only Upstox depth diagnostics. Never supplies quotes to paper execution."""

import sys
from datetime import UTC, datetime
from decimal import Decimal
from time import monotonic

from google.protobuf.message import DecodeError
from websockets.exceptions import WebSocketException

from app.brokers.base import INDEX_KEYS, IST, ProviderError
from app.brokers.upstox.client import UpstoxClient
from app.brokers.upstox.feed import FeedResponse, connect_feed, subscribe
from app.brokers.upstox.provider import UpstoxProvider, milliseconds
from app.config import Settings


def valid_top(bid, ask, bid_size, ask_size, tick):
    # The wire uses doubles. Accept binary serialization residue only.
    def on_grid(price):
        if not price.is_finite() or price <= 0:
            return False
        units = price / tick
        return abs(units - units.to_integral_value()) <= Decimal("0.00000001")

    return (
        on_grid(bid)
        and on_grid(ask)
        and bid <= ask
        and type(bid_size) is int
        and type(ask_size) is int
        and bid_size > 0
        and ask_size > 0
    )


def stamp(value):
    try:
        return milliseconds(value).astimezone(IST).isoformat() if value > 0 else None
    except (OverflowError, ValueError, OSError):
        return None


def describe_top(contract, bid, ask, bid_size, ask_size):
    valid = valid_top(bid, ask, bid_size, ask_size, contract.tick_size)
    spread = f"{(ask - bid) * 20000 / (ask + bid):.2f} bps" if valid else "unavailable"
    return (
        f"bid={bid} x {bid_size} ask={ask} x {ask_size} "
        f"lot={contract.lot_size} tick=INR {contract.tick_size} spread={spread} "
        f"book={'valid' if valid else 'invalid'} "
        f"one_lot_displayed={valid and min(bid_size, ask_size) >= contract.lot_size}"
    )


def observe_socket(provider, contracts, emit=print, *, connect=connect_feed, clock=monotonic):
    """Print connection-local observations. Every invocation starts with no book state."""
    seen = {}
    with connect(provider.authorize_stream()) as socket:
        subscribe(socket, keys=contracts, mode="full")
        deadline = clock() + 5
        for _ in range(400):
            remaining = deadline - clock()
            if remaining <= 0:
                break
            try:
                frame = socket.recv(timeout=remaining)
            except TimeoutError:
                break
            if not isinstance(frame, bytes):
                continue
            response = FeedResponse()
            try:
                response.ParseFromString(frame)
            except DecodeError:
                continue
            if response.type not in (0, 1):
                continue
            for key in contracts.keys() & response.feeds.keys():
                market = response.feeds[key].fullFeed.marketFF
                levels = market.marketLevel.bidAskQuote
                if not levels:
                    continue
                level = levels[0]
                raw = level.bidP, level.askP, level.bidQ, level.askQ
                top = Decimal(str(raw[0])), Decimal(str(raw[1])), raw[2], raw[3]
                previous = seen.get(key)
                category = "first-book" if previous is None else "changed-book"
                if raw == previous:
                    continue
                seen[key] = raw
                emit(
                    f"{key} {category} type={response.type} "
                    f"currentTs={stamp(response.currentTs)} last_trade={stamp(market.ltpc.ltt)} "
                    f"exchange_depth_timestamp=unavailable {describe_top(contracts[key], *top)}"
                )
    return set(seen)


def run(provider, now):
    print(
        f"NFO session at {now.astimezone(IST).isoformat()}: "
        f"{'open' if provider.session(now, 'NFO') else 'closed'}"
    )
    contracts = {}
    master = provider.instruments()
    for index, underlying in INDEX_KEYS.items():
        mark = provider.quote(underlying).price
        options = [
            contract
            for contract in master
            if contract.underlying_key == underlying
            and contract.option_side == "CE"
            and contract.expiry
            and contract.expiry >= now.astimezone(IST).date()
            and contract.strike is not None
        ]
        if not options:
            raise ProviderError("missing_contract")
        contract = min(
            options, key=lambda item: (item.expiry, abs(item.strike - mark), item.strike)
        )
        key = contract.provider_key
        contracts[key] = contract
        print(f"{index}: {contract.symbol} ({key})")
        data, _ = provider.client.api("/v3/market-quote/quotes", params={"instrument_key": key})
        rows = data.values() if isinstance(data, dict) else []
        row = next(
            (
                item
                for item in rows
                if isinstance(item, dict) and item.get("instrument_token") == key
            ),
            {},
        )
        try:
            bid, ask = row["depth"]["buy"][0], row["depth"]["sell"][0]
            top = (
                Decimal(str(bid["price"])),
                Decimal(str(ask["price"])),
                bid["quantity"],
                ask["quantity"],
            )
            book = describe_top(contract, *top)
        except (KeyError, TypeError, IndexError, ArithmeticError):
            book = "book=unavailable"
        print(
            f"REST response_generated_at={row.get('timestamp')} "
            f"last_trade={stamp(int(row.get('last_trade_time') or 0))} "
            f"exchange_depth_timestamp=unavailable {book}"
        )
    for attempt in (1, 2):
        try:
            seen = observe_socket(provider, contracts)
            print(f"WebSocket connection {attempt}: {len(seen)}/{len(contracts)} option books")
        except (OSError, ValueError, WebSocketException):
            print(f"WebSocket connection {attempt}: disconnected")
    print("Execution depth remains unverified. No paper order requested.")


def main():
    settings = Settings()
    token = settings.upstox_analytics_token
    if settings.market_provider != "upstox" or not token or not token.get_secret_value():
        print("Select Upstox and configure the backend Analytics Token.")
        return 1
    provider = UpstoxProvider(UpstoxClient(token.get_secret_value()))
    try:
        run(provider, datetime.now(UTC))
    except ProviderError as error:
        print(f"Read-only diagnostic failed: {error.code}")
        return 1
    finally:
        provider.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
