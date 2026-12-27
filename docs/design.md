# Design note

## The problem under the problem
The brief says customers are hard to reach. The harder part is that they have three good reasons not to answer.

1. **Our message looks like a fraud.** "Your delivery failed, update your address" is the script of a well-known scam. India's official fact-checkers have warned about it in India Post's name ([The Quint](https://www.thequint.com/news/webqoof/fake-delivery-scam-where-scammers-pose-as-india-post-and-steal-sensitive-information), [Business Standard](https://www.business-standard.com/india-news/new-india-post-scam-targets-citizens-what-is-it-and-how-to-be-safe-124091700490_1.html)).
2. **The courier's version may be wrong.** Shiprocket puts fake attempts at about 15% of failed deliveries, without giving a source ([article](https://www.shiprocket.in/blog/know-how-you-can-prevent-fake-delivery-attempts)). Treat the number with care, but the grievance is real, and 38% of our events are "not reachable".
3. **Replying is work.** People with low literacy tend to avoid complex functions ([Medhi Thies](https://www.nowpublishers.com/article/DownloadSummary/HCI-047)), and an address in a second script on a small phone is hard for anyone.

## Who it is for
| Person | State of mind | What the screen does |
|---|---|---|
| Customer, any age, often outside the metros, on a phone | Wary, busy, maybe annoyed | Names the order first, says what we never ask for, offers taps in their language |
| Desk agent, in it all day | Overloaded | Shows who is waiting, why, and the next step |
| Ops head | Has to defend the pilot | One sentence and a few numbers against targets |

## Choices
- **One picture: the customer's front door.** It is shut with a note on it while the delivery is unresolved, and opens with the parcel on the step once a slot is booked. The state is clear without reading.
- **Marigold, door blue, white.** Marigold garlands and painted doors are familiar and warm. Red suggests alarm, and WhatsApp green would imitate another company in a chat where trust is the issue. On the desk, marigold is reserved for "a customer is waiting for a person".
- **Anek**, one type family drawn for Latin, Devanagari and Tamil, so no language looks like an afterthought.
- **"Share my location" is a tap, never automatic.** It sends an ordinary Maps link the customer can see in the chat.
- **Tap first, type if you like.** Taps are sent as ordinary messages through the same agent and the same checks. A test completes a delivery by tapping alone, in all four languages.
- **"No one came to me" is a button.** We apologise, rebook, and open a follow-up for the desk: ask the courier for proof, then record what came back. Disputes are counted by city, because the feed has no courier hub.
- **Numbers that can look bad.** The overview leads with booked visits out of everyone contacted, and shows unresolved cases as a bar of their own. If most cases are still open, the median says "Not reached".
- **Words.** Say sorry before asking. Report what the courier said, never blame the customer. "No" is a fine answer. No countdowns or threats of return, because those are what the scams use.
- **The desk warns before a costly promise.** If a message mentions a discount, refund, free delivery or money off, the server holds it until the person confirms, and records who did. Last year 10% off was billed to Dellivery.
- **Motion means something changed.** The door opens, a message arrives, a bar fills. It is all off when the phone asks for reduced motion.
- **The call says that it is a simulation.** It rings on the page, and nobody should think their phone line was used.
- **The call is a phone menu, because people know it.** Every word is also on screen, for a noisy street or a phone without a voice in that language. An online voice may read the menu, but an address is read only by a voice stored on the device.

## What we left out
- **Speaking on the call.** Customers press keys instead. Browser speech recognition can send audio, with names and addresses, to a third party. "Listen" appears only when the phone has its own voice for that language.
- **Animation and UI libraries.** Plain CSS keeps the page light on slow connections.

## Check in week 1
Reply rate by language, share who tap rather than type, how many say "no one came" per courier hub, and how many press STOP on the first message. Have native speakers review the Hindi and Tamil wording before real customers see it.
