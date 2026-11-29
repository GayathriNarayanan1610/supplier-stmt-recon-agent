# Mission 2 sketch: voice agent that confirms one detail

**Design in one line:** a cascade of parts - telephony, streaming speech-to-text, a small model, text-to-speech - in which **the model never writes what the agent says**. It only sorts the hotel's answer into a fixed outcome. Every sentence the agent speaks is a pre-approved script line, filled with values from the call list.

```mermaid
flowchart LR
    L[(Call list<br/>contact, phone, language,<br/>booking ref, detail to confirm)] --> O[Call orchestrator<br/>plain code: script state machine,<br/>calling hours, retries]
    O -- dial --> T[Telephony<br/>outbound call + answering-machine detection]
    T -- caller audio stream --> S[Speech-to-text<br/>streaming, with end-of-speech detection]
    S -- text --> M[Small model<br/>classify the reply into one fixed outcome]
    M -- outcome --> O
    O -- approved script line + values --> V[Text-to-speech<br/>streaming, fixed phrases pre-recorded]
    V -- audio --> T
    O -- outcome, value heard, transcript --> W[(Write back to the call list<br/>and the reconciliation case)]
    O -- hand-off --> H[Person in Finance<br/>warm transfer or callback]
```

**The script:** "Hello, this is an automated assistant calling for Wego about booking {ref}. We'd like to confirm the {detail}: our record shows {value}. Is that correct?" The model's only job is to pick one outcome: `confirmed`, `different value` (plus the value heard), `wrong person`, `asked for a human`, `stop calling` or `unclear`.

## The three hardest problems

**1. Keeping the reply delay natural (target: under about 1 second from the end of their speech).**
Stream every stage, so no stage waits for the one before it to finish:
- speech-to-text with end-of-speech detection, so we know when they've stopped talking;
- a small, fast model whose output is one short label, not a sentence;
- text-to-speech that starts playing audio while it's still generating.

Fixed phrases ("Thank you, goodbye") are recorded once and played instantly. Only the values are spoken live. Run the parts in a region close to the Gulf. If the model is slow, play a short filler ("One moment") from the recorded set, never improvised speech.

**2. Never saying anything that isn't on the call list.**
The model chooses an outcome; it doesn't generate speech. Code maps each outcome to a script line, and the script only fills in fields from the call list. Questions outside the script ("Can you also check my other booking?") map to `asked for a human`: the agent says a fixed line and hands over. To the wrong person, it repeats nothing beyond the hotel name: no amounts, no guest details.

**3. Calls that don't go to plan.**

| Situation | What the agent does | Written back |
| --- | --- | --- |
| No answer | Hang up; retry up to 3 times, during the hotel's local business hours, at least 2 hours apart | `no answer`, attempt count |
| Voicemail (machine detected) | Leave a fixed callback message with no booking details, or none at all if Finance prefers | `voicemail` |
| Wrong person | Ask once for the reservations or accounts contact, then end the call | `wrong person`, any new contact given |
| Asks to stop calling | Apologise, confirm, end the call, and put the number on a do-not-call list straight away | `do not call`, number suppressed |

## Cost per completed 3-minute call (to a UAE mobile)

| Part | Basis | Cost, USD |
| --- | --- | --- |
| Telephony (Twilio, UAE mobile) | $0.2995/min × 3 | 0.899 |
| Answering-machine detection | $0.0075 per call | 0.008 |
| Speech-to-text (Deepgram Nova-3 multilingual, streaming) | $0.0092/min × 3 | 0.028 |
| Model (gemini-3.1-flash-lite) | about 6 turns × 300 input + 15 output tokens | 0.001 |
| Text-to-speech (Google Chirp 3 HD) | about 900 characters × $30 per million | 0.027 |
| **Total** | | **about 0.96** |

**What I'd change first: telephony, which is about 93% of the cost.**
- Use a local carrier route (bring-your-own-carrier, or local numbers in each country), which also raises answer rates.
- Call less: ask on WhatsApp or email first (Mission 3) and phone only when there's no reply.

The model costs about a tenth of a cent per call.

## Several countries and languages

- The call list carries the contact's language and time zone.
- The orchestrator only dials during that country's local business hours, using a local caller ID.
- Every script line is written and checked by a person in each language (Arabic and English first). Scripts are never translated live.
- Speech-to-text runs in multilingual mode, and text-to-speech uses a voice for each language.
- Recording rules and the need to announce recording differ by country, so the opening line includes a country-specific recording notice.

## When the call goes to a person

1. The contact asks for a human.
2. The answer is unclear twice in a row.
3. The hotel gives a **different value**. That's a dispute, and a person should negotiate it.
4. Anything outside the one detail being confirmed.

During business hours this is a warm transfer. Otherwise a callback is booked. Either way, the case is updated with the transcript, so the person doesn't have to ask again.

**Weakest point:** answering-machine detection and end-of-speech detection are imperfect on noisy hotel lines. A wrong guess means talking over someone or leaving an odd voicemail. **I'd build next** a small test set of recorded calls (silence, hold music, voicemail, Arabic and English answers) to measure both before going live.

