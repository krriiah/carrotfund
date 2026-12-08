# Carrot Exchange Bot

## Overview

On every market tick (:00, :20 and :40, plus a short delay), the bot:

1. **Reads the market:** sends `>m`, `>fx` and `>p` in its channel and parses Carroteh's replies.
2. **Logs data:** stores prices, per-tick moves, regime, inflation, the policy rate and AMO status in a local SQLite database (`carrot.db`).
3. **Trades:** runs one **live strategy** against the bot's own wallet.
4. **Simulates (optional):** runs every other strategy on a paper portfolio for comparison.

It sends the owner a DM for each trade, and on regime changes, policy rate changes, AMO Emergency Meetings and errors.

## Strategies

| Name | Rules |
|---|---|
| `equal_weight` | Buys all six stocks once, as evenly as whole shares allow, then holds. A stock whose single share is far larger than an equal allocation is skipped. |
| `dip_buyer` | Buys any stock that falls 12% or more in one tick. Sells at +10% or after 18 open-market ticks (6 hours). Holds at most 3 positions. |
| `sus_cycle` | Buys SUS at or below 6. Sells one third at 40 and half the remainder at 48. Exits fully if a recession begins while SUS is above 12. |
| `regime_rotation` | Holds CRT and SUS during Expansion or Boom, and HNK and FMR during Recession. Trades only on regime changes. |
| `amo_carry` | Holds AMO to earn its daily interest. Sells all AMO at the first Emergency Meeting warning. |
| `sus_cycle_carry` | `sus_cycle`, with uninvested cash held in AMO between Emergency Meetings. |
| `random_baseline` | Places one random trade with 10% probability each tick. Used as a control. |

**Trading assumptions:**
- **Fees:** stock trades cost 1% each way, and currency trades 0.5% each way.
- **Closed market:** no stock trades are placed while the market is closed, and holding-period timers pause.

## Commands

Only the owner (`OWNER_ID`) can use these. They work in any channel the bot can see, or in DMs.

| Command | Description |
|---|---|
| `!cb status` | Live strategy, dry run and paper trading settings, the list of strategies (live one marked), and current market conditions |
| `!cb lb` | Leaderboard of paper portfolios and the live wallet (`LIVE`) |
| `!cb live <name>` / `!cb live off` | Set or disable the live strategy |
| `!cb dry on` / `!cb dry off` | **On:** live orders are simulated and sent to you by DM. **Off:** real trades |
| `!cb paper on` / `!cb paper off` | Enable or disable paper simulation of the other strategies |
| `!cb reset paper` | Reset all paper portfolios to the starting balance |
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
| `OWNER_ID` | Your user ID. You receive alerts and can use `!cb` commands |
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

Version numbers:
- **Feature changes** raise the version by 0.1: `v1.3` → `v1.4`.
- **Very minor changes** (wording, documentation, small fixes) add a digit: `v1.3` → `v1.31` → `v1.32`.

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
| `test_parsers.py` | Parser tests against recorded Carroteh output |
| `setup.sh` | Server installation and service setup |
| `VERSION`, `CHANGELOG.md` | Current version and release notes |
| `start.command`, `start.bat` | Local launchers |
