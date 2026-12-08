# Changelog

## v1.5
- Opportunity alerts also cover a stock you hold jumping 15%+ in one tick (a possible moment to take profit). Your holdings are looked up only when a jump happens.

## v1.49
- Help and documentation cleanup.

## v1.48
- `!cb lb`: removed the explanatory line under the table.

## v1.46
- Removed the price-spike alert: it only helps when you already hold the stock, which the bot can't see.

## v1.45
- Carroteh posts in channels other than the bot's own (e.g. #market-news) are saved to a new `news` table, for later analysis.

## v1.44
- Opportunity alerts by DM: a stock drops 12%+ or jumps 15%+ in one tick, or SUS is at 6 or below. Each alert repeats at most every 6 hours. Toggle with `!cb alerts on|off`; shown in `!cb status`.
- The "Emergency Meeting has ended" DM now includes AMO's current interest rate.

## v1.43
- `!cb reset paper` starts every paper portfolio at the live wallet's current net worth, and `!cb lb` measures all returns (including LIVE) from that value.
- `!cb status` shows settings and the market only; the strategy list is back in `!cb strats` (live one marked).

## v1.42
- `!cb reset paper` shows every strategy at the starting balance immediately, instead of after the next tick.
- `!cb lb` notes when paper trading is off.

## v1.41
- Fee filter for `momentum`, `reversal`, `trend_3`, `sus_flip` and `volatility_chaser`: they only trade when the new position's signal beats the current one by more than `MIN_EDGE` (2 percentage points, about the round-trip fee). In a replay of past prices this cut their trade counts roughly in half.

## v1.4
- Added five strategies that re-evaluate every tick: `momentum`, `reversal`, `trend_3`, `sus_flip`, `volatility_chaser`.
- Removed `random_baseline` and `sus_cycle_carry` (10 strategies total). Their paper data is cleared automatically.
- `!cb status` lists strategies in the same format as the command list, with the live one marked **(live)**.

## v1.31
- README: documented the version numbering scheme.

## v1.3
- The bot's Discord status shows its version and live strategy (e.g. `v1.3 · equal_weight`), with "(dry run)" when live trades are simulated. Updates when the strategy or dry run setting changes.

## v1.2
- `!cb status` now shows all settings (live strategy, dry run, paper trading), every strategy with the live one marked, and market conditions. `!cb strats` is removed.
- The bot reports its version from the `VERSION` file (e.g. `v1.2`) in `!cb status` and the startup DM.

## v1.1
- README: removed the introductory paragraph.

## v1
- Initial release: market logging, live strategy execution, paper trading, owner commands and self-update via `!cb update`.
