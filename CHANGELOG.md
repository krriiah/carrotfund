# Changelog

## v1.7.2
- Live trades no longer send a DM when they go through; they are still logged in the `trades` table. A DM still arrives when a trade fails.

## v1.7.1
- After `!cb live` switches to a fair-value strategy, it sells holdings left by the previous strategy beyond its own limit (1 stock for `fair_switch`, 2 for the others) on the next tick, instead of keeping them until each one recovered.

## v1.7.0
- New strategies built on each stock's fair value (a slow average of its price, which prices drift back toward): `mean_reversion`, `mean_rev_daytime`, `mean_rev_no_sus` and `fair_value_tilt`, the every-tick `fair_switch`, `fair_scalp` and `fair_rotate`. They start from the last three days of logged prices.
- `monkey`, a joke strategy that doubles as a control: it holds a random stock and swaps at random. Its type tag is MNKY.
- The SIGNAL type tag is now SIGN.
- `!cb lb` ends with a chart of every strategy and the wallet since the last reset, one point per tick, on a log scale. Lines are coloured like the TYPE tags, the live strategy is amber, the wallet is white, and each line ends in its rank.
- Leaderboard bars sit right after the names, with a short side for losses and more room for gains.
- Removed `momentum`, `reversal`, `trend_3`, `sus_flip`, `volatility_chaser` and `regime_rotation` (each lost more than 25% when replayed on Dec 8–18 prices), and `dip_buyer`, `sus_cycle` and `amo_carry`. Their paper data is cleared on startup.

## v1.6.0
- Anyone in the server can use `!cb lb`, `!cb status` and `!cb strats`, limited to one command every 10 seconds per person. For them, `!cb` or `!cb help` lists just those three. Settings, trades, `say`, `tick`, `reset` and `update` stay limited to the owner and to users listed in the new optional `ADMIN_IDS` setting in `.env`.

## v1.5.6
- A single missed reply no longer pauses the bot. If Carroteh's answer doesn't come through in time, the bot looks for it in the channel and waits once more before deciding Carroteh is down. Commands are never re-sent, so a trade can't go through twice.
- The "Carroteh isn't responding" DM names the command that went unanswered.

## v1.5.5
- Overnight, the bot stops posting commands after the closing bell and resumes at the opening bell. Emergency Meeting warnings in #market-news are still handled while it sleeps.
- If Carroteh stops replying, the bot DMs once, pauses, retries once an hour (or as soon as Carroteh posts anywhere the bot can see), and DMs once when it's back.

## v1.5.4
- `!cb lb`, `!cb status` and `!cb strats` reply with terminal-style images (JetBrains Mono, amber on black) that render the same on desktop and mobile. The leaderboard shows a bar per strategy and adds a DAY column once a day of history exists.
- Text cards use matching colors: amber for information and alerts, green for things that went through, red for problems.

## v1.5.3
- `!cb status` and the Online DM are short lines instead of a grid of boxes.
- The command list is grouped into Info, Settings and Actions.
- Order DMs say what happened ("✅ Bought 2 CRT") with only the first line of Carroteh's reply.

## v1.5.2
- `!cb lb` is a ranked list again, one line per strategy, that wraps cleanly on mobile.
- `!cb strats` uses short one-line descriptions; the fee-filter note moved to the footer.

## v1.5.1
- Full strategy names are back (`equal_weight`, `dip_buyer`, …); saved settings and history carry over, and short names still work in `!cb live`.
- `!cb lb` uses one box per strategy instead of a fixed-width table, so it fits any screen: your wallet at the top, then strategies ranked with return since reset, value, and last tick / last day.

## v1.5
- Shorter strategy names everywhere (commands, `!cb strats`, the leaderboard and DMs): `eq_wt`, `eq_rebal`, `dip`, `sus_cyc`, `regime`, `amo`, `momentum`, `reversal`, `trend_3`, `sus_flip`, `vol_chs`. Saved settings and history carry over from the old names, and old names still work in `!cb live`.
- Every message the bot sends is now a card in the same style: green for normal messages, gold for alerts, red for problems. Includes command replies, trade fills, regime and rate changes, and errors.
- `!cb status` shows settings and the market as labelled fields, including AMO's current rate.

## v1.4.6
- `!cb lb` is a green embed with a compact table that fits on mobile: short strategy names, value, return since reset, points vs LIVE, last tick and last day.

## v1.4.5
- `!cb lb` shows, for each strategy, the total return since the last reset, the gap to LIVE in percentage points, and the return over the last tick and the last day.

## v1.4.4
- New strategy `equal_rebalance`: like `equal_weight`, but checks once a day (first open-market tick) and re-evens the holdings when any stock is more than 10 percentage points off its equal share.

## v1.4.3
- Internal improvements.

## v1.4.2
- Help and documentation cleanup.

## v1.4.1
- `!cb lb`: removed the explanatory line under the table.

## v1.4
- Carroteh posts in channels other than the bot's own (e.g. #market-news) are saved to a new `news` table, for later analysis.

## v1.3.1
- The "Emergency Meeting has ended" DM now includes AMO's current interest rate.

## v1.3
- `!cb reset paper` starts every paper portfolio at the live wallet's current net worth, and `!cb lb` measures all returns (including LIVE) from that value.
- `!cb status` shows settings and the market only; the strategy list is back in `!cb strats` (live one marked).

## v1.2.1
- `!cb reset paper` shows every strategy at the starting balance immediately, instead of after the next tick.
- `!cb lb` notes when paper trading is off.

## v1.2
- Fee filter for `momentum`, `reversal`, `trend_3`, `sus_flip` and `volatility_chaser`: they only trade when the new position's signal beats the current one by more than `MIN_EDGE` (2 percentage points, about the round-trip fee). In a replay of past prices this cut their trade counts roughly in half.

## v1.1
- Added five strategies that re-evaluate every tick: `momentum`, `reversal`, `trend_3`, `sus_flip`, `volatility_chaser`.
- Removed `random_baseline` and `sus_cycle_carry` (10 strategies total). Their paper data is cleared automatically.
- Strategies are listed in the same format as the command list, with the live one marked **(live)**.

## v1.0.4
- README: documented the version numbering scheme.

## v1.0.3
- The bot's Discord status shows its version and live strategy (e.g. `v1.0.3 · equal_weight`), with "(dry run)" when live trades are simulated.

## v1.0.2
- `!cb status` shows all settings (live strategy, dry run, paper trading), every strategy with the live one marked, and market conditions. `!cb strats` is removed.
- The bot reports its version from the `VERSION` file in `!cb status` and the startup DM.

## v1.0.1
- README: removed the introductory paragraph.

## v1
- Initial release: market logging, live strategy execution, paper trading, owner commands and self-update via `!cb update`.
