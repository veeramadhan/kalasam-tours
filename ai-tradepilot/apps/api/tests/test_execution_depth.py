import json
from collections import deque
from contextlib import contextmanager
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.brokers.upstox.feed import FeedResponse
from app.check_execution_depth import observe_socket, valid_top
from app.core.exceptions import ApiError
from app.paper.market import UpstoxExecutionMarket

KEY = "NSE_FO|100"
TICK = Decimal("0.05")


def book_frame(current, *, kind=1, bid=20.00, ask=20.05):
    response = FeedResponse(type=kind, currentTs=current)
    market = response.feeds[KEY].fullFeed.marketFF
    market.ltpc.ltt = 1795509000000
    market.marketLevel.bidAskQuote.add(bidP=bid, askP=ask, bidQ=65, askQ=130)
    return response.SerializeToString()


def test_reconnect_discards_observed_book_and_new_frame_time_does_not_verify_depth():
    timestamps = (1795509001000, 1795509002000)
    observations = []
    auth = []
    sent = []
    frames = deque(
        [
            [
                book_frame(timestamps[0], kind=2),
                book_frame(timestamps[0], kind=0),
                book_frame(timestamps[1]),
                book_frame(timestamps[1], ask=20.10),
            ],
            [FeedResponse(type=2, currentTs=timestamps[1]).SerializeToString()],
            [book_frame(timestamps[1])],
        ]
    )

    def authorize():
        auth.append(len(auth) + 1)
        return auth[-1]

    @contextmanager
    def connect(uri):
        assert uri == len(auth)
        incoming = deque(frames.popleft())

        def recv(*, timeout):
            assert 0 < timeout <= 5
            if not incoming:
                raise TimeoutError
            return incoming.popleft()

        yield SimpleNamespace(recv=recv, send=lambda data: sent.append(json.loads(data)))

    provider = SimpleNamespace(authorize_stream=authorize)
    contracts = {KEY: SimpleNamespace(tick_size=TICK, lot_size=65)}
    assert observe_socket(provider, contracts, observations.append, connect=connect) == {KEY}
    assert len(observations) == 2
    assert "first-book" in observations[0] and "changed-book" in observations[1]
    assert observe_socket(provider, contracts, observations.append, connect=connect) == set()
    assert len(observations) == 2
    assert observe_socket(provider, contracts, observations.append, connect=connect) == {KEY}
    assert "first-book" in observations[2]
    assert all("exchange_depth_timestamp=unavailable" in item for item in observations)
    assert len({item["guid"] for item in sent}) == 3
    assert all(item["data"] == {"mode": "full", "instrumentKeys": [KEY]} for item in sent)

    execution = UpstoxExecutionMarket(None)
    assert execution.depth_supported is False
    with pytest.raises(ApiError) as detail:
        execution.depth(KEY)
    assert detail.value.code == "unverified_depth"


@pytest.mark.parametrize(
    ("bid", "ask", "bid_size", "ask_size", "valid"),
    [
        ("20", "20.05", 65, 130, True),
        ("20.000000000000004", "20.05", 65, 130, True),
        ("20.1", "20.05", 65, 130, False),
        ("20.01", "20.05", 65, 130, False),
        ("0", "20.05", 65, 130, False),
        ("20", "NaN", 65, 130, False),
        ("20", "Infinity", 65, 130, False),
        ("20", "20.05", 0, 130, False),
        ("20", "20.05", 65, -1, False),
        ("20", "20.05", 65, None, False),
    ],
)
def test_top_book_validation(bid, ask, bid_size, ask_size, valid):
    assert valid_top(Decimal(bid), Decimal(ask), bid_size, ask_size, TICK) is valid
