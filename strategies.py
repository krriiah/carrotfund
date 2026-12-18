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
import math
import random
from datetime import datetime
from zoneinfo import ZoneInfo


class Strategy:
    name = "base"
    kind = ""          # HOLD, SIGN, TICK or MNKY (shown in !cb strats)
    description = ""

    def decide(self, ctx, pf, st) -> list:
        return []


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
    kind = "HOLD"
    description = "buy all six evenly, hold"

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
    kind = "HOLD"
    description = "equal_weight, re-evened daily"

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


def hold_only(pf, targets, budget_frac=0.99):
    """Orders that leave the portfolio holding exactly `targets` (equal split of cash for new ones).
    Positions already held in a target are kept as they are, to avoid paying fees to rebalance."""
    orders = [("sell", t, "all") for t, q in pf.shares.items() if q and t not in targets]
    missing = [t for t in targets if not pf.shares.get(t)]
    for i, t in enumerate(missing):
        orders.append(("buy", t, budget_frac / (len(missing) - i)))
    return orders


class FairValue(Strategy):
    """Base for strategies that track each stock's fair value: a slow average of its log price
    (half-life HALF_LIFE ticks) plus its typical tick move. Prices in Carroteh drift back toward
    fair value, so a stock far below it tends to recover."""
    HALF_LIFE = 48
    WARMUP = 20

    def observe(self, st, prices):
        """Update the averages with one tick of prices; returns each stock's distance from fair
        value in units of its typical tick move (negative = cheap)."""
        a = 1 - 0.5 ** (1 / self.HALF_LIFE)
        ema, var, last = st.setdefault("ema", {}), st.setdefault("var", {}), st.setdefault("last", {})
        st["n"] = st.get("n", 0) + 1
        dev = {}
        for t, p in prices.items():
            lp = math.log(p)
            if t in last:
                r = lp - last[t]
                var[t] = 0.97 * var.get(t, r * r) + 0.03 * r * r
            last[t] = lp
            ema[t] = ema[t] + a * (lp - ema[t]) if t in ema else lp
            dev[t] = (lp - ema[t]) / (math.sqrt(var.get(t, 0)) or 1)
        return dev

    def warm(self, st, history):
        """Prime the averages from past ticks (oldest first) so the strategy can trade right away."""
        for prices in history:
            self.observe(st, prices)


class MeanReversion(FairValue):
    name = "mean_reversion"
    kind = "SIGN"
    description = "buy far below fair value, sell at it"

    ENTRY = 2.0        # buy when this many typical moves below fair value
    SLOTS = 2          # most stocks held at once
    MAX_TICKS = 36     # give up on a position after 12 hours
    SKIP = ()

    def decide(self, ctx, pf, st):
        if not ctx.open or not ctx.prices:
            return []
        dev = self.observe(st, ctx.prices)
        if st["n"] < self.WARMUP:
            return []
        age = st.setdefault("age", {})
        keep = []
        for t in [t for t, q in pf.shares.items() if q]:
            age[t] = age.get(t, 0) + 1
            if dev.get(t, 0) < 0 and age[t] < self.MAX_TICKS:
                keep.append(t)
            else:
                age.pop(t, None)
        keep = sorted(keep, key=lambda t: dev.get(t, 0))[:self.SLOTS]   # e.g. holdings left by another strategy
        for t in sorted(dev, key=dev.get):
            if len(keep) >= self.SLOTS:
                break
            if t not in keep and t not in self.SKIP and dev[t] < -self.ENTRY:
                keep.append(t)
                age[t] = 0
        return hold_only(pf, keep)


class MeanReversionNoSus(MeanReversion):
    name = "mean_rev_no_sus"
    description = "mean_reversion without SUS"
    SKIP = ("SUS",)


class MeanReversionDaytime(MeanReversion):
    name = "mean_rev_daytime"
    description = "mean_reversion, flat overnight"

    def decide(self, ctx, pf, st):
        orders = super().decide(ctx, pf, st)
        now = datetime.now(ZoneInfo("America/New_York"))
        if (now.hour, now.minute) >= (19, 40):   # last ticks before the closing bell
            return [("sell", t, "all") for t, q in pf.shares.items() if q]
        return orders


class FairValueTilt(FairValue):
    name = "fair_value_tilt"
    kind = "HOLD"
    description = "all six, extra weight below fair value"

    EVERY = 3        # re-check once an hour
    TILT = 0.5       # how strongly to lean toward cheap stocks
    DRIFT = 5.0      # percentage points off target before trading

    def decide(self, ctx, pf, st):
        if not ctx.open or not ctx.prices:
            return []
        self.observe(st, ctx.prices)
        if st["n"] % self.EVERY:
            return []
        ema = st["ema"]
        gap = {t: math.log(p) - ema[t] for t, p in ctx.prices.items()}
        w = {t: max(0.0, 1 - self.TILT * gap[t] / 0.2) for t in ctx.prices}
        total_w = sum(w.values()) or 1
        w = {t: v / total_w for t, v in w.items()}
        holdings = {t: q * ctx.prices[t] for t, q in pf.shares.items() if q and t in ctx.prices}
        total = pf.cash + sum(holdings.values())
        drift = max(abs(100 * (holdings.get(t, 0) / total - w[t])) for t in ctx.prices)
        if holdings and drift <= self.DRIFT:
            return []
        orders = []
        for t in sorted(ctx.prices):
            diff = int(total * 0.97 * w[t] / (ctx.prices[t] * 1.01)) - pf.shares.get(t, 0)
            if diff < 0:
                orders.append(("sell", t, -diff))
            elif diff > 0:
                orders.append(("buy_qty", t, diff))
        return orders


