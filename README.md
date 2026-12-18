# Carrot Exchange Bot

## Overview

On every market tick (:00, :20 and :40, plus a short delay), the bot:

1. **Reads the market:** sends `>m`, `>fx` and `>p` in its channel and parses Carroteh's replies.
2. **Logs data:** stores prices, per-tick moves, regime, inflation, the policy rate and AMO status in a local SQLite database (`carrot.db`). Carroteh posts in other channels the bot can read, such as #market-news, are saved to a `news` table.
3. **Trades:** runs one **live strategy** against the bot's own wallet.
4. **Simulates (optional):** runs every other strategy on a paper portfolio for comparison.

Give the bot **View Channel** and **Read Message History** in #market-news: Emergency Meeting warnings posted there make it sell AMO immediately instead of at the next tick.

`!cb lb`, `!cb status` and `!cb strats` reply with terminal-style images (the leaderboard ends with a chart of every strategy since the last reset, one point per tick, lines coloured by type) that look the same on desktop and mobile. Other messages are cards in matching colors: amber for information and alerts, green for things that went through, red for problems.

It sends the owner a DM when a live trade fails (successful trades are only logged in the `trades` table), and on regime changes, policy rate changes, AMO Emergency Meetings and errors.

## Strategies

| Name | Rules |
|---|---|
| `mean_reversion` | Tracks each stock's **fair value**: a slow average of its price (half-life 48 ticks). Buys when a stock is more than 2 typical tick moves below it, holds up to 2 stocks, and sells when the price is back at fair value or after 36 ticks (12 hours). |
| `mean_rev_daytime` | `mean_reversion`, but sells everything at the last ticks before the closing bell, so nothing is exposed to overnight gaps. |
| `mean_rev_no_sus` | `mean_reversion`, never buying SUS. |
| `fair_switch` | Every tick, puts everything in the stock furthest below fair value (at least 5% below to buy from cash). Switches only when another stock is more than 2% cheaper than the one held, about the round-trip fee; sells when the holding is back at fair value. |
| `fair_scalp` | Every tick, buys a stock (up to 2) that just fell at least 3% and is more than 2 typical moves below fair value. Sells at the first tick it is up 5% after both fees, if it drops 15%, or after 9 ticks (3 hours). |
| `fair_rotate` | Every tick, holds the 2 stocks furthest below fair value (more than 2 typical moves below to fill an empty slot). Swaps a holding only for a stock at least 1 typical move cheaper; sells a holding once it is back at fair value. |
| `fair_value_tilt` | Holds all six; once an hour re-weights toward stocks trading below fair value, trading only if a holding is more than 5 percentage points off its target. |
| `equal_weight` | Buys all six stocks once, as evenly as whole shares allow, then holds. |
| `equal_rebalance` | Like `equal_weight`, but once a day re-evens the holdings if any stock is more than 10 percentage points off its equal share. Adds a previously skipped stock once it fits. |
| `monkey` | A joke (type MNKY) and a control: holds one random stock and swaps to another random one on about a third of ticks. Shows what fees do to aimless trading. |

Why fair value: in the logged prices, a stock that is far from its average moves back toward it (half the gap closes in roughly 11–45 ticks depending on the stock), while one tick's move says nothing about the next. The fair-value strategies start from the last three days of logged prices, so they can trade from their first tick.

**Trading assumptions:**
- **Fees:** stock trades cost 1% each way, and currency trades 0.5% each way.
- **Closed market:** after the closing bell the bot stops posting commands until the opening bell; holding-period timers pause.

## Commands

Anyone in the server can use `!cb lb`, `!cb status` and `!cb strats` (one command every 10 seconds per person); `!cb` or `!cb help` shows them those three. Every other command is limited to the owner (`OWNER_ID`) and anyone listed in `ADMIN_IDS`. They work in any channel the bot can see, or in DMs.

| Command | Description |
|---|---|
| `!cb status` | Status image: live strategy and mode, paper trading, regime, inflation, policy and savings rates, and AMO's meeting status and rate |
| `!cb strats` | Strategy list image, with the live one highlighted |
| `!cb lb` | Leaderboard image: your wallet on top, then strategies ranked with a bar for their return since the last reset, plus last tick and last day; the live strategy is highlighted |
| `!cb live <name>` / `!cb live off` | Set or disable the live strategy |
| `!cb dry on` / `!cb dry off` | **On:** live orders are simulated and sent to you by DM. **Off:** real trades |
| `!cb paper on` / `!cb paper off` | Enable or disable paper simulation of the other strategies |
| `!cb reset paper` | Restart all paper portfolios at the live wallet's current value; leaderboard returns are measured from that value |
| `!cb tick` | Run a tick immediately |
| `!cb say <command>` | Send a Carroteh command and show the reply |
| `!cb update` | Pull the latest version from GitHub and restart |

