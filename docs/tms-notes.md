# What the TMS really does

The docs are thin, so these points come from probing the sandbox on 22 December 2026. The fake TMS in `app/fake_tms.py` behaves the same way.

| Observed | Consequence in the code |
|---|---|
| Same `Idempotency-Key`, different body: returns 200 and the **first** result; the new slot is not booked | One key per instruction, stored with its payload. After each write we compare the reply with the request |
| No key: the same re-attempt is booked twice | `TMSClient.write` refuses to run without a key |
| A failed (422) write does not use up its key | Nothing special needed |
| `address` and `payment-mode` leave the shipment in `NDR` | The agent goes on to ask for a slot |
| After `opt-out`, every other write returns `409 OPTED_OUT` | The opt-out is written alone, and a 409 marks the customer as opted out |
| A re-attempt after RTO is accepted, and clears the RTO status | A customer can change their mind |
| An RTO after a re-attempt keeps the old `next_attempt` | We read `status`, never `next_attempt` alone |
| `per_page` is capped at 50; new NDRs are added at the end | Polls read the last two pages, with a full sweep every hour |
| NDRs that close shift later rows to earlier pages | The sweep reads backwards and reads page 1 again at the end, so no row is skipped |
| Pincodes such as 110001 and 302001 are valid but not serviceable | Checked with `/v1/pincodes` before we ask the customer to confirm |
| Every `POST /v1/sandbox/ndr` uses the same phone number | An opt-out covers the phone number, except for eval and demo conversations, where it covers the shipment |
