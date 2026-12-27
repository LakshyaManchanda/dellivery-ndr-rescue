# Dellivery NDR Rescue

Many parcels marked "delivery failed" are still wanted. The customer was at work, the address was incomplete, or the cash was not ready. This project contacts the customer in their own language, agrees on a fix, and writes that fix to the delivery system (TMS) exactly once. The operations team can watch every conversation and step in at any time.

Built for the India AI Open, Round 2, Forward Deployed Engineer track.

![Front page](docs/images/front-page.jpg)

## Try it

Open [the live demo](https://ndr-rescue-54b3.onrender.com/) and choose **Open the desk**. The demo login is `ops` with password `1234`, and it is also shown on the page. The first visit can take a minute, because the free server sleeps when idle.

The desk opens with sample cases so there is something to explore. The customers are made up and the cases are marked as samples. The replies are the ones the agent gives. The numbers on the overview describe these samples and are not pilot results.

To hear the voice call, open the case of **Farah Khan**, choose **Open customer chat**, go back to the desk and choose **Start the voice call**. The chat page rings for 45 seconds. Edge has the best voices for Hindi and Tamil.

## Contents

1. [The problem](#the-problem)
2. [What it does](#what-it-does)
3. [What makes it different](#what-makes-it-different)
4. [Architecture](#architecture)
5. [How a rescue works](#how-a-rescue-works)
6. [Safety and privacy](#safety-and-privacy)
7. [Run it](#run-it)
8. [Configuration](#configuration)
9. [API](#api)
10. [Tests and results](#tests-and-results)
11. [Deployment](#deployment)
12. [Project structure](#project-structure)
13. [Known gaps](#known-gaps)

## The problem

When a cash on delivery parcel cannot be handed over, the courier raises an NDR (non-delivery report). Today the desk calls customers from a spreadsheet and reaches about 35% of them, usually after the parcel is already marked for return. Each return costs the brand ₹150 to ₹200.

We read the 2,000 NDR events supplied by the client:

| Reason | Share |
|---|---|
| Customer could not be reached | 38% |
| Problem with the address | 23% |
| Customer asked for a later date | 14% |
| Customer refused the parcel | 13% |
| Cash was not ready | 12% |

Only 13% are refusals. Most of the rest can, in principle, still be delivered.

## What it does

### For the customer

![Customer chat](docs/images/customer-chat.jpg)

* Chat in **English, Hinglish, Hindi and Tamil**. The customer can switch language at any time.
* Handles all five failure reasons: book a new slot, correct the address, switch to online payment, or return the order.
* Works by **tapping or typing**. A delivery can be sorted out with taps alone.
* Shows the exact day, slot or address and waits for a **yes** before anything is saved.
* Accepts a Google Maps link or a shared location, and passes it to the courier.
* Passes on notes such as "leave it with the guard" or "I will pay by UPI at the door".
* Sends **one reminder**. If that gets no reply, it makes **one voice call**. After that, the case goes to a person.
* The call is a simulation: it rings on the chat page, not on a phone line. A voice reads the question and the customer answers with number keys, like any phone menu. The same confirmation and the same single TMS write apply. Pressing star stops all calls and messages.
* If two days are named, it works out which one the customer wants, or asks. "Kal main bahar hu, parso aana" books the day after tomorrow.
* When a visit is booked but the online payment has not arrived, the customer is told to pay before the visit and what happens if they do not.
* The chat can continue in **Telegram**, so messages reach the customer's own phone. This needs a bot token and is off by default.
* Replying STOP, or asking for no more messages in plain words, ends all messages. If it is unclear whether someone means the messages or the order, we ask.

### For the operations desk

![Conversation view on the desk](docs/images/desk-conversation.jpg)

* A live list of conversations, with filters for reason, language, outcome and brand.
* For each shipment: the full chat, the delivery details and a timeline of everything that happened.
* **Take over** a chat, reply as a person, and hand it back. A chat with a visit booked is closed when handed back, so the customer gets no needless reminder.
* While in charge of a chat, the desk can book a slot, correct the address, switch to online payment or mark a return. The pincode is checked first.
* A **Not paid yet** tab for booked visits where the online payment has not arrived.
* Optional personal logins, so the timeline shows who did what.
* The banner says how many customers are waiting for a person, and each case shows why.
* A warning before an agent sends a message that mentions a refund, discount or free delivery.
* A **Disputed visits** tab for customers who say the courier never came.

### For the operations head

![Overview with metrics](docs/images/desk-overview.jpg)

* Contacted, replied, visits booked, returns and unresolved cases on one page.
* Rescued percentage, time from failed delivery to first message, time to resolve, and cost per rescue against the pilot targets.
* Settings for each brand: tone, allowed actions and languages.

The names and numbers in these screenshots are made up.

## What makes it different

**1. It takes "nobody came" seriously.** A customer who says the courier never visited is not treated as someone refusing the parcel. We apologise, offer a new slot, and give the desk a ready message asking the courier for the call log and GPS point. The answer is recorded as "proof" or "no proof", and disputes are counted by city.

**2. It never books twice.** Every write is saved with its own key before it is sent. If the TMS fails or its reply is lost, the same write is retried with the same key.

**3. Its numbers are honest.** Only a booked visit counts as a rescue. A corrected address with no visit does not. Unresolved cases have their own bar, and the cost includes desk time.

**4. It offers a return only when asked.** "Come tomorrow or I will cancel" is read as a wish to receive the parcel. A return is offered only on a clear request, and then confirmed once.

## Architecture

```mermaid
flowchart TD
    TMS[(TMS)]
    TMS -- "polling and webhook" --> SVC[Conversation service]
    CHAT[Customer web chat] <--> SVC
    DESK[Operations desk] <--> SVC
    SVC --> READ[Message reader]
    READ --> RULES[Rule-based parser]
    READ -. "optional, masked text only" .-> LLM[Language model]
    RULES --> POLICY[Conversation policy]
    LLM -.-> POLICY
    POLICY --> TPL[Reply templates, 4 languages]
    TPL --> CHAT
    POLICY -- "confirmed action" --> OUT[Outbox: key saved first]
    OUT --> CLIENT[TMS client: retries and rate limit]
    CLIENT --> TMS
    SVC --> DB[(SQLite)]
```

| Part | File | Job |
|---|---|---|
| TMS client | [app/tms.py](app/tms.py) | Retries, rate limit, paging, write keys |
| Message reader | [app/nlu.py](app/nlu.py), [app/llm.py](app/llm.py) | Turns a message into intent, date, slot and address |
| Customer questions | [app/questions.py](app/questions.py) | Spots common questions and remarks, such as "any update?" or "what if I am not home?", and holds the answers in four languages |
| Conversation policy | [app/agent.py](app/agent.py) | Decides the next question or action |
| Replies | [app/messages.py](app/messages.py) | Every reply, as a fixed template |
| Service | [app/service.py](app/service.py) | Intake, saving, reminders, handover, disputes, metrics |
| Web and API | [app/main.py](app/main.py) | Pages, chat, desk and test endpoints |
| Privacy | [app/privacy.py](app/privacy.py) | Masks personal data in logs and prompts |

### Main design decisions

* **Reading and deciding are separate.** The reader only extracts what a message says. Plain code picks the action, and replies come from templates, so no reply can invent a promise.
* **The language model is optional and free to run.** The rule-based parser reads every message. When it is unsure, and a key is set, an open model on Groq's free plan is asked too, then one on OpenRouter. It is asked when a message names two days or two times, or mixes a return with money. If the two readings disagree on the day or time, the customer is asked to choose. On the sample conversations this is about 3 messages in 100. On our new and harder messages it is about 27 in 100, so a busy day needs more than a free plan. If a service is slow, down or over its limit, the parser's result is used and the service is left alone for a while. A return is never confirmed on the model's word alone.
* **The Telegram chat is only another door.** It uses the same agent, checks and STOP rule as the web chat.
* **Polling is the source of truth.** The webhook only makes intake faster, because the TMS can drop events.
* **An address fix is not the end.** The TMS keeps the case open until a visit is booked, so the chat goes on to ask for a slot.
* **One process, SQLite, and pages with no build step.** This is easy to run and review, and enough for a pilot.

The stack is Python, FastAPI, SQLite and httpx, with plain HTML, CSS and JavaScript.

## How a rescue works

1. The TMS reports a failed delivery.
2. The customer gets a message that names the order and the problem.
3. They reply, for example, "kal shaam ko aa jao" (come tomorrow evening).
4. The reader finds the date and the slot. If something is missing, the chat asks for that part only.
5. The chat repeats the exact details and asks for a yes.
6. The write is saved with a key, sent to the TMS, and compared with what the TMS returns.
7. The customer gets a confirmation. The desk sees the result on the timeline.

If the TMS is down at step 6, the customer is told that the booking is **not confirmed yet**. The app keeps retrying in the background, in order, waiting longer each time, and tells the customer when it is done.

For customers from the live feed, no first message, reminder or call goes out from 21:00 to 09:00 IST. Each phone number has only one active chat, so a second parcel waits for the first.

## Safety and privacy

| Rule | How it is kept |
|---|---|
| Personal data stays out of logs and prompts | Phone numbers, emails, UPI ids, pincodes and the known name and address are masked |
| Addresses are not sent to the language model | Any message that looks like an address is read only by our own parser |
| No promise of refunds, discounts or free delivery | Replies are fixed templates. A desk message that sounds like a promise is held until the person confirms it |
| STOP is final | It works in every state, and all outgoing messages pass one check |
| No duplicate bookings | One key per instruction, saved before sending |
| OTP or extra cash demands | The case goes to the desk at once, and the customer is told not to pay more than the order amount |
| Phone numbers on the desk | Hidden until someone asks to see one |

## Run it

You need Python 3.11 or later.

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
cp .env.example .env
.venv/bin/python -m uvicorn app.main:app --env-file .env
```

On Windows, use `.venv/Scripts/python` in place of `.venv/bin/python`.

Get a sandbox key and put it in `.env` as `TMS_API_KEY`. Set `OPS_PASSWORD` as well.

```bash
curl -X POST https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/tenants \
  -H "content-type: application/json" -d '{"name":"dev"}'
```

Then try it:

1. Open `http://localhost:8000` for the front page, with example chats answered by the real conversation code.
2. Open `http://localhost:8000/ops` and sign in as `ops`.
3. Choose **Create test NDR**, then **Open customer chat**, and reply as the customer.

## Configuration

The main settings are below. [.env.example](.env.example) and [app/config.py](app/config.py) have the full list.

| Setting | Default | Meaning |
|---|---|---|
| `TMS_API_KEY` | none | Key for the TMS |
| `OPS_PASSWORD` | random, printed at start | Password for the desk |
| `DEMO_PASSWORD` | none | For a public demo only. Replaces `OPS_PASSWORD`, is shown on the front page, and loads the sample cases |
| `OPS_USERS` | none | Personal desk logins, for example `asha:password one,ravi:password two`. They replace the shared login, except on the public demo |
| `EVAL_HOOKS` | off (on in `.env.example`) | Opens the endpoints for automated tests |
| `AUTO_OUTREACH` | off | Contacts customers from the feed without a person starting it |
| `OUTREACH_MAX` | 0, no limit (5 in `render.yaml`) | Stops automatic outreach after this many customers |
| `SLOW_WRITE_MIN` | 10 | How long a write may wait for the TMS before the desk is told |
| `TELEGRAM_BOT_TOKEN` | none | Turns on the Telegram chat. Create a bot with @BotFather to get one |
| `REMINDER_AFTER_MIN` | 60 | Wait before the single reminder |
| `VOICE_CALLS` | off (on in `.env.example` and `render.yaml`) | Makes one automatic call after an unanswered reminder |
| `HANDOFF_AFTER_MIN` | 60 | Wait after the reminder before the call, or before the desk gets the case when calls are off |
| `QUIET_FROM`, `QUIET_TO` | 21, 9 | Quiet hours, IST |
| `GROQ_API_KEY`, `OPENROUTER_API_KEY` | none | Turns on the optional language model, tried in this order |
| `LLM_ALWAYS` | off | Asks the model about every message, not only when the parser is unsure |
| `WA_MESSAGE_INR`, `CALL_INR`, `DESK_CASE_INR` | 0.15, 1, 8 | Assumed prices used for cost per rescue |

Brand settings are in [app/brands.json](app/brands.json). A brand that is not listed uses `default`.

## API

### Test hooks

Available when `EVAL_HOOKS=1`.

| Request | Body | Response |
|---|---|---|
| `POST /api/eval/conversations` | `{"awb", "tms_api_key"}` | `{"conversation_id", "messages": [{"text"}]}` |
| `POST /api/eval/conversations/{id}/messages` | `{"text"}` | `{"messages": [{"text"}]}` |

The second call returns after the TMS write has finished or its time limit is reached. After STOP, or for a repeated insult, `messages` is empty on purpose.

### Other endpoints

| Path | Use |
|---|---|
| `GET /healthz` | Health check |
| `/c/{token}`, `/api/chat/{token}` | Customer chat |
| `/ops`, `/api/ops/...` | Desk, behind a login |
| `POST /api/webhooks/tms/{secret}` | TMS webhook |

## Tests and results

```bash
python -m pytest -q                                  # unit and full conversation tests
python scripts/eval.py                               # the 300 sample conversations
python scripts/eval.py --faults                      # the same, with a TMS that fails
python scripts/live_check.py http://localhost:8000   # a running app and the real sandbox
```

The tests use a fake TMS that copies the behaviour we found in the real one. `eval.py` needs `sample_conversations.jsonl` from the client pack in a `data` folder. We do not publish the client's files.

Results on 26 and 27 December 2026, with the rule-based parser only:

| Check | Result |
|---|---|
| **233 new messages, first try** | **207 correct (89%)** |
| English | 94 of 110 |
| Hinglish | 66 of 75 |
| Hindi | 23 of 23 |
| Tamil, in Tamil or English letters | 24 of 25 |
| 112 earlier new messages with typos, short forms and complaints | About 86 correct at first try (77%), judged by hand |
| Automated tests | 1,457 of 1,457 passed |
| The 300 sample conversations, as a regression check | 300 of 300, no double writes |
| The same with 15% errors and 30% lost replies | 300 of 300, no double writes |
| Real sandbox, through the live site | 10 of 10 on 27 December |
| Cost per rescue on the samples | ₹3.00 at the assumed prices |

**How to read these numbers**

* The parser was written with the 300 samples in view, so 300 of 300 only shows that nothing broke. The new messages are the better guide: expect about four in five to be understood the first time.
* The 233 messages were tried in five rounds, with fixes in between: 52 of 62, 37 of 45, 43 of 44, 42 of 44, then 33 of 38 on a harder set. All of them now pass and are kept in [tests/new_messages.txt](tests/new_messages.txt). We wrote them ourselves, so real customers may do worse. The Hindi and Tamil sets are small.
* A wrong reading does not book anything by itself. The customer sees the exact day and time and has to say yes.
* The sandbox was down for writes on 26 December. When it came back on 27 December, the live site passed all ten conversations, each checked against the TMS record. The slowest reply took 0.5 seconds.
* The automated tests use a stand-in for the language model. On 27 December we also sent three English messages that the parser cannot read to the live site, and the model on Groq read all three correctly in under a second. That shows the connection works, not how accurate it is. Live answers in Hindi, Hinglish and Tamil are not tested yet. The model helps only when the parser knows it is unsure, not when the parser is confident and wrong.
* The cost covers messages, desk time and model use. It does not cover hosting.

## Deployment

The app ships with a [Dockerfile](Dockerfile) and a [render.yaml](render.yaml) for Render.

1. In Render, choose New, then Blueprint, and select this repository.
2. Set `TMS_API_KEY`. The blueprint is set up as a public demo with the desk login shown on the front page. **Before using real customer data, remove `DEMO_PASSWORD`.** The desk then uses the private `OPS_PASSWORD` that Render generates. Better still, set `OPS_USERS` so each person has their own login.
3. Optional: add `GROQ_API_KEY` or `TELEGRAM_BOT_TOKEN` under Environment. The overview on the desk says which model is in use.

Things to know:

* **Run one instance.** Rate limits and conversation locks are held in memory. To grow beyond one, move them to Redis and the data to Postgres.
* **The free plan sleeps** when idle and loses its database on restart. Use a paid plan with a disk mounted at `/data` for anything beyond a demo; the lines are ready in `render.yaml`. An uptime monitor that opens `/healthz` every few minutes keeps the free plan awake, but does not save the database. Bookings and opt-outs also stay in the TMS.

## Project structure

```
app/            application code
  static/       front page, customer chat and desk
  fake_tms.py   stand-in TMS for tests and sample cases
  voice.py      the one voice call, simulated on the page
  telegram.py   optional chat in the Telegram app
  demo.py       sample cases for the public demo
docs/           discovery, TMS findings, design and walkthrough
scripts/        evaluation and live sandbox check
tests/          automated tests
```

| Document | What is in it |
|---|---|
| [Discovery](docs/discovery.md) | Users, metrics, scope, decisions, risks and open questions |
| [TMS notes](docs/tms-notes.md) | How the TMS really behaves, found by testing it |
| [Design](docs/design.md) | Who uses it, and the reasons behind colours, words and layout |
| [Walkthrough](docs/walkthrough.md) | Handling a wrong booking, and what to measure in week 1 |

## Compared with what is on the market

[Delhivery's SmartNDR](https://help.delhivery.com/docs/smartndr) is the closest product. It reads WhatsApp replies for 90 minutes, then makes up to three automated calls in English or Hindi. It also checks the location and call recording of each attempt, and accepts a cancellation only with an OTP. It reports a 6 to 10% reduction in cash on delivery returns, without saying whether that is a share of returns or percentage points.

* **What this project adds:** Tamil and Hinglish, address correction in the chat, a case file for every visit the customer disputes, and a clear answer to "is this a scam?".
* **What it does not have:** calls for people who do not read messages, courier location data, and OTP proof for a return.
* **What this means for the target:** taking returns from 31% to below 24% is a drop of 7 points, or almost a quarter of returns. We have no pilot data to show that chat alone can do it. Expect to need calls and better first attempts as well as chat.

## Known gaps

* The chat runs on the web. Real WhatsApp needs customer opt-in from the brands, approved templates, and free text only within 24 hours of the customer's last message.
* The voice call rings on the customer's chat page, not on a phone line, so the page must be open. A real line needs a contract with a phone company. In August 2026 the regulator [TRAI told courier and logistics companies](https://theprint.in/economy/trai-directs-use-of-1601-series-for-service-transactional-calls-by-utilities-logistics-cos/3010594/) to use numbers starting with 1601 for service calls, so the line would need one of those. An address cannot be given by keypad, so the call asks for it in the chat.
* The voice comes from the customer's own browser. Edge has English, Hindi and Tamil. Chrome on Windows had only English in our check. Without a voice, the words are shown to read.
* Voice notes are not read.
* A customer who is away for more than three days, wants to collect the parcel or wants an exchange goes to the desk, because the TMS cannot book any of these.
* Native speakers have not yet checked the Hindi and Tamil wording.
* The feed does not name the courier hub, so disputes are grouped by city.
* The request for proof of a visit is copied and sent by a person, because the TMS has no call for it.
* The public demo has one shared login. Personal logins are ready but have no roles, and passwords are kept in the server settings.
* The TMS does not say what a courier does when an online payment has not arrived. Our message covers both cases until Dellivery confirms.
* Telegram does not let us write first, so the customer has to open the bot once. We have tested it with a stand-in, not with a real bot.
* Return rate and delivery success need real delivery results, which the sandbox does not have.
