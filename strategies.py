"""Trading strategies.

Each strategy receives the market snapshot (ctx), a portfolio (pf) and a dict of its
own persisted state (st), and returns a list of orders:

    ("buy",     "SUS", 0.5)    spend 50% of available cash on SUS
    ("buy_qty", "SUS", 12)     buy exactly 12 shares
    ("sell",    "SUS", "all")  or a share count, e.g. ("sell", "SUS", 300)
    ("fxbuy",   "AMO", 0.98)   spend 98% of available cash on AMO
    ("fxsell",  "AMO", "all")

Sells are executed before buys, and buy fractions apply to the cash available after
the sells. Paper portfolios start with START_CASH (default 1,000).
"""
from datetime import datetime
from zoneinfo import ZoneInfo


class Strategy:
    name = "base"
    description = ""

    def decide(self, ctx, pf, st) -> list:
        return []


class AmoCarry(Strategy):
    name = "amo_carry"
    description = "hold AMO for its daily interest; sell it all at the first Emergency Meeting warning"

    MIN_RATE = 1.5  # %/day; below this the interest doesn't cover the 1% round-trip spread

    def decide(self, ctx, pf, st):
        amo = ctx.fx.get("AMO")
        if not amo:
            return []
        holding = pf.fx.get("AMO", 0) > 0
        if amo["status"] != "clear":
            return [("fxsell", "AMO", "all")] if holding else []
        if not holding and amo["rate"] >= self.MIN_RATE and pf.cash > 50:
            return [("fxbuy", "AMO", 0.98)]
        return []


class SusCycle(Strategy):
    name = "sus_cycle"
    description = "buy SUS at 6 or below; sell in steps at 40 and 48; exit if a recession starts"

    BUY_AT, CRASH_EXIT_ABOVE = 6.0, 12.0
    TIERS = ((40.0, 1 / 3), (48.0, 0.5))

    def decide(self, ctx, pf, st):
        sus = ctx.prices.get("SUS")
        if sus is None or not ctx.open:
            return []
        held = pf.shares.get("SUS", 0)
        tiers = st.setdefault("tiers", [])
        recession_started = ctx.regime == "Recession" and ctx.prev_regime not in (None, "Recession")
        if held and recession_started and sus > self.CRASH_EXIT_ABOVE:
            tiers.clear()
            return [("sell", "SUS", "all")]
        if not held and sus <= self.BUY_AT:
            tiers.clear()
            return [("buy", "SUS", 0.97)]
        if held:
            for level, frac in self.TIERS:
                if sus >= level and level not in tiers:
                    tiers.append(level)
                    q = int(held * frac)
                    return [("sell", "SUS", q)] if q else []
        return []


class RegimeRotation(Strategy):
    name = "regime_rotation"
    description = "CRT + SUS in Expansion/Boom, HNK + FMR in Recession; trades only when the regime changes"

    def decide(self, ctx, pf, st):
        if not ctx.open or not ctx.regime or st.get("regime") == ctx.regime:
            return []
        want = ["HNK", "FMR"] if ctx.regime == "Recession" else ["CRT", "SUS"]
        st["regime"] = ctx.regime
        orders = [("sell", t, "all") for t, q in pf.shares.items() if q and t not in want]
        missing = [t for t in want if not pf.shares.get(t)]
        for i, t in enumerate(missing):
            orders.append(("buy", t, 0.98 / (len(missing) - i)))
        return orders


class DipBuyer(Strategy):
    name = "dip_buyer"
    description = "buy any stock after a 12%+ one-tick drop; sell at +10% or after 6 hours (max 3 positions)"

    DROP, TAKE_PROFIT, MAX_TICKS, MAX_POS = -12.0, 1.10, 18, 3

    def decide(self, ctx, pf, st):
        if not ctx.open:
            return []
        pos = st.setdefault("pos", {})
        orders = []
        for t in list(pos):
            if not pf.shares.get(t):
                pos.pop(t)
                continue
            pos[t]["ticks"] += 1
            if ctx.prices.get(t, 0) >= pos[t]["entry"] * self.TAKE_PROFIT or pos[t]["ticks"] >= self.MAX_TICKS:
                orders.append(("sell", t, "all"))
                pos.pop(t)
        regime_changed = ctx.prev_regime is not None and ctx.regime != ctx.prev_regime
        for t, chg in sorted(ctx.now.items(), key=lambda kv: kv[1]):
            if (chg <= self.DROP and t not in pos and not pf.shares.get(t)
                    and not regime_changed and len(pos) < self.MAX_POS):
                orders.append(("buy", t, 1 / (self.MAX_POS - len(pos))))
                pos[t] = {"entry": ctx.prices[t], "ticks": 0}
        return orders


