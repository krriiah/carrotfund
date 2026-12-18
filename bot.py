"""Carrot Exchange bot.

Every market tick the bot reads the Carroteh market board, logs it, runs one live
strategy on its own wallet and, optionally, simulates the other strategies on paper.

Run:  python bot.py      (settings are read from .env; see .env.example)
"""
import asyncio
import datetime as dt
import math
import os
import sys
import time
import traceback

import discord
from discord.ext import tasks
from dotenv import load_dotenv

import alerts
try:
    import render
except ImportError:   # Pillow not installed yet: fall back to text cards
    render = None
import parsers as P
from engine import Ctx, Portfolio, accrue_fx, buy_qty, paper_execute, split_orders, STOCK_FEE, START_CASH
from store import Store
from strategies import ALL, LEGACY_NAMES, USES_AMO, resolve

load_dotenv()
TOKEN = os.environ["DISCORD_TOKEN"]
CHANNEL_ID = int(os.environ["CHANNEL_ID"])
CARROTEH_ID = int(os.environ["CARROTEH_ID"])
OWNER_ID = int(os.environ["OWNER_ID"])
# Extra users with full command access (comma-separated user IDs). DMs still go to the owner only.
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()}
CMD_MARKET = os.getenv("CMD_MARKET", ">m")
CMD_FX = os.getenv("CMD_FX", ">fx")
CMD_PORTFOLIO = os.getenv("CMD_PORTFOLIO", ">p")
TICK_DELAY = int(os.getenv("TICK_DELAY_SECONDS", "45"))
REPLY_TIMEOUT = 25
HERE = os.path.dirname(os.path.abspath(__file__))

# Card colors, matching the terminal-style images: amber for information and alerts,
# green for things that went through, red for problems.
AMBER, GREEN, RED = 0xFFB000, 0x00E676, 0xFF5252

# Market ticks happen at :00, :20 and :40; the bot checks in shortly after each.
TICK_TIMES = [dt.time(h, m, TICK_DELAY % 60, tzinfo=dt.timezone.utc) for h in range(24) for m in (0, 20, 40)]

HELP = """**Info**
`!cb status` — settings and market
`!cb strats` — strategies
`!cb lb` — leaderboard
**Settings**
`!cb live <name|off>` — live strategy
`!cb dry on|off` — simulate / real trades
`!cb paper on|off` — paper trading
**Actions**
`!cb tick` — run a tick now
`!cb reset paper` — restart paper portfolios
`!cb say <cmd>` — send a Carroteh command
`!cb update` — update and restart"""

# Commands anyone in the server can use; everything else is owner-only.
PUBLIC = {"lb", "status", "strats", "help"}
PUBLIC_HELP = HELP.split("**Settings**")[0].strip()
PUBLIC_COOLDOWN = 10  # seconds between commands from the same non-owner


def read_version() -> str:
    try:
        with open(os.path.join(HERE, "VERSION")) as f:
            return f.read().strip()
    except OSError:
        return "unknown"


async def run_cmd(*args) -> tuple[int, str]:
    """Run a command in the bot folder and return (exit code, output)."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, cwd=HERE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    except FileNotFoundError:
        return 127, f"{args[0]} is not installed"
    out, _ = await proc.communicate()
    return proc.returncode, out.decode(errors="replace").strip()


def describe_order(cmd: str) -> tuple[str, str]:
    """('Bought', '2 CRT')-style wording for a Carroteh order command."""
    verb, sym, amt = (cmd.split() + ["", "", ""])[:3]
    if verb == ">b":
        return "Buy", f"{amt} {sym}"
    if verb == ">s":
        return "Sell", f"{amt} {sym}"
    if verb == ">xb":
        return "Buy", f"{sym} with {amt} carrots"
    if verb == ">xs":
        return "Sell", f"{amt} {sym}"
    return "Send", cmd


def first_line(text: str) -> str:
    return next((l.strip() for l in text.splitlines() if l.strip()), "(empty reply)")[:200]


def quote(text: str, limit: int = 600) -> str:
    """Format another bot's reply as a Discord quote block."""
    text = text.strip()[:limit] or "(empty reply)"
    return "\n".join("> " + line for line in text.splitlines())


