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
import random


class Strategy:
    name = "base"
    description = ""

    def decide(self, ctx, pf, st) -> list:
        return []


class AmoCarry(Strategy):
    name = "amo_carry"
    description = ("Hold AMO to earn its daily interest while no Emergency Meeting is in session; "
                   "sell all AMO at the first meeting warning.")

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
    description = ("Buy SUS at or below 6; sell one third at 40 and half the remainder at 48; "
                   "exit fully if a recession begins while SUS is above 12.")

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
    description = "Hold CRT and SUS during Expansion or Boom, HNK and FMR during Recession. Trades only on regime changes."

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
    description = ("Buy any stock that falls 12% or more in a single tick; sell at +10% "
                   "or after 18 open-market ticks (6 hours). Up to 3 positions.")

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


class EqualWeight(Strategy):
    name = "equal_weight"
    description = ("Buy all six stocks once, as evenly as whole shares allow, and hold. "
                   "A stock whose single share far exceeds an equal allocation is skipped.")

    def decide(self, ctx, pf, st):
        if st.get("done") or not ctx.open or not ctx.prices:
            return []
        budget = pf.cash * 0.995                      # small buffer for price movement
        cost = {t: p * 1.01 for t, p in ctx.prices.items()}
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
        orders = [("buy_qty", t, q) for t, q in qty.items() if q]
        if orders:
            st["done"] = True
        return orders


class RandomBaseline(Strategy):
    name = "random_baseline"
    description = "Each tick, a 10% chance of one random buy or sell. A control for comparing the other strategies."

    def decide(self, ctx, pf, st):
        if not ctx.open or random.random() > 0.10 or not ctx.prices:
            return []
        held = [t for t, q in pf.shares.items() if q]
        if held and random.random() < 0.5:
            return [("sell", random.choice(held), "all")]
        return [("buy", random.choice(sorted(ctx.prices)), 0.25)]


class SusCycleCarry(Strategy):
    name = "sus_cycle_carry"
    description = "sus_cycle for SUS, with uninvested cash held in AMO (amo_carry rules) between Emergency Meetings."

    def decide(self, ctx, pf, st):
        sus_orders = SusCycle().decide(ctx, pf, st.setdefault("sus", {}))
        wants_sus = any(o[0] == "buy" for o in sus_orders)
        if wants_sus and pf.fx.get("AMO", 0) > 0:
            return [("fxsell", "AMO", "all")] + sus_orders
        return sus_orders + AmoCarry().decide(ctx, pf, {})


ALL = {s.name: s for s in (
    EqualWeight(), DipBuyer(), SusCycle(), RegimeRotation(),
    AmoCarry(), SusCycleCarry(), RandomBaseline(),
)}
USES_AMO = {"amo_carry", "sus_cycle_carry"}

# Earlier names, so saved settings and data carry over after renaming.
LEGACY_NAMES = {
    "boglehead": "equal_weight",
    "falling_knives": "dip_buyer",
    "sussy_baka": "sus_cycle",
    "vibe_shift": "regime_rotation",
    "emergency_meeting": "amo_carry",
    "galaxy_brain": "sus_cycle_carry",
    "dartboard_monkey": "random_baseline",
}


def resolve(name):
    """Map an old or new strategy name to its current name (None if unknown or 'off')."""
    if not name or name == "off":
        return None
    name = LEGACY_NAMES.get(name, name)
    return name if name in ALL else None