def equal_share_targets(prices: dict, budget: float) -> dict:
    """Whole-share quantities that split `budget` as evenly as possible across the stocks.
    A stock whose single share is far larger than an equal slice is left out."""
    cost = {t: p * 1.01 for t, p in prices.items()}
    allocation = budget / len(cost)
    picks = sorted(t for t in cost if cost[t] <= allocation * 1.5) or sorted(cost, key=cost.get)[:1]
    target = budget / len(picks)
    qty, spent = {t: 0 for t in picks}, 0.0
    while True:  # add one share at a time to the stock furthest below its target
        options = [t for t in picks if spent + cost[t] <= budget and (qty[t] + 1) * cost[t] <= target * 1.25]
        if not options:
            break
        t = min(options, key=lambda t: (qty[t] + 1) * cost[t])
        qty[t] += 1
        spent += cost[t]
    return qty


class EqualWeight(Strategy):
    name = "equal_weight"
    description = "buy all six stocks once, as evenly as whole shares allow, then hold"

    def decide(self, ctx, pf, st):
        if st.get("done") or not ctx.open or not ctx.prices:
            return []
        qty = equal_share_targets(ctx.prices, pf.cash * 0.995)  # small buffer for price movement
        orders = [("buy_qty", t, q) for t, q in qty.items() if q]
        if orders:
            st["done"] = True
        return orders


class EqualRebalance(Strategy):
    name = "equal_rebalance"
    description = "equal_weight, but once a day re-evens the holdings if any stock is more than 10 points off its equal share"

    DRIFT = 10.0  # percentage points away from the equal share that triggers a rebalance

    def decide(self, ctx, pf, st):
        if not ctx.open or not ctx.prices:
            return []
        today = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
        if st.get("day") == today:
            return []
        st["day"] = today
        holdings = {t: q * ctx.prices[t] for t, q in pf.shares.items() if q and t in ctx.prices}
        total = pf.cash + sum(holdings.values())
        targets = equal_share_targets(ctx.prices, total * 0.98)  # leave room for fees on the trades
        if holdings:
            share = 100 / len(targets)
            drift = max(abs(100 * holdings.get(t, 0) / total - (share if t in targets else 0))
                        for t in set(targets) | set(holdings))
            if drift <= self.DRIFT:
                return []
        orders = []
        for t in sorted(set(targets) | set(pf.shares)):
            diff = targets.get(t, 0) - pf.shares.get(t, 0)
            if diff < 0:
                orders.append(("sell", t, "all" if targets.get(t, 0) == 0 else -diff))
            elif diff > 0:
                orders.append(("buy_qty", t, diff))
        return orders


# A new position must beat the current one by this many percentage points before the bot trades:
# about 1% fee to sell plus 1% to buy. Raise it for fewer, stronger trades; lower it for more.
MIN_EDGE = 2.0


def hold_only(pf, targets, budget_frac=0.99):
    """Orders that leave the portfolio holding exactly `targets` (equal split of cash for new ones).
    Positions already held in a target are kept as they are, to avoid paying fees to rebalance."""
    orders = [("sell", t, "all") for t, q in pf.shares.items() if q and t not in targets]
    missing = [t for t in targets if not pf.shares.get(t)]
    for i, t in enumerate(missing):
        orders.append(("buy", t, budget_frac / (len(missing) - i)))
    return orders


