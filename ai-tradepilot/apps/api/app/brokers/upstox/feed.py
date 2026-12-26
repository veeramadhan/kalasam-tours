"""Wire-compatible subset of Upstox MarketDataFeed.proto for research and diagnostics."""

import json
import logging
from datetime import UTC, datetime
from uuid import uuid4

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from google.protobuf.message import DecodeError
from websockets.sync.client import connect

from app.brokers.base import INDEX_KEYS, Quote
from app.brokers.upstox.provider import milliseconds

# Source: https://assets.upstox.com/feed/market-data-feed/v3/MarketDataFeed.proto
Field = descriptor_pb2.FieldDescriptorProto


def feed_message():
    schema = descriptor_pb2.FileDescriptorProto(name="tradepilot_ltpc.proto", syntax="proto3")

    def message(name, fields):
        record = schema.message_type.add(name=name)
        for number, name, kind in fields:
            field = record.field.add(name=name, number=number)
            if isinstance(kind, int):
                field.type = kind
            else:
                field.type = Field.TYPE_MESSAGE
                field.type_name = "." + kind.removesuffix("[]")
                if kind.endswith("[]"):
                    field.label = Field.LABEL_REPEATED
        return record

    message("LTPC", [(1, "ltp", Field.TYPE_DOUBLE), (2, "ltt", Field.TYPE_INT64)])
    message(
        "Quote",
        [
            (1, "bidQ", Field.TYPE_INT64),
            (2, "bidP", Field.TYPE_DOUBLE),
            (3, "askQ", Field.TYPE_INT64),
            (4, "askP", Field.TYPE_DOUBLE),
        ],
    )
    message("MarketLevel", [(1, "bidAskQuote", "Quote[]")])
    message("MarketFullFeed", [(1, "ltpc", "LTPC"), (2, "marketLevel", "MarketLevel")])
    message("FullFeed", [(1, "marketFF", "MarketFullFeed")])
    message("Feed", [(1, "ltpc", "LTPC"), (2, "fullFeed", "FullFeed")])
    response = message(
        "FeedResponse", [(1, "type", Field.TYPE_INT32), (3, "currentTs", Field.TYPE_INT64)]
    )
    entry = response.nested_type.add(name="FeedsEntry")
    entry.options.map_entry = True
    entry.field.add(name="key", number=1, type=Field.TYPE_STRING)
    entry.field.add(name="value", number=2, type=Field.TYPE_MESSAGE, type_name=".Feed")
    response.field.add(
        name="feeds",
        number=2,
        type=Field.TYPE_MESSAGE,
        type_name=".FeedResponse.FeedsEntry",
        label=Field.LABEL_REPEATED,
    )
    pool = descriptor_pool.DescriptorPool()
    pool.Add(schema)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName("FeedResponse"))


FeedResponse = feed_message()


def decode_quotes(frame: bytes, received: datetime) -> list[Quote]:
    response = FeedResponse()
    try:
        response.ParseFromString(frame)
    except DecodeError:
        return []
    result = []
    for key, feed in response.feeds.items():
        if key not in INDEX_KEYS.values() or not feed.HasField("ltpc"):
            continue
        tick = feed.ltpc
        if tick.ltt <= 0:
            continue
        try:
            result.append(
                Quote(
                    instrument_key=key,
                    price=str(tick.ltp),
                    observed_at=milliseconds(tick.ltt),
                    received_at=received,
                )
            )
        except (ValueError, OverflowError, OSError):
            continue
    return result


quiet = logging.Logger("tradepilot.upstox.websocket", logging.CRITICAL + 1)


def connect_feed(uri: str):
    return connect(
        uri, open_timeout=4, close_timeout=1, max_size=1024 * 1024, proxy=None, logger=quiet
    )


def subscribe(socket, *, keys=tuple(INDEX_KEYS.values()), mode="ltpc"):
    socket.send(
        json.dumps(
            {
                "guid": str(uuid4()),
                "method": "sub",
                "data": {"mode": mode, "instrumentKeys": list(keys)},
            }
        ).encode()
    )


def read_quotes(frame: bytes | str) -> list[Quote]:
    return decode_quotes(frame, datetime.now(UTC)) if isinstance(frame, bytes) else []