class FairSwitch(FairValue):
    name = "fair_switch"
    kind = "TICK"
    description = "all-in on the cheapest vs fair value"

    ENTRY = 5.0   # % below fair value before buying from cash
    EDGE = 2.0    # a new pick must be this many % cheaper than the holding (about the round-trip fee)

    def decide(self, ctx, pf, st):
        if not ctx.open or not ctx.prices:
            return []
        self.observe(st, ctx.prices)
        if st["n"] < self.WARMUP:
            return []
        cheap = {t: -100 * (math.log(p) - st["ema"][t]) for t, p in ctx.prices.items()}  # % below fair value
        best = max(cheap, key=cheap.get)
        held = [t for t, q in pf.shares.items() if q]
        current = max(held, key=lambda t: cheap.get(t, -1e9)) if held else None   # the cheapest one held
        if current and cheap.get(current, 0) <= 0:   # back at fair value: take the profit
            return hold_only(pf, [best] if cheap[best] > self.ENTRY else [])
        bar = cheap[current] if current else self.ENTRY
        target = best if best != current and cheap[best] - bar > self.EDGE else current
        if target == current and len(held) <= 1:
            return []
        return hold_only(pf, [target] if target else [])   # also trims holdings left by another strategy


class FairScalp(FairValue):
    name = "fair_scalp"
    kind = "TICK"
    description = "buy cheap down-ticks, sell at +5% net"

    DROP = -3.0     # this tick's move must be at least this bad
    ENTRY = 2.0     # and the stock this many typical moves below fair value
    TARGET = 5.0    # sell at the first tick that is this % up after both fees
    STOP = 0.85     # or if it falls 15% below the buy price
    MAX_TICKS = 9   # or after 3 hours
    SLOTS = 2

    def decide(self, ctx, pf, st):
        if not ctx.open or not ctx.prices:
            return []
        dev = self.observe(st, ctx.prices)
        if st["n"] < self.WARMUP:
            return []
        pos = st.setdefault("pos", {})
        keep = []
        for t in [t for t, q in pf.shares.items() if q]:
            p = pos.setdefault(t, {"entry": ctx.prices[t], "age": 0})
            p["age"] += 1
            net = 100 * (ctx.prices[t] * 0.99 / (p["entry"] * 1.01) - 1)
            if net >= self.TARGET or ctx.prices[t] <= p["entry"] * self.STOP or p["age"] >= self.MAX_TICKS:
                pos.pop(t)
            else:
                keep.append(t)
        keep = sorted(keep, key=lambda t: dev.get(t, 0))[:self.SLOTS]   # e.g. holdings left by another strategy
        for t in list(pos):
            if t not in keep:
                pos.pop(t)
        for t in sorted(dev, key=dev.get):
            if len(keep) >= self.SLOTS:
                break
            if t not in keep and ctx.now.get(t, 0) <= self.DROP and dev[t] < -self.ENTRY:
                keep.append(t)
                pos[t] = {"entry": ctx.prices[t], "age": 0}
        return hold_only(pf, keep)


class FairRotate(FairValue):
    name = "fair_rotate"
    kind = "TICK"
    description = "hold the 2 cheapest, swap for cheaper"

    SLOTS = 2
    ENTRY = 2.0   # typical moves below fair value before buying into an empty slot
    EDGE = 1.0    # swap a holding only for a stock this many typical moves cheaper

    def decide(self, ctx, pf, st):
        if not ctx.open or not ctx.prices:
            return []
        dev = self.observe(st, ctx.prices)
        if st["n"] < self.WARMUP:
            return []
        cheap = {t: -d for t, d in dev.items()}
        keep = [t for t, q in pf.shares.items() if q and cheap.get(t, 0) > 0]   # sell at fair value
        keep = sorted(keep, key=lambda t: -cheap[t])[:self.SLOTS]   # e.g. holdings left by another strategy
        for t in sorted(cheap, key=cheap.get, reverse=True):
            if t in keep:
                continue
            if len(keep) < self.SLOTS:
                if cheap[t] > self.ENTRY:
                    keep.append(t)
            else:
                weakest = min(keep, key=cheap.get)
                if cheap[t] - cheap[weakest] > self.EDGE:
                    keep[keep.index(weakest)] = t
        return hold_only(pf, keep)


class Monkey(Strategy):
    name = "monkey"
    kind = "MNKY"
    description = "random stock, swaps a third of ticks"

    SWAP_CHANCE = 1 / 3

    def decide(self, ctx, pf, st):
        if not ctx.open or not ctx.prices:
            return []
        held = [t for t, q in pf.shares.items() if q]
        if held and random.random() > self.SWAP_CHANCE:
            return []
        return hold_only(pf, [random.choice(sorted(ctx.prices))])


ALL = {s.name: s for s in (
    MeanReversion(), MeanReversionDaytime(), MeanReversionNoSus(),
    FairSwitch(), FairScalp(), FairRotate(),
    FairValueTilt(), EqualWeight(), EqualRebalance(),
    Monkey(),
)}
USES_AMO = set()  # strategies that hold AMO (none at the moment)

# Earlier names, so saved settings and data carry over after renaming.
LEGACY_NAMES = {
    "boglehead": "equal_weight", "eq_wt": "equal_weight",
    "eq_rebal": "equal_rebalance",
}


def resolve(name):
    """Map an old or new strategy name to its current name (None if unknown or 'off')."""
    if not name or name == "off":
        return None
    name = LEGACY_NAMES.get(name, name)
    return name if name in ALL else None
