"""Paper portfolios, the market snapshot strategies see, and paper order execution."""
import math
import os
import time
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()

STOCK_FEE = 0.01   # ">m" footer: 1% fee
FX_SPREAD = 0.005  # bureau: 0.5% each way
START_CASH = float(os.getenv("START_CASH", "1000"))  # Carroteh gives new players 1,000


@dataclass
class Ctx:
    """What a strategy sees each tick."""
    prices: dict            # {T: price}
    now: dict               # {T: % move this tick}
    regime: str | None
    prev_regime: str | None
    open: bool
    fx: dict                # {ccy: {price, rate, status}}
    inflation: float | None = None
    policy: float | None = None
    savings: float | None = None


@dataclass
class Portfolio:
    cash: float = START_CASH
    shares: dict = field(default_factory=dict)  # {T: qty}
    fx: dict = field(default_factory=dict)      # {ccy: units}
    last_ts: float = field(default_factory=time.time)
    last_fx_price: dict = field(default_factory=dict)

    def value(self, prices: dict, fx: dict) -> float:
        v = self.cash
        v += sum(q * prices.get(t, 0) for t, q in self.shares.items())
        v += sum(u * fx.get(c, {}).get("price", self.last_fx_price.get(c, 0)) for c, u in self.fx.items())
        return v

    def to_json(self):
        return {"cash": self.cash, "shares": self.shares, "fx": self.fx,
                "last_ts": self.last_ts, "last_fx_price": self.last_fx_price}

    @classmethod
    def from_json(cls, d):
        return cls(d["cash"], d["shares"], d["fx"], d["last_ts"], d.get("last_fx_price", {}))


def accrue_fx(pf: Portfolio, fx: dict, now_ts: float | None = None):
    """Pay foreign interest since last tick and handle 'three zeros off' redenominations."""
    now_ts = now_ts or time.time()
    dt_days = max(0.0, (now_ts - pf.last_ts) / 86400)
    for c, units in list(pf.fx.items()):
        info = fx.get(c)
        if not info:
            continue
        prev = pf.last_fx_price.get(c)
        if prev and info["price"] > prev * 500:      # redenomination: balance /1000, price x1000
            units /= 1000
        units *= 1 + info["rate"] / 100 * dt_days
        pf.fx[c] = units
    for c, info in fx.items():
        pf.last_fx_price[c] = info["price"]
    pf.last_ts = now_ts


def split_orders(orders):
    sells = [o for o in orders if o[0] in ("sell", "fxsell")]
    buys = [o for o in orders if o[0] in ("buy", "buy_qty", "fxbuy")]
    return sells, buys


def buy_qty(cash: float, frac: float, price: float) -> int:
    return max(0, math.floor(cash * frac / (price * (1 + STOCK_FEE))))


def paper_execute(pf: Portfolio, orders, ctx: Ctx) -> list[str]:
    """Apply orders to a paper portfolio. Sells first, then buys from the updated cash."""
    log = []
    sells, buys = split_orders(orders)
    for kind, sym, amt in sells + buys:
        if kind == "sell" and ctx.open and sym in ctx.prices:
            held = pf.shares.get(sym, 0)
            q = held if amt == "all" else min(int(amt), held)
            if q <= 0:
                continue
            pf.cash += q * ctx.prices[sym] * (1 - STOCK_FEE)
            pf.shares[sym] = held - q
            if pf.shares[sym] == 0:
                del pf.shares[sym]
            log.append(f"sell {q} {sym} @ {ctx.prices[sym]:.2f}")
        elif kind in ("buy", "buy_qty") and ctx.open and sym in ctx.prices:
            q = buy_qty(pf.cash, amt, ctx.prices[sym]) if kind == "buy" else min(int(amt), buy_qty(pf.cash, 1.0, ctx.prices[sym]))
            if q <= 0:
                continue
            pf.cash -= q * ctx.prices[sym] * (1 + STOCK_FEE)
            pf.shares[sym] = pf.shares.get(sym, 0) + q
            log.append(f"buy {q} {sym} @ {ctx.prices[sym]:.2f}")
        elif kind == "fxsell":
            units = pf.fx.pop(sym, 0)
            price = ctx.fx.get(sym, {}).get("price", pf.last_fx_price.get(sym))
            if units and price:
                pf.cash += units * price * (1 - FX_SPREAD)
                log.append(f"fxsell {sym} @ {price:.4f}")
        elif kind == "fxbuy" and sym in ctx.fx:
            carrots = pf.cash * amt
            if carrots < 1:
                continue
            price = ctx.fx[sym]["price"]
            pf.cash -= carrots
            pf.fx[sym] = pf.fx.get(sym, 0) + carrots * (1 - FX_SPREAD) / price
            pf.last_fx_price[sym] = price
            log.append(f"fxbuy {carrots:.0f} carrots of {sym} @ {price:.4f}")
    return log
