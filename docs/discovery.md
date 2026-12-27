# Discovery note: NDR rescue pilot

Sources: client brief, kick-off call (Ritu, ops head; Karan, TMS; Fatima, NDR desk), 2,000 NDR events, 300 conversations, and probing of the TMS sandbox.

## Users
| Who | Needs |
|---|---|
| Customer | One clear message in their language, a quick fix, and silence after STOP |
| NDR desk (40 people, Fatima) | See every conversation, take over, and get only the cases that need a person |
| Ops head (Ritu) | Rescued count and cost per rescue; no double bookings; no promises that brands must pay for |
| Courier | The right address and slot on the next run, once |
| Brand | Lower RTO, its own tone and allowed actions |

## Today
Delivery fails → the desk calls from a spreadsheet → about 35% are reached, usually after the parcel is already marked for return → RTO costs the brand ₹150 to ₹200.

What the 2,000 events say: not reachable 38%, address issue 23%, asked for later 14%, refused 13%, cash not ready 12%. **Only 13% are refusals, so most of these can in principle be saved.** The customer's language is missing in 31% of events, so the agent must detect it.

## Success metrics
| Metric | Today | 4-week target | Where it is measured |
|---|---|---|---|
| RTO rate, pilot brands | 31% | below 24% | TMS final status, against a control group |
| Re-attempt success | not known | above 70% | TMS delivery result of slots we booked |
| Median time to resolve | not measured | under 2 hours | Console |
| Contacted within 30 minutes, for parcels that fail while the service runs | not measured | 95% | Console |
| Cost per rescued shipment | not known | under ₹10, desk time included | Console |
| Wrong or double re-attempts | has happened | 0 | Weekly audit: confirmation message against TMS timeline |

The console's "rescued" means *a new visit is booked in the TMS*. A saved address alone does not count, and rescued does not mean delivered. Times run from the failed attempt, and silent customers count against us. The sandbox has no delivery results, so RTO rate and re-attempt success can only be measured in the pilot.

## Scope
**In:** all five failure reasons; English, Hinglish, Hindi and Tamil; new slot, corrected address with pincode check, switch to prepaid, return; one reminder, one voice call, then the desk; STOP; console with takeover; settings per brand.

**Out, and why**
- *Real WhatsApp numbers.* Business verification and template approval take longer than 5 days, and brands must have customer opt-in. The web chat uses the same message path, but WhatsApp adds rules: approved templates to start, free text only within 24 hours of a reply.
- *Calls to a phone line.* Need a telephony contract and consent review. The voice call is a simulation on the customer's web page, with the same menu a phone line would use. TRAI now requires numbers starting with 1601 for service calls by logistics companies.
- *Refunds, discounts, complaints.* The desk handles these. The agent says no to the first two.
- *Changing courier routes.* We give the TMS a slot; routing stays as it is.

## Decisions and trade-offs
1. **The model reads; code decides.** The model turns a masked message into fields. Code picks the action, and every reply is a fixed template. We lose some natural tone. We gain a guarantee that no reply can offer a discount.
2. **Nothing is written without a yes to the exact details.** This costs one more message per customer. A wrong reschedule costs a courier trip and trust.
3. **An address or payment fix is not the end.** The TMS keeps the NDR open until a slot is booked, so the agent goes on to ask for one. The console shows "fixed, no visit yet" separately.
4. **Addresses are read by our own parser and never sent to the model,** because of the legal constraint. Unusual addresses may need one more question.
5. **"Not ordered" is confirmed once, then returned.** Ritu: "Don't fight."
6. **Two days in one message are never guessed.** If the message does not say which day suits, the agent asks. This costs one more message and avoids a wasted trip.
7. **A slow TMS is not a case for the desk.** The customer is told that it is being saved. The desk hears about it after 10 minutes.

## Risks
| Risk | What we do |
|---|---|
| **TMS limit of 30 requests a minute.** A rescue needs 3 to 5 calls, so one key supports roughly 400 rescues an hour. A bad evening can exceed that | Live chats have priority over background reads. **Ask Karan for a higher limit before rollout** |
| TMS loses the response to a write that worked | Each write is stored with its key first and retried with the same key; then we read the shipment |
| Reusing a key with new details silently returns the *old* booking (found by probing) | A new key for every new instruction, and we check that the reply matches the request |
| Webhook drops events | Polling is the source of truth; the webhook only makes it faster |
| Wrong understanding of a date ("kal" is tomorrow and yesterday) | The confirmation shows weekday and date |
| The courier's report is wrong and nobody came | It is not read as a refusal. The desk gets a ready request for the call log and GPS point, and disputes are counted by city. **Ask Karan to add the courier hub to the feed** |
| The customer chose online payment and has not paid when the courier arrives | They are told to pay before the visit. The desk has a "Not paid yet" list, checked against the TMS twice an hour |
| Someone else in the family replies | The agent asks before it returns the order |
| Messages at night, or two chats for two parcels | No first message or reminder from 21:00 to 09:00 (our assumption); one chat per phone number |
| A courier asks for an OTP or extra money | Goes straight to the desk; never treated as a cancellation |

## Open questions for Dellivery
1. Does STOP cover one shipment or the phone number? We assume the number, across all brands on this TMS key.
2. What hours are "morning, afternoon, evening", and what is the same-day cut-off? We assume 11:00, 15:00 and 20:00.
3. Are 21:00 to 09:00 the right quiet hours? A parcel that fails at 21:30 then cannot be contacted within 30 minutes.
4. Which brands join the pilot, and which 10% of their NDRs stay with the current process as a control group?
5. If a customer switches to online payment and has not paid when the courier arrives, does the courier collect cash or bring the parcel back?
