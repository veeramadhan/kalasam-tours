import logging
from threading import Event, Thread

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import PaperPosition, TradingAccount

log = logging.getLogger("tradepilot.paper.monitor")


class PaperMonitor:
    def __init__(self, engine, paper):
        self.engine = engine
        self.paper = paper
        self.stop = Event()
        self.thread = Thread(target=self.run, name="tradepilot-paper-monitor", daemon=True)

    def run(self):
        while not self.stop.is_set():
            try:
                with Session(self.engine) as db:
                    owners = db.scalars(
                        select(TradingAccount.user_id)
                        .join(PaperPosition)
                        .where(PaperPosition.closed_at.is_(None))
                    ).all()
                for owner in owners:
                    with Session(self.engine) as db:
                        self.paper.monitor(db, owner)
            except Exception as error:
                log.error("Paper monitor pass failed (%s)", type(error).__name__)
            self.stop.wait(2)
