"""Opportunity alerts: conditions worth a DM to the owner.

Each alert has a key; the same key won't fire again within COOLDOWN_HOURS.
These are prompts to take a look, not trade recommendations.
"""
import time

COOLDOWN_HOURS = 6
BIG_DROP = -12.0      # % in one tick: the dip_buyer trigger
SUS_BUY_ZONE = 6.0    # SUS at or below this: the sus_cycle buy zone


def find(ctx) -> list[tuple[str, str, str]]:
    """Return (key, title, description) for every alert condition met this tick."""
    found = []
    if ctx.open:
        for t, move in sorted(ctx.now.items(), key=lambda kv: kv[1]):
            if move <= BIG_DROP:
                found.append((f"drop:{t}", f"📉 {t} fell {abs(move):.1f}%",
                              f"Now **{ctx.prices.get(t, 0):,.2f}**. Large one-tick drops sometimes partly rebound."))
        sus = ctx.prices.get("SUS")
        if sus is not None and sus <= SUS_BUY_ZONE:
            found.append(("sus_zone", "🟢 SUS is in the buy zone",
                          f"Now **{sus:,.2f}** (≤ {SUS_BUY_ZONE:g}). SUS has previously recovered from this level during expansions."))
    return found


def due(store, alerts) -> list[tuple[str, str]]:
    """Filter out alerts still on cooldown and record the ones that fire."""
    now = time.time()
    messages = []
    for key, title, description in alerts:
        last = store.get(f"alert_last:{key}", 0)
        if now - last >= COOLDOWN_HOURS * 3600:
            store.put(f"alert_last:{key}", now)
            messages.append((title, description))
    return messages
