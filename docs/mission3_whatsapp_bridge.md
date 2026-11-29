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

**1. Sending to the right supplier, and only what's meant for them.**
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

Sources: [WhatsApp Business Platform pricing](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing) (rules effective 1 Oct 2026, checked 27 Nov 2026); [Gemini API pricing](https://ai.google.dev/pricing) (free-tier data use).
