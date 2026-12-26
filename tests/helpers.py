import json
from datetime import datetime, timedelta

from app.db import DB
from app.fake_tms import FakeTMS
from app.llm import Reader
from app.service import IST, Service
from app.tms import RateLimiter, TMSClient

TUESDAY = datetime(2026, 12, 22, 9, 0, tzinfo=IST)


class World:
    """A service, a fake TMS and a clock that only moves when told to (or when something sleeps)."""

    def __init__(self, now=TUESDAY, reader=None, **faults):
        self.now, self.slept = now, 0.0
        self.tms = FakeTMS(now.date(), **faults)
        # No services: tests never call a real model, even on a computer where a key is set.
        self.svc = Service(DB(":memory:"), self.client, reader or Reader(services=[]), lambda: self.now)

    def client(self, key="k", rpm=10**6, **kw):
        limiter = RateLimiter(rpm, clock=lambda: self.slept, sleep=self.sleep)
        return TMSClient(key, "http://tms", self.tms.transport(), limiter, clock=lambda: self.slept, sleep=self.sleep, **kw)

    def sleep(self, s):
        self.slept += s

    def forward(self, **kw):
        self.now += timedelta(**kw)

    def chat(self, *turns, source="eval", **ndr):
        awb = self.tms.add(**ndr)
        self.cid, self.first = self.svc.start(awb, "k", source)
        self.replies = [self.svc.customer_message(self.cid, t) for t in turns]
        return self.tms.ships[awb]

    def sent(self, kind):
        """The last payload of this kind that reached the TMS."""
        row = self.svc.db.one("SELECT payload FROM outbox WHERE conv_id=? AND kind=? AND status='ok' ORDER BY id DESC LIMIT 1", self.cid, kind)
        return json.loads(row["payload"])

    @property
    def conv(self):
        return self.svc.conv(self.cid)
