# Walkthrough notes

## Role-play: explaining a wrong reschedule to Ritu
1. **Say it plainly.** "We booked shipment X for Wednesday evening. The customer wanted Thursday. The courier made a wasted trip, and that is on us."
2. **Show the record.** Console → AWB: the customer's message, the confirmation we sent with day and date, their reply, and the TMS write with its time. It shows which step failed.
3. **Name the cause.** Three are possible: we misread the message and the customer said yes to a wrong date; the customer changed their mind after booking; or the TMS stored something different from what we sent (we compare, so this gets flagged).
4. **Fix this one now.** Take over, apologise, book the right slot, tell the courier hub.
5. **Fix the class.** Add the message to `tests/new_messages.txt`, look for the same wording in past conversations, and report how many others were affected.
6. **Do not say** "the system did it", or that it can never happen again.

## Scoping trade-offs
See "Decisions and trade-offs" in [discovery.md](discovery.md).

## Week 1 of a real rollout
Start with one or two brands, 10% of NDRs as a control group, and the desk reading every conversation on day 1.

| Measure daily | Stop or fix if |
|---|---|
| Confirmed slot against TMS slot, every booking | any mismatch or double booking |
| Messages after STOP | any |
| Contacted within 30 minutes | below 90% |
| Reply rate, by language and reason | one language is far below the others |
| Conversations that go to the desk, with the reason | above 25% |
| 50 conversations a day read by Fatima's team | above 2% wrong outcomes |
| Delivery result of the first booked slots | below 70% (first real signal, from day 3) |
| Cost per rescue | above ₹10 |
| Disputed visits, and how many the courier cannot prove | one city or courier stands out |

RTO rate moves too slowly to judge in week 1. Compare it with the control group from week 3.
