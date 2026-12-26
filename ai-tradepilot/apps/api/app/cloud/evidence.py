import json
from collections import defaultdict
from datetime import UTC
from hashlib import sha256

from sqlalchemy.dialects.postgresql import insert

from app.brokers.base import IST
from app.models import CloudEvidence


def store(db, content):
    encoded = json.dumps(content, sort_keys=True, separators=(",", ":"), allow_nan=False)
    digest = sha256(encoded.encode()).hexdigest()
    db.execute(
        insert(CloudEvidence).values(digest=digest, content=content).on_conflict_do_nothing()
    )
    return digest


def inputs(db, index, bars):
    days = defaultdict(list)
    for bar in bars:
        days[bar.observed_at.astimezone(IST).date()].append(bar)
    return [
        store(
            db,
            {
                "source": "upstox",
                "index": index,
                "interval": "15m",
                "day": day.isoformat(),
                "bars": [
                    [
                        bar.observed_at.astimezone(UTC).isoformat(),
                        str(bar.open),
                        str(bar.high),
                        str(bar.low),
                        str(bar.close),
                        bar.volume,
                    ]
                    for bar in daily
                ],
            },
        )
        for day, daily in sorted(days.items())
    ]
