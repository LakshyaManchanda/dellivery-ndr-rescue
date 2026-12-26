import httpx
import pytest

from app.tms import RateLimiter, TMSClient, TMSRejected, TMSUnavailable

from .helpers import World

SLOT = {"date": "2026-12-23", "slot": "evening", "note": ""}


@pytest.mark.parametrize("faults", [["500"], ["lost"], ["timeout"], ["429"], ["lost", "timeout", "500", "lost"]])
def test_write_survives_faults_and_lands_once(faults):
    w = World()
    awb = w.tms.add()
    w.tms.script = list(faults)
    w.client().write("reattempt", awb, SLOT, key="k1")
    assert len(w.tms.events(awb, "REATTEMPT_SCHEDULED")) == 1
    assert len({c[2] for c in w.tms.calls if c[0] == "POST"}) == 1  # every retry reused the key


def test_write_requires_key():
    with pytest.raises(ValueError):
        World().client().write("rto", "A", {}, key="")


def test_retry_after_is_honoured():
    w = World()
    awb = w.tms.add()
    w.tms.script = ["429"]
    w.client().write("reattempt", awb, SLOT, key="k")
    assert w.slept >= 2


def test_4xx_is_not_retried():
    w = World()
    with pytest.raises(TMSRejected) as e:
        w.client().shipment("NOPE")
    assert e.value.status == 404 and len(w.tms.calls) == 1


def test_gives_up_when_tms_is_down():
    w = World(fail=1.0)
    with pytest.raises(TMSUnavailable):
        w.client().shipment(w.tms.add())


def test_truncated_body_is_retried():
    bodies = ['{"awb":', '{"awb":"A"}']
    c = TMSClient("k", "http://t", httpx.MockTransport(lambda r: httpx.Response(200, text=bodies.pop(0))), sleep=lambda s: None)
    assert c.shipment("A") == {"awb": "A"}


def test_rate_limit_never_exceeds_30_in_any_minute():
    t, stamps = [0.0], []
    limiter = RateLimiter(30, clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
    for _ in range(100):
        limiter.acquire(1e9)
        stamps.append(t[0])
    assert all(stamps[i + 30] - stamps[i] >= 60 for i in range(70))


def test_background_work_leaves_room_for_customers():
    t = [0.0]
    limiter = RateLimiter(30, reserved=10, clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
    for _ in range(20):
        limiter.acquire(1e9, background=True)
    with pytest.raises(TMSUnavailable):
        limiter.acquire(1, background=True)
    limiter.acquire(1)  # a live conversation still gets through


def test_pagination_reads_everything_while_ndrs_close():
    w = World()
    for i in range(230):
        w.tms.add(f"A{i}")
    seen, closed = set(), 0
    for ndr in w.client().iter_open_ndrs():
        seen.add(ndr["awb"])
        if len(seen) % 7 == 0:  # someone resolves early NDRs during the sweep
            w.tms.ships[f"A{closed}"]["status"], closed = "RTO_CONFIRMED", closed + 1
    assert {a for a, s in w.tms.ships.items() if s["status"] == "NDR"} <= seen
