# Deadlock tracker

A Discord bot and web page that track Deadlock patches: what each patch buffed, nerfed, added or removed, and how win, pick and ban rates moved since the previous patch. Work in progress.

Data comes from Valve's Steam announcements and [deadlock-api.com](https://deadlock-api.com/), a free community service. Not affiliated with or endorsed by Valve.

## Status

| Milestone | State |
|---|---|
| 0. Prove the risky parts | Done (except slash commands in a read-only channel). See [docs/milestone-0-findings.md](docs/milestone-0-findings.md) |
| 1. Load baseline and current patches | Done: notes, game versions, game data, stats per window and bracket |
| 2. Buff/nerf rules and game-data comparison | Done: 100% of buff/nerf labels right on 327 hand-labelled lines (87% of true buffs/nerfs labelled, the rest left "changed") |
| 3. Stats and tiers | Done: hero and item tier lists, movement beyond sampling noise, Phantom+ comparison; tuned in `tiers.yaml` |
| 4. Web page | Done: Overview, Heroes, Items and Patch changes tabs; sorting, filters, detail panel with trend and matchups; works on phones |
| 5. Live bot | Done: Steam-triggered refreshes, dashboard message with chart, private views, slash commands, watchlist DMs |
| 6. Autonomous mode | Built: `deadtrack auto` and `.github/workflows/update.yml`; runs once pushed and the secret is set |
| 7. Go live | Startup task script ready; moving to `#deadlock` waits on the owner |

## Running it

**Live bot (this PC).** `.venv\Scripts\python -m deadtrack live --channel deadlock-test`. The channel is remembered after the first run.
- It owns the dashboard message in that channel and renews a 2-hour "live" lease every hour.
- It refreshes when Steam finishes installing a new Deadlock build, retrying after 5 min, 15 min, 30 min, 1 h, 3 h and 6 h until new notes appear. It also refreshes once a day, at startup, and when someone opens data older than 12 hours.
- Buttons and `/hero`, `/item`, `/patch`, `/status`, `/help`, `/watch` reply privately. `/admin refresh|pause|setup` need Manage Server.
- Logs: `logs\live.log`.
- To start it at log-in with no window: `powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1` (add `-Remove` to undo).

**Autonomous mode (GitHub Actions).** `.github/workflows/update.yml` runs every 3 hours (or by hand).
- It refreshes, publishes the web page to GitHub Pages, and updates the dashboard only while the live bot's lease has expired.
- In that mode the message shows just the "Browser ↗" link.
- Setup, in the repository's Settings > Secrets and variables > Actions:
  - secret `DEADTRACK_WEBHOOK_URL`: the URL in `data\local\webhook_url.txt`;
  - variable `DEADTRACK_MESSAGE_ID`: the `message_id` in `data\local\bot.json`.
- Optional: put a fine-grained GitHub token (this repository only, "Actions: read and write") in `.env` as `GITHUB_TOKEN=`. The live bot then asks GitHub to rebuild the page right after a new patch, instead of waiting for the next 3-hour run.

## Use

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m deadtrack refresh      # fetch new posts, game data, stats
.venv\Scripts\python -m deadtrack status       # what is tracked, and how complete
.venv\Scripts\python -m deadtrack changes      # buffs/nerfs per hero and item (add --lines for every line)
.venv\Scripts\python -m deadtrack tiers heroes # tier list (--bracket phantom_plus, --window baseline)
.venv\Scripts\python -m deadtrack tiers items --cost 3200
.venv\Scripts\python -m deadtrack hero wraith  # one hero: rates, tier, trend, patch lines
.venv\Scripts\python -m deadtrack meta         # risers, fallers, bans, Phantom+ disagreements
.venv\Scripts\python -m deadtrack site         # build the dashboard into ./site
.venv\Scripts\python -m http.server 8765 -d site   # then open http://127.0.0.1:8765
.venv\Scripts\python -m pytest                 # offline tests
```

Wrong label? Add a line to `overrides.yaml`; the next refresh applies it.
Tier lists disagree with you? Edit `tiers.yaml` and rerun `tiers`; no network is needed.

Everything fetched or derived is saved under `data/`, which is git-ignored. The Discord token (and optional GitHub token) live in `.env`, also git-ignored. `data/local/` holds the Discord IDs, the webhook token and watchlists; it is never published, not even to the data branch.

## How tracking works

- **No backfill.** On the first run, the newest patch becomes *current* and the one before it the *baseline*. Nothing older is fetched.
- **Rolling forward.** A new patch post makes current the baseline. Posts with fewer than 10 change lines are hotfixes, folded into the current patch.
- **Game versions.** Each patch is matched to the client build that changed gameplay values just before its notes.
- **Stats windows.** Each window runs from 30 minutes after a patch's notes to the next patch's notes. It is collected for all ranked matches and for Phantom+.
- **Labels.** Each note line becomes ▲ buff, ▼ nerf, ◆ changed, 🔧 fix, ✚ new, ✖ removed, or · interface. A line is only called a buff or nerf when its numbers or wording say so and a rule knows which direction helps; otherwise it is "changed". General lines (economy, objectives) are never a buff or nerf to one hero.
- **Game-data check.** The build before a patch is compared with the build after it.
  - Note lines whose numbers appear in the game data are "confirmed".
  - Heroes, abilities or items whose values changed without being in the notes are listed as unlisted changes.
  - A change applied to most heroes at once is reported once, as a global change.
- **Hero tiers.** Each hero gets a blended score: 70% win rate (pulled toward 50% for small samples) and 30% presence (pick + ban rate). The score is standardised across heroes and cut into S–D.
- **Item tiers.** Items are tiered within each cost: 70% win rate against same-cost items bought at the same net worth, and 30% buy rate.
- **Movement.** A win-rate change since the patch counts as real only when it is at least 2.58 standard errors and 0.5 points. Before that it shows as within sampling noise.
