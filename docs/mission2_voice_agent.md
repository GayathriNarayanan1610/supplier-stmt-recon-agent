# Mission 2 sketch: voice agent that confirms one detail

**Design in one line:** a cascade of parts — telephony, streaming speech-to-text, a small model, text-to-speech — in which **the model never writes what the agent says**. It only sorts the hotel's answer into a fixed outcome. Every sentence the agent speaks is a pre-approved script line, filled with values from the call list.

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

Prices: [Twilio Voice, UAE](https://www.twilio.com/en-us/voice/pricing/ae); [Twilio answering-machine detection](https://twilio.com/voice/pricing/lu); [Deepgram Nova-3 rates](https://soniox.com/pricing/stt/soniox-vs-deepgram); [Google Cloud Text-to-Speech](https://cloud.google.com/text-to-speech/pricing?hl=es); Gemini as in `recon/prices.py`. Checked 27 Nov 2026.
