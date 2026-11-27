# Milestone 0 findings (2026-11-26)

These were checked against live data and the installed libraries. Parts that need a Discord application are still open.

## Settled

### Baseline and current game versions
These come from comparing game data (heroes, abilities, items, weapons) between consecutive client versions from 6848 to 6871.

| Step | Gameplay values changed |
|---|---|
| 6849 → **6851** | 52 values across 20 subjects; these match the 11-04 notes (Baba, Celeste, Apollo Riposte and others) |
| 6851 → 6868 (11 builds) | **0** |
| 6868 → **6871** | 300 values across 108 subjects (the 11-26 patch) |

- **Baseline = 6851** and **current = 6871**. 6871 matches `ClientVersion` in your local `steam.inf`.
- Most builds change no gameplay values. The patch detector must compare values, not version numbers.
- The 11-23/24 builds touched map props (werewolf bottles, soul bags), which this comparison ignores. Map and NPC data (`/v1/assets/misc-entities`, `npc-units`) can be added if wanted.

### Win-rate windows
The baseline window runs from 2026-11-05 05:03 UTC (11-04 notes posted) to 2026-11-26 17:21 UTC.
- Phantom+ ranked: about 65,000 matches; the smallest hero sample is about 5,600. That is enough for a reliable high-rank view.
- The current patch, about 4 hours in: about 3,800 ranked matches, smallest hero sample about 200. It shows as **provisional**, as planned.

### Item stats
- **Tier 5 (17 items, listed cost 9999) are Street Brawl items.** They have no ranked/normal data and 45k–207k matches each in Street Brawl. They are left out of the normal tier lists, but their changes are still tracked. A Street Brawl tab is possible later.
- `net_worth_by_*` buckets mean **net worth when the item was bought**. The average buy time rises steadily with the bucket.
  - `final_net_worth_by_*` means net worth at game end, which is mostly a proxy for who won. Example: Boundless Spirit win rate goes 12% → 65% across final net-worth buckets.
  - Item tiers will compare items against same-tier items bought at similar net worth.
- 156 of 173 shop items have ranked data. The 17 missing are exactly the tier-5 items.

### Library support (discord.py 2.7.1)
- Responding to a button with **Launch Activity** is supported (`interaction.response.launch_activity()`).
- Components V2 layouts (containers, media galleries) are supported.
- The library allows interactive buttons on a webhook message **only** when the webhook was fetched through the bot's own connection.
  - That fits the plan: the live bot edits with buttons; autonomous mode uses link buttons only.
- There is no built-in helper for the Entry Point command handler type. If needed, it is one raw API call.

### Webhook buttons (tested in #deadlock-test)
- Checked with `scripts/probes/m0_discord.py`.
- The bot creates an ordinary webhook (type 1, "incoming"), but Discord records the bot's application ID on it (`application_id = 1575641644974342237`). That makes it application-owned.
- A message sent through it with an interactive button and a link button was accepted with both buttons intact.
- **Clicks reach the bot.** The owner clicked twice; both clicks arrived and each got a private reply.
- The dashboard design stands: the live bot edits the message with working buttons, and autonomous mode uses link buttons only.
- Small catch for the code: discord.py 2.7.1 does not expose a webhook's `application_id`. Read it from the raw API when needed.

### Activity (tested in #deadlock-test)
**Setup**
- Activities are enabled in the Developer Portal.
- The root URL mapping is `/` → `cxmxr.github.io/deadlock-tracker`. The portal wants the target with no `https://`.
- The test page is published from the `gh-pages` branch of the public repo `cxmxr/deadlock-tracker`. That branch holds only the page, the library and a README. The commit uses the GitHub noreply address.
- The library is `@discord/embedded-app-sdk` 2.5.0 (MIT), bundled by esm.sh as one self-contained file of 159 KB that loads nothing else. It is served next to the page, because Discord's sandbox blocks outside requests.

**Results**
- **The page loads from GitHub Pages through Discord's proxy.** The owner saw it open inside Discord with "SDK handshake: ok", and the table sorted on their device.
- **Launching from a button works.** The button responds with `launch_activity()`.
  - The bot received four clicks: three from the owner and one from a second account. Discord accepted the launch every time.
  - The owner confirmed the window opened. For the second account, only the accepted launch is confirmed, not what they saw.
- **No automatic channel message.** After all four launches, the only message in the channel was the bot's own test message.
- Discord auto-created an Entry Point command, `launch` (type 4, handler 2 = Discord handles it). Launching from the App Launcher that way may post a message. The button route avoids it.
  - Switching the handler to "app handles it" can be done later with one API call, if the App Launcher route should also stay silent.

## Still open
1. With the channel set read-only, do members' slash commands still work? This needs a non-admin account to try it. The buttons are the main route either way.
