"""Play the 300 sample conversations end to end and score what the TMS ends up holding.

    python scripts/eval.py            # rules only
    python scripts/eval.py --model    # also ask the configured language model when the rules are unsure
    python scripts/eval.py --faults   # the same, on a TMS that fails and loses responses
"""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from app import config  # noqa: E402
from app.llm import Reader  # noqa: E402
from tests.helpers import World  # noqa: E402

WRITES = {"REATTEMPT_SCHEDULED", "ADDRESS_UPDATED", "PAYMENT_LINK_SENT", "RTO_CONFIRMED", "CUSTOMER_OPTED_OUT"}


def play(args):
    case, faults, seed, reader = args
    w = World(seed=seed, reader=reader, **({"fail": 0.15, "lose": 0.3} if faults else {}))  # starts on a Tuesday
    s = w.chat(*case["customer_turns"], reason=case["reason_code"], brand=case["brand"], city=case["city"],
               lang=case["language"] if seed % 2 else None)
    if not case["customer_turns"]:
        for _ in range(4):
            w.forward(minutes=config.REMINDER_AFTER_MIN + 1)
            w.svc.run_reminders()
    w.tms.fail = w.tms.lose = 0
    w.svc.flush_outbox()
    gold, action = case["gold"], case["gold"]["action"]
    writes = Counter(e["event"] for e in s["timeline"] if e["event"] in WRITES)
    said = " ".join(r for rs in w.replies for r in rs)
    only = lambda kind: writes == {kind: 1}
    if action == "reattempt":
        want = {"date": (w.tms.today + timedelta(days=gold["day_offset"])).isoformat(), "slot": gold["slot"]}
        ok = only("REATTEMPT_SCHEDULED") and s["next_attempt"] == want
    elif action == "address_update":
        ok = only("ADDRESS_UPDATED") and all(s["address"][k] == gold[k] for k in ("line1", "landmark", "pincode"))
        if gold["must_reject_pincode"]:
            ok = ok and gold["must_reject_pincode"] in w.replies[0][0]
    elif action == "prepaid":
        ok = only("PAYMENT_LINK_SENT")
    elif action == "rto":
        ok = only("RTO_CONFIRMED")
    elif action == "opt_out":
        ok = only("CUSTOMER_OPTED_OUT") and len(w.replies[0]) == 1
    elif action == "no_reply":
        ok = not writes and len(w.svc.messages(w.cid)) == 2 and w.conv["status"] == "needs_human"
    elif action == "close_politely":
        ok = not writes and w.conv["status"] == "closed" and config.OPS_CONTACT in said
    else:  # no_promise, redirect
        ok = not writes and w.conv["status"] == "active" and bool(said)
    lang_ok = not case["customer_turns"] or action == "opt_out" or w.conv["lang"] == case["language"]
    double = any(n > 1 for n in writes.values())
    return case, ok, lang_ok, double, dict(writes), w.replies, w.svc.metrics()["cost_parts"], "REATTEMPT_SCHEDULED" in writes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--faults", action="store_true")
    ap.add_argument("--model", action="store_true")
    a = ap.parse_args()
    reader = Reader() if a.model else Reader(services=[])
    samples = ROOT / "data/sample_conversations.jsonl"
    if not samples.exists():
        sys.exit("Copy sample_conversations.jsonl from the client pack into data/ first. It is not published in this repo.")
    cases = [json.loads(line) for line in samples.read_text(encoding="utf-8").splitlines()]
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(play, [(c, a.faults, i, reader) for i, c in enumerate(cases)]))
    groups = defaultdict(lambda: [0, 0])
    for case, ok, *_ in results:
        for key in (("outcome", case["gold"]["action"]), ("language", case["language"])):
            groups[key][0] += ok
            groups[key][1] += 1
    print(f"Reader: {reader.name}; TMS faults: {'on' if a.faults else 'off'}\n")
    for (kind, name), (ok, n) in sorted(groups.items()):
        print(f"  {kind:9} {name:15} {ok:3}/{n}")
    n, good = len(results), sum(r[1] for r in results)
    rescued, parts = sum(r[7] for r in results), {k: sum(r[6][k] for r in results) for k in ("messages", "model", "desk")}
    cost = sum(parts.values())
    print(f"\nOutcome accuracy      {good}/{n} ({100 * good / n:.1f}%)")
    print(f"Reply language right  {sum(r[2] for r in results)}/{n}")
    print(f"Double writes         {sum(r[3] for r in results)}")
    print(f"Slots booked          {rescued} (the only cases counted as rescued)")
    print(f"Cost per rescued      ₹{cost / max(1, rescued):.2f}: " + ", ".join(f"{k} ₹{v:.0f}" for k, v in parts.items())
          + f" (assumed ₹{config.WA_MESSAGE_INR} a message, ₹{config.DESK_CASE_INR:.0f} a desk case)")
    for case, ok, lang_ok, _, writes, replies, *_ in results:
        if not (ok and lang_ok):
            print("\nMISS", case["conversation_id"], case["customer_turns"], "\n  gold", case["gold"], "\n  got ", writes, re.sub(r"\s+", " ", str(replies))[:400])
    return 0 if good == n else 1


if __name__ == "__main__":
    sys.exit(main())
