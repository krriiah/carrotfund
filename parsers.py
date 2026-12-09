"""Turn Carroteh's embed text into numbers.

Formats are based on screenshots of >m, the Bureau de change and the portfolio.
If Carroteh changes its wording, fix the regexes here; every raw reply is also
saved in the database (table `raw`), so you can check what it actually sent.
"""
import re

TICKERS = ("CRT", "EBL", "FMR", "HNK", "PRV", "SUS")
REGIMES = ("Expansion", "Recession", "Boom")


def message_text(msg) -> str:
    """All readable text from a discord.Message: content + every embed part."""
    parts = [msg.content or ""]
    for e in msg.embeds:
        parts += [e.title or "", e.description or ""]
        for f in e.fields:
            parts += [f.name or "", f.value or ""]
        if e.footer and e.footer.text:
            parts.append(e.footer.text)
    return "\n".join(p for p in parts if p)


def _clean(text: str) -> str:
    # drop markdown bold/italics/code fences; keep everything else
    return text.replace("**", "").replace("__", "").replace("```", "\n")


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def parse_market(text: str) -> dict | None:
    """Parse the >m reply. Returns None if it doesn't look like the market board."""
    t = _clean(text)
    prices, now = {}, {}
    row = re.compile(
        r"^\s*([A-Z]{3})\s+([\d,]+\.\d+)\s+([+\-]?[\d.]+)\s+([+\-]?[\d.]+)\s+([+\-]?[\d.]+)\s*$",
        re.M,
    )
    for m in row.finditer(t):
        prices[m.group(1)] = _num(m.group(2))
        now[m.group(1)] = float(m.group(3))
    closed = bool(re.search(r"\bClosed\b", t))
    if not prices and not closed:
        return None
    regime = next((r for r in REGIMES if re.search(rf"\b{r}\b", t)), None)
    infl = re.search(r"inflation\s*([\-\d.]+)\s*%", t)
    pol = re.search(r"policy(?:\s*rate)?\s*([\-\d.]+)\s*%", t)
    sav = re.search(r"savings\s*([\-\d.]+)\s*%", t)
    is_open = bool(prices) and bool(re.search(r"\bOpen\b", t)) and not closed
    opens = re.search(r"opening bell[^<\n]*<t:(\d+)", t)
    return {
        "prices": prices,
        "now": now,
        "regime": regime,
        "inflation": float(infl.group(1)) if infl else None,
        "policy": float(pol.group(1)) if pol else None,
        "savings": float(sav.group(1)) if sav else None,
        "open": is_open,
        "opens_at": int(opens.group(1)) if opens and not is_open else None,
    }


def meeting_status(line: str) -> str:
    l = line.lower()
    if "extended session" in l:
        return "extended"
    if "in session" in l:
        return "in_session"
    return "clear"


def parse_fx(text: str) -> dict:
    """Parse the >fx (Bureau de change) reply -> {ccy: {price, rate, status}}."""
    out = {}
    line_re = re.compile(r"\b([A-Z]{3})\s+([\d,]+\.\d+)\b.*?earns\s*([\d.]+)\s*%/day(.*)$")
    for line in _clean(text).splitlines():
        m = line_re.search(line)
        if m:
            out[m.group(1)] = {
                "price": _num(m.group(2)),
                "rate": float(m.group(3)),
                "status": meeting_status(m.group(4)),
            }
    return out


def parse_portfolio(text: str) -> dict | None:
    """Parse the >p reply -> {cash, savings, shares{T: qty}}. None if no cash line."""
    t = _clean(text)
    cash = re.search(r"Cash:\s*([\d,]+(?:\.\d+)?)", t)
    if not cash:
        return None
    sav = re.search(r"Savings:\s*([\d,]+(?:\.\d+)?)", t)
    shares = {}
    for m in re.finditer(r"\b([A-Z]{3})\s*[×x]\s*([\d,]+)\s*[—–-]", t):
        if m.group(1) in TICKERS:
            shares[m.group(1)] = int(_num(m.group(2)))
    nw = re.search(r"Net worth:\s*([\d,]+(?:\.\d+)?)", t)
    return {
        "cash": _num(cash.group(1)),
        "savings": _num(sav.group(1)) if sav else 0.0,
        "shares": shares,
        "net_worth": _num(nw.group(1)) if nw else None,
    }


TROUBLE = re.compile(r"insufficient|not enough|can't|cannot|invalid|error|unknown|closed|don't have", re.I)


def looks_failed(reply_text: str) -> bool:
    return bool(TROUBLE.search(reply_text))


def amo_warning(text: str) -> str | None:
    """Spot an Emergency Meeting warning in any Carroteh post (news etc.)."""
    t = text.lower()
    if ("amo" in t or "amog" in t or "emergency meeting" in t) and (
        "in session" in t or "extended session" in t
    ):
        return "extended" if "extended session" in t else "in_session"
    return None
