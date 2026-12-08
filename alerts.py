"""Opportunity alerts: conditions worth a DM to the owner.

Each alert has a key; the same key won't fire again within COOLDOWN_HOURS.
These are prompts to take a look, not trade recommendations.
"""
import time

COOLDOWN_HOURS = 6
BIG_DROP = -12.0      # % in one tick: the dip_buyer trigger
BIG_SPIKE = 15.0      # % in one tick: past spikes have tended to fade
SUS_BUY_ZONE = 6.0    # SUS at or below this: the sus_cycle buy zone


def find(ctx) -> list[tuple[str, str]]:
    """Return (key, message) pairs for every alert condition met this tick."""
    found = []
    if ctx.open:
        for t, move in sorted(ctx.now.items(), key=lambda kv: kv[1]):
            if move <= BIG_DROP:
                found.append((f"drop:{t}", f"📉 **{t}** fell {abs(move):.1f}% this tick (now {ctx.prices.get(t, 0):,.2f}). "
                                           "Large one-tick drops sometimes partly rebound."))
        sus = ctx.prices.get("SUS")
        if sus is not None and sus <= SUS_BUY_ZONE:
            found.append(("sus_zone", f"🟢 **SUS** is at {sus:,.2f}, in the buy zone (≤ {SUS_BUY_ZONE:g}). "
                                      "SUS has previously recovered from this level during expansions."))
    return found


def spikes(ctx) -> dict:
    """Stocks that jumped BIG_SPIKE% or more this tick."""
    return {t: m for t, m in ctx.now.items() if m >= BIG_SPIKE} if ctx.open else {}


def spike_alerts(ctx, jumped: dict, holdings: dict) -> list[tuple[str, str]]:
    """Spike alerts for stocks the watched player holds."""
    return [(f"spike:{t}", f"📈 **{t}** jumped {m:+.1f}% this tick (now {ctx.prices.get(t, 0):,.2f}). "
                           f"You hold {holdings[t]:,} shares; past spikes have often faded, so this may be a moment to take profit.")
            for t, m in sorted(jumped.items(), key=lambda kv: -kv[1]) if holdings.get(t)]


def due(store, alerts) -> list[str]:
    """Filter out alerts still on cooldown and record the ones that fire."""
    now = time.time()
    messages = []
    for key, message in alerts:
        last = store.get(f"alert_last:{key}", 0)
        if now - last >= COOLDOWN_HOURS * 3600:
            store.put(f"alert_last:{key}", now)
            messages.append(message)
    return messages