# Mission 3 sketch: WhatsApp to Slack bridge

**Design in one line:** a small bridge service between the WhatsApp Business Platform and Slack. Every supplier message becomes a post in that supplier's Slack channel. **A team reply leaves Slack only when it @mentions the agent**, so ordinary thread replies stay internal by design.

```mermaid
flowchart LR
    subgraph In[Supplier to channel]
      WA[Supplier on WhatsApp] --> WH[WhatsApp webhook]
      WH --> B1[Bridge: check signature,<br/>skip duplicate message ids]
      B1 --> R{Number known?}
      R -- yes --> P[Post in the supplier's channel,<br/>in the open case thread]
      R -- no --> U[Post to the supplier-intake channel<br/>with the number masked,<br/>a person links it]
    end
    subgraph Out[Reply to supplier]
      TM[Team member in the thread] -- mentions the agent --> EV[Slack event]
      EV --> B2[Bridge: check signature, reply in under 3 s,<br/>skip duplicate event ids and the bot's own posts]
      B2 --> A[Agent: send / draft / translate / summarise]
      A -- draft or translation --> C[Back into the thread with a<br/>Send button, a person confirms]
      A -- confirmed text --> W{24-hour window open?}
      W -- yes --> F[Send free-form WhatsApp message]
      W -- no --> TP[Send an approved template<br/>that invites a reply]
      F --> S[Delivery status posted in the thread]
      TP --> S
    end
```

## The three hardest problems

**1. Sending to the right supplier and only what's meant for them.**
- A **number → supplier → channel** table, kept by Ops, decides where a message goes. Each supplier has one channel, and each open case has one thread.
- An **unknown number** is never auto-answered or guessed. It goes to `#supplier-intake` with the number masked (`+971 5X XXX 1234`). A person links it to a supplier, and its held messages are then posted to that supplier's channel.
- A reply goes out **only** when someone @mentions the agent. Plain thread replies are internal notes and never leave Slack.
- A draft or translation is posted back into the thread first. It goes to the supplier only after a person presses **Send**.

**2. No duplicates and no loops.**
- Both platforms retry when a delivery isn't acknowledged. The bridge stores each WhatsApp message id and each Slack event id, and processes each one once. It answers Slack within 3 seconds and does the real work afterwards.
- It ignores messages posted by its own bot (Slack `bot_id`) and WhatsApp delivery-status callbacks.
- So a message the bridge posts can never trigger the bridge again.

**3. WhatsApp's 24-hour window.**
- Free-form replies are allowed only within 24 hours of the supplier's last message. After that, the business can send only a pre-approved template.
- When the window is closed, the bridge doesn't send the team's text. It sends a utility template ("We have an update on booking {ref}. Please reply to continue.") and tells the thread the window was closed. When the supplier replies, the window reopens and the held text goes out.
- The thread always shows the time left in the window, so the team knows before writing.

## The agent in the thread

| Command | What it does | Model? | Model cost per message* |
| --- | --- | --- | --- |
| `@agent send <text>` | Sends the text exactly as written | No | $0 |
| `@agent draft` | Drafts a reply from the thread and the case details, for a person to edit and send | Yes | about $0.0003 (about 600 input, 120 output tokens) |
| `@agent translate <lang>` | Translates the last supplier message, or a draft, for example to or from Arabic | Yes | about $0.0004 (about 200 input, 200 output tokens) |
| `@agent summarise` | Summarises a long thread for whoever picks up the case | Yes | about $0.0006 (about 1,500 input, 150 output tokens) |

\*On gemini-3.1-flash-lite, paid tier. **WhatsApp's own fee is usually bigger than the model's.** Since 1 October 2026, Meta charges for service messages after the first 1,000 free per business number each month, and charges for utility templates even inside the open window. Paid model tiers matter too: on Gemini's free tier, prompts can be used to improve Google's products, so supplier messages must go through the paid tier.

## Protecting numbers and messages

- Phone numbers are stored encrypted in the bridge and **masked in Slack**. Only the bridge can see full numbers.
- Supplier channels are private, and access follows the Finance team's membership.
- The bridge keeps message ids and delivery state for 30 days, for deduplication and audit. It keeps no message text.
- Message text lives in Slack under Wego's retention policy. I'd propose 12 months for supplier cases, to be confirmed with Legal against UAE and Saudi data-protection rules.
- Model calls send only the thread text needed, with phone numbers removed.

## What changes with Microsoft Teams instead of Slack

- The bridge becomes a **Teams bot**, registered through Azure Bot Service, and installed in each supplier's channel.
- Mentions arrive as bot activities. Posting into a channel without a user action needs a saved conversation reference, created when the bot is installed.
- The **Send** button becomes an Adaptive Card action.
- Identity and permissions run through Microsoft Entra ID instead of Slack scopes.

The routing table, deduplication, the window logic and the agent commands don't change. That's the reason to keep them in the bridge rather than in a Slack-specific app.

**Weakest point:** the number → channel table is kept by hand, and a supplier who writes from a personal phone ends up in intake every time. **I'd build next** self-service linking: the first message from an unknown number gets a template asking for a booking reference, and a person confirms the match with one click.