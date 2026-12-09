"""Parser tests against recorded Carroteh output. Run: python test_parsers.py"""
import parsers as P

MARKET = """🏛️ **The Carrot Exchange**
🟢 **Open** · next tick <t:1796753200:R> · closing bell <t:1796778000:R>
🌱 Expansion · inflation **0.46%** · policy **0.20%** · savings **0.05%** — per day
🏛️ Rate decision <t:1796756400:R> · 📜 **Offering open** — closes <t:1796775000:R>
```
        PRICE    NOW   PREV    24H
CRT     98.02   -3.5   -2.7  +11.2
EBL     81.73   +5.0   +9.9  +39.1
FMR     19.96   +2.7   +2.5  -10.3
HNK    300.48   +3.0   -1.6   -2.3
PRV    126.93   +0.3   +1.3   +6.2
SUS     34.07  +11.5   -1.0  +27.4
```
NOW = % move this tick · PREV = the tick before · 24H = vs a day ago"""

FX = """💱 **Bureau de change**
🔺 **PUR** 2.0288 🥕 (+0.1% 24h) · earns 0.00%/day
🪙 **RUP** 1.0129 🥕 (-0.2% 24h) · earns 0.31%/day
📮 **AMO** 0.2144 🥕 (+0.3% 24h) · earns 4.21%/day · 🔴 extended session
🥕 **CAR** savings at the Root Reserve earn 0.05%/day
Open 24/7 · 0.5% spread each way · >xb AMO 500 (spend carrots) · >xs AMO all · >amo for a chart"""

PORT = """📊 **player's portfolio**
💰 Cash: 12.50 🥕
🏦 Savings: 2,400.00 🥕
📜 Treasury notes: 300.00 🥕 (3 notes)
🟢 **EBL** ×15 — 1,167.86 🥕 (P/L +318.62 🥕)
🟢 **SUS** ×40 — 1,221.84 🥕 (P/L +1,061.84 🥕)
Net worth: 5,102.20 carrots"""

m = P.parse_market(MARKET)
assert m["prices"]["SUS"] == 34.07 and m["now"]["SUS"] == 11.5 and len(m["prices"]) == 6
assert m["regime"] == "Expansion" and m["inflation"] == 0.46 and m["policy"] == 0.20 and m["open"]
fx = P.parse_fx(FX)
assert set(fx) == {"PUR", "RUP", "AMO"}, fx
assert fx["AMO"] == {"price": 0.2144, "rate": 4.21, "status": "extended"} and fx["RUP"]["status"] == "clear"
p = P.parse_portfolio(PORT)
assert p["cash"] == 12.50 and p["savings"] == 2400.00 and p["shares"] == {"EBL": 15, "SUS": 40}
assert p["net_worth"] == 5102.20
assert P.amo_warning(FX) == "extended" and P.amo_warning(MARKET) is None
print("all parser checks passed")

CLOSED = """🏛️ **The Carrot Exchange**
🔴 **Closed** · opening bell <t:1796800000:R>
🌱 Expansion · inflation **0.46%** · policy **0.70%** · savings **0.55%** — per day"""
c = P.parse_market(CLOSED)
assert c is not None and c["open"] is False and c["prices"] == {} and c["regime"] == "Expansion"
assert c["opens_at"] == 1796800000 and P.parse_market(MARKET)["opens_at"] is None
c2 = P.parse_market(MARKET.replace("**Open**", "**Closed**"))
assert c2["open"] is False and c2["prices"]["SUS"] == 34.07
assert P.parse_market("random text") is None
print("closed-market checks passed")