class CarrotBot(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents)
        self.store = Store()
        self.migrate_names()
        self.cmd_lock = asyncio.Lock()
        self.cooldowns = {}   # user id -> time of their last public command
        self.tick_lock = asyncio.Lock()
        self.channel = None
        self.live = resolve(self.store.get("live_strategy", os.getenv("LIVE_STRATEGY", "equal_weight")))
        self.dry = self.store.get("dry_run", os.getenv("DRY_RUN", "1") == "1")
        self.paper = self.store.get("paper_trading", os.getenv("PAPER_TRADING", "1") == "1")
        self.last_ctx = None
        self.version = read_version()

    def migrate_names(self):
        """Carry saved settings and data over from earlier strategy names."""
        db = self.store.db
        for old, new in LEGACY_NAMES.items():
            for prefix in ("paper:", "paper_state:", "live_state:dry:", "live_state:real:"):
                db.execute("UPDATE OR IGNORE state SET key = ? WHERE key = ?", (prefix + new, prefix + old))
            db.execute("UPDATE equity SET strategy = ? WHERE strategy = ?", (new, old))
            db.execute("UPDATE trades SET strategy = ? WHERE strategy = ?", (new, old))
        # drop paper data for strategies that no longer exist
        for (key,) in db.execute("SELECT key FROM state WHERE key LIKE 'paper:%' OR key LIKE 'paper_state:%'").fetchall():
            if key.split(":", 1)[1] not in ALL:
                db.execute("DELETE FROM state WHERE key = ?", (key,))
        known = tuple(ALL) + ("LIVE",)
        db.execute(f"DELETE FROM equity WHERE strategy NOT IN ({','.join('?' * len(known))})", known)
        db.commit()
        saved = self.store.get("live_strategy")
        if saved in LEGACY_NAMES:
            self.store.put("live_strategy", LEGACY_NAMES[saved])

    # ---------- Cards (every message the bot sends uses this style) ----------
    def card(self, title, description=None, color=AMBER, fields=()):
        embed = discord.Embed(title=title.upper(), description=description, color=color,
                              timestamp=dt.datetime.now(dt.timezone.utc))
        for name, value, inline in fields:
            embed.add_field(name=name, value=value, inline=inline)
        embed.set_footer(text=f"CARROT FUND · {self.version.upper()}")
        return embed

    def status_text(self):
        """Short status lines used by !cb status and the Online DM."""
        mode = "simulated (dry run)" if self.dry else "real trades"
        lines = [f"**Live** {self.live} · {mode}" if self.live else "**Live** off",
                 f"**Paper trading** {'on' if self.paper else 'off'}"]
        c = self.last_ctx
        if c:
            fmt = lambda x: "?" if x is None else f"{x:.2f}"
            lines.append(f"**Market** {c.regime} · inflation {fmt(c.inflation)}%/day · policy {fmt(c.policy)}%/day")
            amo = c.fx.get("AMO")
            if amo:
                meeting = {"clear": "no meeting", "in_session": "meeting in session",
                           "extended": "meeting in extended session"}.get(amo["status"], amo["status"])
                lines.append(f"**AMO** {meeting} · {amo['rate']:.2f}%/day")
        else:
            lines.append("**Market** waiting for the first tick")
        return "\n".join(lines)

    def status_image(self):
        items = [("LIVE", self.live or "off", render.AMBER if self.live else render.DIM),
                 ("MODE", "simulated (dry run)" if self.dry else "real trades", None),
                 ("PAPER", "on" if self.paper else "off", None), ("", "", None)]
        c = self.last_ctx
        if c:
            fmt = lambda x: "?" if x is None else f"{x:.2f}%/day"
            regime_col = {"Expansion": render.GREEN, "Boom": render.GREEN, "Recession": render.RED}.get(c.regime)
            items += [("REGIME", c.regime or "?", regime_col), ("INFLATION", fmt(c.inflation), None),
                      ("POLICY", fmt(c.policy), None)]
            if c.savings is not None:
                items.append(("SAVINGS", fmt(c.savings), None))
            amo = c.fx.get("AMO")
            if amo:
                meeting = {"clear": "no meeting", "in_session": "meeting in session",
                           "extended": "extended session"}.get(amo["status"], amo["status"])
                items.append(("AMO", f"{meeting} · {amo['rate']:.2f}%/day",
                              render.GREEN if amo["status"] == "clear" else render.RED))
        else:
            items.append(("MARKET", "waiting for the first tick", render.DIM))
        return render.status(items, self.version)

    # ---------- Discord plumbing ----------
    async def setup_hook(self):
        self.tick_loop.start()

    async def on_ready(self):
        self.channel = self.get_channel(CHANNEL_ID) or await self.fetch_channel(CHANNEL_ID)
        self.version = read_version()
        print(f"Logged in as {self.user}; live={self.live} dry={self.dry} paper={self.paper} version={self.version}")
        await self.update_presence()
        await self.dm(self.card(f"🌿 Online · {self.version}", self.status_text()))

    async def update_presence(self):
        """Show the version and live strategy as the bot's Discord status."""
        text = f"{self.version} · {self.live or 'no live strategy'}" + (" (dry run)" if self.dry else "")
        try:
            await self.change_presence(activity=discord.CustomActivity(name=text))
        except discord.HTTPException as e:
            print("Presence update failed:", e)

    async def dm(self, embed):
        try:
            user = self.get_user(OWNER_ID) or await self.fetch_user(OWNER_ID)
            await user.send(embed=embed)
        except discord.HTTPException as e:
            print("DM failed:", e)

    async def ask(self, cmd) -> str:
        """Send a Carroteh command in the bot channel and return the text of its reply."""
        async with self.cmd_lock:
            sent = await self.channel.send(cmd)

            def check(m):
                if m.channel.id != CHANNEL_ID or m.author.id != CARROTEH_ID:
                    return False
                if m.reference is None or m.reference.message_id == sent.id:
                    return True
                print(f"Ignored a Carroteh message replying to {m.reference.message_id}, not {cmd} ({sent.id})")
                return False

            # Never re-send: a repeated trade command would trade twice. If the live reply event
            # doesn't arrive in time, look for the reply in the channel instead, then wait once more.
            msg = None
            for attempt in range(2):
                try:
                    msg = await self.wait_for("message", check=check, timeout=REPLY_TIMEOUT)
                    break
                except asyncio.TimeoutError:
                    msg = await self.find_reply(sent, check)
                    if msg:
                        print(f"Reply to {cmd} missed live; found it in channel history")
                        break
                    print(f"No reply to {cmd} after {REPLY_TIMEOUT * (attempt + 1)}s")
            if msg is None:
                raise asyncio.TimeoutError(cmd)
            await asyncio.sleep(1.5)  # embeds can arrive shortly after the message
            try:
                msg = await self.channel.fetch_message(msg.id)
            except discord.HTTPException:
                pass
            text = P.message_text(msg)
            self.store.raw(cmd, text)
            await asyncio.sleep(1.0)  # pace commands
            return text

    async def find_reply(self, sent, check):
        """Look through the channel for a reply to `sent` that the live event stream missed."""
        try:
            async for m in self.channel.history(after=sent, limit=25, oldest_first=True):
                if check(m):
                    return m
        except discord.HTTPException as e:
            print("History lookup failed:", e)
        return None

    # ---------- Tick ----------
    @tasks.loop(time=TICK_TIMES)
    async def tick_loop(self):
        await self.run_tick()

    @tick_loop.before_loop
    async def _wait_ready(self):
        await self.wait_until_ready()

    async def run_tick(self, force=False):
        """Run one tick. Stays quiet while the market is closed overnight, and while Carroteh
        isn't responding (retrying once an hour), unless forced with !cb tick."""
        if self.tick_lock.locked():
            return
        now = time.time()
        if not force and now < self.store.get("sleep_until", 0):
            return
        async with self.tick_lock:
            try:
                await self._tick()
                if self.store.get("carroteh_down"):
                    self.store.put("carroteh_down", False)
                    await self.dm(self.card("☀️ Carroteh is back", "Resuming normal ticks.", GREEN))
            except asyncio.TimeoutError as e:
                if not self.store.get("carroteh_down"):
                    waited = f"No reply to `{e}` in {REPLY_TIMEOUT * 2}s. " if str(e) else ""
                    await self.dm(self.card("⚠️ Carroteh isn't responding",
                                            waited + "Pausing; I'll try again once an hour and resume when it answers.",
                                            RED))
                self.store.put("carroteh_down", True)
                self.store.put("sleep_until", now + 3600)
            except Exception as e:  # keep the loop running
                traceback.print_exc()
                await self.dm(self.card("⚠️ Tick error", f"`{type(e).__name__}: {e}`", RED))

    async def _tick(self):
        m = P.parse_market(await self.ask(CMD_MARKET))
        if not m:
            await self.dm(self.card("⚠️ Couldn't read the market board",
                                    f"The `{CMD_MARKET}` reply is saved in the `raw` table.", RED))
            return
        if not m["open"] and m.get("opens_at") and m["opens_at"] > time.time():
            # closed for the night: sleep until just after the opening bell
            self.store.put("sleep_until", m["opens_at"] + TICK_DELAY)
            self.store.put("regime", m["regime"])
            return
        fx = P.parse_fx(await self.ask(CMD_FX))
        self.store.market(m, fx)
        if m["prices"]:
            self.store.put("last_prices", m["prices"])
        else:  # market closed with no price table: value holdings at the last known prices
            m["prices"] = self.store.get("last_prices", {})

        prev_regime = self.store.get("regime")
        prev_policy = self.store.get("policy")
        ctx = Ctx(m["prices"], m["now"], m["regime"], prev_regime, m["open"], fx, m["inflation"], m["policy"],
                  m.get("savings"))
        self.last_ctx = ctx

        if prev_regime and m["regime"] and m["regime"] != prev_regime:
            await self.dm(self.card("🔔 Regime change", f"{prev_regime} → **{m['regime']}**"))
        if prev_policy is not None and m["policy"] is not None and abs(m["policy"] - prev_policy) > 1e-9:
            await self.dm(self.card("🏛️ Policy rate changed", f"{prev_policy:.2f} → **{m['policy']:.2f}%/day**"))
        amo = fx.get("AMO")
        if amo and amo["status"] == "clear" and self.store.get("amo_status", "clear") != "clear":
            await self.dm(self.card("📮 AMO · Emergency Meeting over",
                                    f"Holding AMO earns **{amo['rate']:.2f}%/day** again."))
            self.store.put("amo_status", "clear")
        for title, description in alerts.due(self.store, alerts.find(ctx)):
            await self.dm(self.card(title, description, AMBER))

        if self.paper:
            self.run_paper(ctx)
        if self.live:
            await self.run_live(ctx)

        self.store.put("regime", m["regime"])
        self.store.put("policy", m["policy"])

    # ---------- Paper trading ----------
    def run_paper(self, ctx):
        values = {}
        for name, strat in ALL.items():
            saved = self.store.get(f"paper:{name}")
            pf = Portfolio.from_json(saved) if saved else Portfolio(cash=self.baseline)
            st = self.store.get(f"paper_state:{name}", {})
            self.warm_up(strat, st)
            accrue_fx(pf, ctx.fx)
            for line in paper_execute(pf, strat.decide(ctx, pf, st), ctx):
                self.store.trade("paper", name, line)
            self.store.put(f"paper:{name}", pf.to_json())
            self.store.put(f"paper_state:{name}", st)
            values[name] = pf.value(ctx.prices, ctx.fx)
        self.store.equity(values)

    def warm_up(self, strat, st):
        """Give a fair-value strategy with no saved state the last few days of logged prices, so it
        can trade from its first tick instead of spending hours warming up."""
        if not hasattr(strat, "warm") or st.get("n"):
            return
        rows = self.store.db.execute(
            "SELECT ts, ticker, price FROM prices WHERE ts > ? AND ts < (SELECT MAX(ts) FROM prices) ORDER BY ts",
            (time.time() - 3 * 86400,)).fetchall()
        ticks = {}
        for ts, ticker, price in rows:
            ticks.setdefault(ts, {})[ticker] = price
        strat.warm(st, [ticks[ts] for ts in sorted(ticks)])

    # ---------- Live trading ----------
    async def live_portfolio(self):
        p = P.parse_portfolio(await self.ask(CMD_PORTFOLIO))
        if not p:
            return None
        pf = Portfolio(cash=p["cash"], shares=p["shares"], fx={"AMO": 1.0} if self.store.get(self.amo_key) else {})
        if p["net_worth"] is not None:
            self.store.equity({"LIVE": p["net_worth"]})
        return pf

    async def run_live(self, ctx):
        strat = ALL.get(self.live)
        if not strat:
            return
        pf = await self.live_portfolio()
        if pf is None:
            await self.dm(self.card("⚠️ Couldn't read the wallet",
                                    f"`{CMD_PORTFOLIO}` couldn't be read, so no live trades this tick.", RED))
            return
        st = self.store.get(self.state_key, {})
        self.warm_up(strat, st)
        orders = strat.decide(ctx, pf, st)
        sells, buys = split_orders(orders)
        for o in sells:
            await self.send_order(o, ctx, pf)
        if buys and sells and not self.dry:
            pf = await self.live_portfolio() or pf
        for o in buys:
            await self.send_order(o, ctx, pf)
            if not self.dry:
                pf = await self.live_portfolio() or pf
        self.store.put(self.state_key, st)

    @property
    def baseline(self):
        """Starting value for paper portfolios and leaderboard returns (set by !cb reset paper)."""
        return self.store.get("baseline", START_CASH)

    @property
    def amo_key(self):
        return "dry_amo" if self.dry else "live_amo"

    @property
    def state_key(self):
        return f"live_state:{'dry' if self.dry else 'real'}:{self.live}"

    def order_to_cmd(self, o, ctx, pf):
        kind, sym, amt = o
        if kind == "sell":
            return f">s {sym} {amt}"
        if kind == "fxsell":
            return f">xs {sym} all"
        if kind == "buy":
            q = buy_qty(pf.cash, amt, ctx.prices[sym])
            return f">b {sym} {q}" if q > 0 else None
        if kind == "buy_qty":
            return f">b {sym} {int(amt)}" if int(amt) > 0 else None
        if kind == "fxbuy":
            carrots = math.floor(pf.cash * amt)
            return f">xb {sym} {carrots}" if carrots >= 1 else None

    async def send_order(self, o, ctx, pf, note=""):
        cmd = self.order_to_cmd(o, ctx, pf)
        if not cmd:
            return
        action, what = describe_order(cmd)
        past = {"Buy": "Bought", "Sell": "Sold", "Send": "Sent"}[action]
        if self.dry:
            self.store.trade("dry", self.live, cmd + note)
            await self.dm(self.card(f"🧪 Would {action.lower()} {what}", f"`{cmd}`{note} · dry run, nothing sent"))
            # assume the order filled so later buys in the same tick are sized correctly
            kind, sym, _ = o
            if kind in ("buy", "buy_qty"):
                pf.cash -= int(cmd.split()[-1]) * ctx.prices[sym] * (1 + STOCK_FEE)
            elif kind == "fxbuy":
                pf.cash -= int(cmd.split()[-1])
                self.store.put(self.amo_key, True)
            elif kind == "fxsell":
                self.store.put(self.amo_key, False)
            return
        reply = await self.ask(cmd)
        failed = P.looks_failed(reply)
        self.store.trade("live", self.live, cmd + note, reply)
        if not failed and o[0] == "fxbuy":
            self.store.put(self.amo_key, True)
        if not failed and o[0] == "fxsell":
            self.store.put(self.amo_key, False)
        title = f"❌ Couldn't {action.lower()} {what}" if failed else f"✅ {past} {what}"
        await self.dm(self.card(title, f"`{cmd}`{note}\n> {first_line(reply)}", RED if failed else GREEN))

    # ---------- Events between ticks ----------
    async def on_message(self, msg: discord.Message):
        if msg.author.id == CARROTEH_ID:
            text = P.message_text(msg)
            if self.store.get("carroteh_down"):   # Carroteh is talking again: retry on the next tick
                self.store.put("sleep_until", 0)
            if msg.channel.id != CHANNEL_ID:   # announcements, e.g. #market-news
                self.store.news(getattr(msg.channel, "name", str(msg.channel.id)), text)
            warning = P.amo_warning(text)
            if warning:
                await self.on_amo_warning(warning)
        elif msg.content.startswith("!cb") and not msg.author.bot:
            await self.command(msg, owner=msg.author.id == OWNER_ID or msg.author.id in ADMIN_IDS)

    async def on_amo_warning(self, status):
        last = self.store.get("amo_status", "clear")
        ctx = self.last_ctx
        for name in (ALL if self.paper else []):  # paper portfolios exit AMO at the last known price
            raw = self.store.get(f"paper:{name}")
            if raw and raw["fx"].get("AMO") and ctx:
                pf = Portfolio.from_json(raw)
                for line in paper_execute(pf, [("fxsell", "AMO", "all")], ctx):
                    self.store.trade("paper", name, line + " (meeting warning)")
                self.store.put(f"paper:{name}", pf.to_json())
        if self.live in USES_AMO and self.store.get(self.amo_key):
            await self.send_order(("fxsell", "AMO", "all"), ctx, Portfolio(cash=0), note=" · Emergency Meeting warning")
        if last == "clear":
            await self.dm(self.card(f"📮 AMO · Emergency Meeting {status.replace('_', ' ')}",
                                    "Holding AMO is risky until the meeting ends."))
        self.store.put("amo_status", status)

    # ---------- Leaderboard ----------
    def leaderboard(self):
        """One embed field per strategy: they sit in a grid on desktop and stack neatly on mobile."""
        db, base = self.store.db, self.baseline

        def value_at_or_before(name, ts):
            row = db.execute("SELECT value FROM equity WHERE strategy = ? AND ts <= ? ORDER BY ts DESC LIMIT 1",
                             (name, ts)).fetchone()
            return row[0] if row else None

        def change(name, now_ts, now_value, seconds):
            old = value_at_or_before(name, now_ts - seconds)
            return 100 * (now_value / old - 1) if old else None

        def pct(x):
            return "—" if x is None else f"{x:+.1f}%".replace("-", "−")

        latest = {s: (ts, v) for s, ts, v in db.execute("SELECT strategy, MAX(ts), value FROM equity GROUP BY strategy")}
        if not latest:
            return self.card("🌿 Leaderboard", "No data yet; it fills in after the next tick.")
        total = {s: 100 * (v / base - 1) for s, (_, v) in latest.items()}

        def moves(s):
            ts, v = latest[s]
            parts = [f"tick {pct(change(s, ts, v, 600))}"]
            day = change(s, ts, v, 86400)
            if day is not None:
                parts.append(f"day {pct(day)}")
            return " · ".join(parts)

        lines = []
        if "LIVE" in latest:
            run_by = f" · run by __{self.live}__" if self.live else ""
            lines.append(f"💼 **Your wallet** **{pct(total['LIVE'])}** · {latest['LIVE'][1]:,.0f} · {moves('LIVE')}{run_by}")
        if not self.paper:
            lines.append("*Paper trading is off, so the strategies below aren't updating (`!cb paper on`).*")
        lines.append("")
        medals = ["🥇", "🥈", "🥉"]
        for i, s in enumerate(sorted((s for s in latest if s != "LIVE"), key=lambda s: -total[s])):
            rank = medals[i] if i < 3 else f"{i + 1}."
            name = f"__**{s}**__" if s == self.live else f"**{s}**"   # the live strategy is underlined
            lines.append(f"{rank} {name} **{pct(total[s])}** · {moves(s)}")
        if render:
            ranked = sorted((s for s in latest if s != "LIVE"), key=lambda s: -total[s])

            def row(s):
                ts, v = latest[s]
                return {"name": s, "value": v, "total": total[s],
                        "tick": change(s, ts, v, 600), "day": change(s, ts, v, 86400)}
            start = db.execute("SELECT MIN(ts) FROM equity WHERE strategy != 'LIVE'").fetchone()[0] or 0
            history = {}
            for s, ts, v in db.execute("SELECT strategy, ts, value FROM equity WHERE ts >= ? ORDER BY ts",
                                       (start - 600,)):
                history.setdefault(s, []).append((ts, v))
            png = render.leaderboard(row("LIVE") if "LIVE" in latest else None,
                                     [row(s) for s in ranked], self.live, base, self.version,
                                     history, {n: s.kind for n, s in ALL.items()})
            note = None if self.paper else "Paper trading is off, so strategies aren't updating (`!cb paper on`)."
            return discord.File(png, filename="leaderboard.png"), note
        embed = self.card("🌿 Leaderboard", "\n".join(lines))
        embed.set_footer(text=f"Carrot Fund · {self.version} · returns since reset ({base:,.2f})")
        return embed

    # ---------- Commands ----------
    async def command(self, msg, owner):
        parts = msg.content.split()
        sub = parts[1] if len(parts) > 1 else "help"
        arg = parts[2] if len(parts) > 2 else None
        send = msg.channel.send

        if not owner:
            now = time.time()
            if now - self.cooldowns.get(msg.author.id, 0) < PUBLIC_COOLDOWN:
                return
            self.cooldowns[msg.author.id] = now
            if sub not in PUBLIC or sub == "help":
                await send(embed=self.card("🌿 Commands", PUBLIC_HELP))
                return

        if sub == "lb":
            reply = self.leaderboard()
        elif sub == "status":
            reply = (discord.File(self.status_image(), filename="status.png"), None) if render \
                else self.card("🌿 Status", self.status_text())
        elif sub == "strats":
            note = "Fair value = a slow average of each stock's price. Prices drift back toward it."
            if render:
                png = render.strategies([(n, s.kind, s.description) for n, s in ALL.items()], self.live, note)
                reply = (discord.File(png, filename="strategies.png"), None)
            else:
                reply = self.card("🌿 Strategies", "\n".join(
                    f"**{n}**{' · *live*' if n == self.live else ''} — {s.description}" for n, s in ALL.items()))
        elif sub == "live" and arg:
            name = resolve(arg)
            if arg != "off" and not name:
                reply = self.card("❌ Unknown strategy", "Options: " + ", ".join(f"`{n}`" for n in ALL), RED)
            else:
                self.live = name
                self.store.put("live_strategy", self.live)
                await self.update_presence()
                reply = self.card("✅ Live strategy set",
                                  f"`{name}` — {ALL[name].description}" if name else "Live trading is off.", GREEN)
        elif sub == "dry" and arg in ("on", "off"):
            self.dry = arg == "on"
            self.store.put("dry_run", self.dry)
            await self.update_presence()
            reply = self.card(f"✅ Dry run {arg}",
                              "Live trades are simulated and sent to you by DM." if self.dry else "Live trades are real.",
                              GREEN)
        elif sub == "paper" and arg in ("on", "off"):
            self.paper = arg == "on"
            self.store.put("paper_trading", self.paper)
            reply = self.card(f"✅ Paper trading {arg}",
                              "All strategies run on paper." if self.paper
                              else "Only the live strategy runs; market data is still logged.", GREEN)
        elif sub == "reset" and arg == "paper":
            live = None
            try:
                pf = await self.live_portfolio()   # also records the wallet's current net worth
                if pf is not None:
                    row = self.store.db.execute(
                        "SELECT value FROM equity WHERE strategy = 'LIVE' ORDER BY ts DESC LIMIT 1").fetchone()
                    live = row[0] if row else None
            except asyncio.TimeoutError:
                pass
            base = live or START_CASH
            self.store.db.execute("DELETE FROM state WHERE key LIKE 'paper:%' OR key LIKE 'paper_state:%'")
            self.store.db.execute("DELETE FROM equity WHERE strategy != 'LIVE'")
            self.store.db.commit()
            self.store.put("baseline", base)
            for name in ALL:
                self.store.put(f"paper:{name}", Portfolio(cash=base).to_json())
            self.store.equity({name: base for name in ALL})
            source = "the live wallet's current value" if live else "the default (the wallet couldn't be read)"
            reply = self.card("♻️ Paper portfolios reset", f"Every strategy starts at **{base:,.2f}**, {source}.", GREEN)
        elif sub == "update":
            code, out = await run_cmd("git", "pull", "--ff-only")
            if code != 0:
                reply = self.card("❌ Update failed", f"```\n{out[-1500:]}\n```", RED)
            elif "Already up to date" in out:
                reply = self.card("✅ Already up to date", f"Running {self.version}.", GREEN)
            else:
                await send(embed=self.card("⬇️ Updating", "Installing and restarting; you'll get a DM when the bot is back."))
                await run_cmd(sys.executable, "-m", "pip", "install", "-q", "-r", "requirements.txt")
                await self.close()  # the service manager restarts the bot on the new version
                return
        elif sub == "tick":
            await send(embed=self.card("⏱️ Running a tick…"))
            await self.run_tick(force=True)
            reply = self.card("✅ Tick complete", color=GREEN)
        elif sub == "say" and arg:
            text = msg.content.split(None, 2)[2]
            reply = self.card("🥕 Carroteh replied", f"`{text}`\n{quote(await self.ask(text), 1500)}")
        else:
            reply = self.card("🌿 Commands", HELP)
        if isinstance(reply, tuple):   # an image, optionally with a short note
            image, note = reply
            await send(content=note, file=image)
        else:
            await send(embed=reply)


if __name__ == "__main__":
    CarrotBot().run(TOKEN)