Settings changed with commands persist across restarts and take precedence over `.env`.

## Configuration

Copy `.env.example` to `.env` and fill it in:

| Variable | Description |
|---|---|
| `DISCORD_TOKEN` | Bot token from the Discord Developer Portal |
| `CHANNEL_ID` | Dedicated channel where the bot sends commands |
| `CARROTEH_ID` | Carroteh's user ID |
| `OWNER_ID` | Your user ID. You receive DMs and can use every `!cb` command |
| `ADMIN_IDS` | Optional. Comma-separated user IDs who can also use every `!cb` command. DMs still go only to the owner |
| `LIVE_STRATEGY` | Initial live strategy (default `equal_weight`) |
| `DRY_RUN` | `1` to simulate live trades, `0` for real trades |
| `PAPER_TRADING` | `1` to simulate the other strategies |
| `START_CASH` | Starting balance for paper portfolios and leaderboard returns (default 1,000) |

## Deployment (Google Cloud e2-micro)

The bot runs as a `systemd` service on a free-tier e2-micro VM (Debian, us-east1/us-central1/us-west1, standard persistent disk).

**Initial setup:**
```bash
sudo apt-get install -y git
git clone https://github.com/krriiah/carrotfund.git carrot-bot
bash carrot-bot/setup.sh     # installs dependencies and creates .env
nano carrot-bot/.env         # fill in the token and IDs
bash carrot-bot/setup.sh     # installs and starts the service
```

**Updating:** run `!cb update` in Discord. The bot pulls the latest commit, reinstalls requirements and restarts. `.env` and `carrot.db` are not tracked by git and are left unchanged.

**Service management:**

| Action | Command |
|---|---|
| View logs | `sudo journalctl -u carrotbot -f` |
| Restart | `sudo systemctl restart carrotbot` |
| Stop and disable | `sudo systemctl disable --now carrotbot` |
| Enable and start | `sudo systemctl enable --now carrotbot` |

**Billing:**
- **During the free trial:** usage is covered by trial credit.
- **After the trial:** the account must be upgraded before the trial ends to keep the VM running. The e2-micro remains within the free tier.

**Running locally:** `start.command` (macOS) and `start.bat` (Windows) set up a virtual environment and run the bot without a server.

## Versioning

The current version is in the `VERSION` file, and each release is described in [CHANGELOG.md](CHANGELOG.md). `!cb status` and the startup DM show the running version.

Version numbers follow `major.minor.patch`:
- **Major** (`v1` → `v2`): a large overhaul.
- **Minor** (`v1.3` → `v1.4`): a new capability or a change to how trading works.
- **Patch** (`v1.4` → `v1.4.1` → `v1.4.2`): display and wording changes, command output, documentation and fixes.

Every change updates `VERSION` and adds an entry to `CHANGELOG.md`.

## Limitations

- **No buttons.** Bots cannot press Carroteh's buttons, so Treasury subscriptions, savings locks and deposits are not available.
- **Fill detection.** Whether an order filled is inferred from Carroteh's reply text.
- **Parsing.** Replies are parsed with regular expressions. If Carroteh changes its format, parsing may fail; raw replies are stored in the `raw` table for debugging, and `test_parsers.py` covers the known formats.
- **Long only.** The bot cannot short.

## Project structure

| File | Purpose |
|---|---|
| `bot.py` | Discord client, tick loop, live execution, commands |
| `strategies.py` | Strategy definitions |
| `engine.py` | Paper portfolios, fees, currency interest |
| `parsers.py` | Parsing of Carroteh replies |
| `store.py` | SQLite storage |
| `render.py` | Draws the leaderboard, status and strategy images |
| `fonts/` | JetBrains Mono (SIL Open Font License, see `fonts/OFL.txt`) |
| `test_parsers.py` | Parser tests against recorded Carroteh output |
| `setup.sh` | Server installation and service setup |
| `VERSION`, `CHANGELOG.md` | Current version and release notes |
| `start.command`, `start.bat` | Local launchers |