def switch_if_worth_it(pf, scores, min_edge=MIN_EDGE):
    """Hold the single highest-scoring stock, but only trade when its score beats the current
    holding's (or 0 when in cash) by more than min_edge."""
    if not scores:
        return []
    best = max(scores, key=scores.get)
    held = [t for t, q in pf.shares.items() if q]
    current = held[0] if held else None
    if best == current:
        return []
    current_score = scores.get(current, 0.0) if current else 0.0
    if scores[best] - current_score <= min_edge:
        return []
    return hold_only(pf, [best])


class Momentum(Strategy):
    name = "momentum"
    description = "all-in on this tick's biggest gainer; switches only when the new leader beats the current holding by more than the ~2% fee"

    def decide(self, ctx, pf, st):
        if not ctx.open:
            return []
        return switch_if_worth_it(pf, dict(ctx.now))


class Reversal(Strategy):
    name = "reversal"
    description = "all-in on this tick's biggest loser, betting on a bounce; switches only when the new drop beats the current one by more than the ~2% fee"

    def decide(self, ctx, pf, st):
        if not ctx.open:
            return []
        return switch_if_worth_it(pf, {t: -v for t, v in ctx.now.items()})


class Trend3(Strategy):
    name = "trend_3"
    description = "all-in on the best performer over the last 3 ticks; switches only when the new leader is ahead by more than the ~2% fee"

    LOOKBACK = 3

    def decide(self, ctx, pf, st):
        if not ctx.open or not ctx.prices:
            return []
        hist = st.setdefault("hist", [])
        hist.append(ctx.prices)
        del hist[:-(self.LOOKBACK + 1)]
        if len(hist) <= self.LOOKBACK:
            return []
        old = hist[0]
        returns = {t: 100 * (p / old[t] - 1) for t, p in ctx.prices.items() if old.get(t)}
        return switch_if_worth_it(pf, returns)


class SusFlip(Strategy):
    name = "sus_flip"
    description = "buy SUS after an up tick of more than 2%, sell after a down tick of more than 2%"

    def decide(self, ctx, pf, st):
        move = ctx.now.get("SUS")
        if not ctx.open or move is None:
            return []
        holding = bool(pf.shares.get("SUS"))
        if not holding and move > MIN_EDGE:
            return hold_only(pf, ["SUS"])
        if holding and move < -MIN_EDGE:
            return [("sell", "SUS", "all")]
        return []


class VolatilityChaser(Strategy):
    name = "volatility_chaser"
    description = "splits cash between the two biggest movers, up or down; swaps a holding only when a new mover is bigger by more than the ~2% fee"

    SLOTS = 2

    def decide(self, ctx, pf, st):
        if not ctx.open or not ctx.now:
            return []
        size = {t: abs(v) for t, v in ctx.now.items()}
        keep = [t for t, q in pf.shares.items() if q]
        for cand in sorted(size, key=size.get, reverse=True)[:self.SLOTS]:
            if cand in keep:
                continue
            if len(keep) < self.SLOTS:
                if size[cand] > MIN_EDGE:
                    keep.append(cand)
            else:
                weakest = min(keep, key=lambda t: size.get(t, 0.0))
                if size[cand] - size.get(weakest, 0.0) > MIN_EDGE:
                    keep[keep.index(weakest)] = cand
        return hold_only(pf, keep)


ALL = {s.name: s for s in (
    EqualWeight(), EqualRebalance(), DipBuyer(), SusCycle(), RegimeRotation(), AmoCarry(),
    Momentum(), Reversal(), Trend3(), SusFlip(), VolatilityChaser(),
)}
USES_AMO = {"amo_carry"}

# Earlier names, so saved settings and data carry over after renaming.
LEGACY_NAMES = {
    "boglehead": "equal_weight", "eq_wt": "equal_weight",
    "eq_rebal": "equal_rebalance",
    "falling_knives": "dip_buyer", "dip": "dip_buyer",
    "sussy_baka": "sus_cycle", "sus_cyc": "sus_cycle",
    "vibe_shift": "regime_rotation", "regime": "regime_rotation",
    "emergency_meeting": "amo_carry", "amo": "amo_carry",
    "vol_chs": "volatility_chaser",
}


def resolve(name):
    """Map an old or new strategy name to its current name (None if unknown or 'off')."""
    if not name or name == "off":
        return None
    name = LEGACY_NAMES.get(name, name)
    return name if name in ALL else None
