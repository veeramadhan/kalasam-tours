from datetime import datetime
from hashlib import sha256
from uuid import UUID

from sqlalchemy import Engine, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.brokers.base import InstrumentMetadata, Quote
from app.models import Instrument, MarketObservation


class MarketStorage:
    def __init__(self, engine: Engine):
        self.engine = engine

    def sync(
        self, records: list[InstrumentMetadata], now: datetime, *, db: Session | None = None
    ) -> dict[str, UUID]:
        if db is None:
            with Session(self.engine) as session, session.begin():
                return self.sync(records, now, db=session)
        ids = {}
        for start in range(0, len(records), 400):
            batch = records[start : start + 400]
            values = [
                dict(
                    **item.model_dump(exclude={"symbol"}),
                    symbol=item.symbol,
                    exchange="NSE",
                    synchronized_at=now,
                )
                for item in batch
            ]
            statement = insert(Instrument).values(values)
            statement = statement.on_conflict_do_update(
                index_elements=[Instrument.exchange, Instrument.symbol],
                set_={
                    name: getattr(statement.excluded, name)
                    for name in values[0]
                    if name not in {"exchange", "symbol"}
                },
            )
            ids.update(
                db.execute(statement.returning(Instrument.provider_key, Instrument.id)).all()
            )
        return ids

    def persist(self, rows: list[dict], *, revise: bool = False):
        if not rows:
            return
        with Session(self.engine) as db, db.begin():
            persist_observations(db, rows, revise=revise)

    def last_stream_quote(self, key: str, instrument_id: UUID) -> Quote | None:
        with Session(self.engine) as db:
            row = db.scalar(
                select(MarketObservation)
                .where(
                    MarketObservation.instrument_id == instrument_id,
                    MarketObservation.kind == "quote_stream",
                )
                .order_by(
                    MarketObservation.observed_at.desc(), MarketObservation.received_at.desc()
                )
                .limit(1)
            )
            if row:
                return Quote(
                    instrument_key=key,
                    price=row.payload["price"],
                    received_at=row.received_at,
                    observed_at=row.observed_at,
                )
        return None


def persist_observations(db, rows, *, revise=False, promote_completed=False):
    if not rows:
        return
    statement = insert(MarketObservation).values(rows)
    if revise:
        updates = {
            "payload": statement.excluded.payload,
            "received_at": statement.excluded.received_at,
        }
        replace = (MarketObservation.received_at < statement.excluded.received_at) & (
            MarketObservation.payload != statement.excluded.payload
        )
        if promote_completed:
            updates["quality"] = statement.excluded.quality
            replace |= (MarketObservation.quality != "completed") & (
                statement.excluded.quality == "completed"
            )
        statement = statement.on_conflict_do_update(
            index_elements=[MarketObservation.identity], set_=updates, where=replace
        )
    else:
        statement = statement.on_conflict_do_nothing(index_elements=[MarketObservation.identity])
    db.execute(statement)


def observation(
    instrument_id: UUID,
    kind: str,
    observed: datetime | None,
    received: datetime,
    quality: str,
    payload: dict,
    identity_suffix: str,
) -> dict:
    identity = sha256(f"upstox|{instrument_id}|{kind}|{identity_suffix}".encode()).hexdigest()
    return dict(
        instrument_id=instrument_id,
        kind=kind,
        observed_at=observed,
        received_at=received,
        source="upstox",
        quality=quality,
        payload=payload,
        identity=identity,
    )
