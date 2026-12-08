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
import traceback

import discord
from discord.ext import tasks
from dotenv import load_dotenv

import alerts
import parsers as P
from engine import Ctx, Portfolio, accrue_fx, buy_qty, paper_execute, split_orders, STOCK_FEE, START_CASH
from store import Store
from strategies import ALL, LEGACY_NAMES, USES_AMO, resolve

load_dotenv()
TOKEN = os.environ["DISCORD_TOKEN"]
CHANNEL_ID = int(os.environ["CHANNEL_ID"])
CARROTEH_ID = int(os.environ["CARROTEH_ID"])
OWNER_ID = int(os.environ["OWNER_ID"])
CMD_MARKET = os.getenv("CMD_MARKET", ">m")
CMD_FX = os.getenv("CMD_FX", ">fx")
CMD_PORTFOLIO = os.getenv("CMD_PORTFOLIO", ">p")
TICK_DELAY = int(os.getenv("TICK_DELAY_SECONDS", "45"))
REPLY_TIMEOUT = 25
HERE = os.path.dirname(os.path.abspath(__file__))

EMBED_COLOR = 0x3FA34D   # leaf green, distinct from Carroteh's orange

# Market ticks happen at :00, :20 and :40; the bot checks in shortly after each.
TICK_TIMES = [dt.time(h, m, TICK_DELAY % 60, tzinfo=dt.timezone.utc) for h in range(24) for m in (0, 20, 40)]

HELP = """**Commands**
`!cb status` — version, settings (live strategy, dry run, paper trading) and the market
`!cb strats` — list strategies, with the live one marked
`!cb lb` — leaderboard (paper strategies and the live wallet)
`!cb live <name>` / `!cb live off` — choose the live strategy
`!cb dry on` / `!cb dry off` — simulate live trades / place real trades
`!cb paper on` / `!cb paper off` — run the other strategies on paper
`!cb reset paper` — restart all paper portfolios at the live wallet's value
`!cb tick` — run a tick now
`!cb say <command>` — send a Carroteh command and show the reply
`!cb update` — install the latest version from GitHub and restart"""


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


class CarrotBot(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents)
        self.store = Store()
        self.migrate_names()
        self.cmd_lock = asyncio.Lock()
        self.tick_lock = asyncio.Lock()
        self.channel = None
        self.live = resolve(self.store.get("live_strategy", os.getenv("LIVE_STRATEGY", "equal_weight")))
        self.dry = self.store.get("dry_run", os.getenv("DRY_RUN", "1") == "1")
        self.paper = self.store.get("paper_trading", os.getenv("PAPER_TRADING", "1") == "1")
        self.last_ctx = None
        self.version = "unknown"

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

    # ---------- Discord plumbing ----------
    async def setup_hook(self):
        self.tick_loop.start()

    async def on_ready(self):
        self.channel = self.get_channel(CHANNEL_ID) or await self.fetch_channel(CHANNEL_ID)
        self.version = read_version()
        print(f"Logged in as {self.user}; live={self.live} dry={self.dry} paper={self.paper} version={self.version}")
        await self.update_presence()
        await self.dm(f"Online · {self.version} · {self.settings_line()}")

    async def update_presence(self):
        """Show the version and live strategy as the bot's Discord status."""
        text = f"{self.version} · {self.live or 'no live strategy'}" + (" (dry run)" if self.dry else "")
        try:
            await self.change_presence(activity=discord.CustomActivity(name=text))
        except discord.HTTPException as e:
            print("Presence update failed:", e)

    def settings_line(self):
        mode = "simulated" if self.dry else "real trades"
        return f"live strategy **{self.live or 'off'}** ({mode}) · paper trading {'on' if self.paper else 'off'}"

    async def dm(self, text):
        try:
            user = self.get_user(OWNER_ID) or await self.fetch_user(OWNER_ID)
            await user.send(text[:1900])
        except discord.HTTPException as e:
            print("DM failed:", e)

    async def ask(self, cmd) -> str:
        """Send a Carroteh command in the bot channel and return the text of its reply."""
        async with self.cmd_lock:
            sent = await self.channel.send(cmd)

            def check(m):
                if m.channel.id != CHANNEL_ID or m.author.id != CARROTEH_ID:
                    return False
                return m.reference is None or m.reference.message_id == sent.id

            msg = await self.wait_for("message", check=check, timeout=REPLY_TIMEOUT)
            await asyncio.sleep(1.5)  # embeds can arrive shortly after the message
            try:
                msg = await self.channel.fetch_message(msg.id)
            except discord.HTTPException:
                pass
            text = P.message_text(msg)
            self.store.raw(cmd, text)
            await asyncio.sleep(1.0)  # pace commands
            return text

    # ---------- Tick ----------
    @tasks.loop(time=TICK_TIMES)
    async def tick_loop(self):
        await self.run_tick()

    @tick_loop.before_loop
    async def _wait_ready(self):
        await self.wait_until_ready()

    async def run_tick(self):
        if self.tick_lock.locked():
            return
        async with self.tick_lock:
            try:
                await self._tick()
            except asyncio.TimeoutError:
                await self.dm("⚠️ No reply from Carroteh this tick; skipped.")
            except Exception as e:  # keep the loop running
                traceback.print_exc()
                await self.dm(f"⚠️ Tick error: `{type(e).__name__}: {e}`")

    async def _tick(self):
        m = P.parse_market(await self.ask(CMD_MARKET))
        if not m:
            await self.dm(f"⚠️ Could not read the `{CMD_MARKET}` reply (saved in the `raw` table).")
            return
        fx = P.parse_fx(await self.ask(CMD_FX))
        self.store.market(m, fx)
        if m["prices"]:
            self.store.put("last_prices", m["prices"])
        else:  # market closed with no price table: value holdings at the last known prices
            m["prices"] = self.store.get("last_prices", {})

        prev_regime = self.store.get("regime")
        prev_policy = self.store.get("policy")
        ctx = Ctx(m["prices"], m["now"], m["regime"], prev_regime, m["open"], fx, m["inflation"], m["policy"])
        self.last_ctx = ctx

        if prev_regime and m["regime"] and m["regime"] != prev_regime:
            await self.dm(f"Regime change: **{prev_regime} → {m['regime']}**")
        if prev_policy is not None and m["policy"] is not None and abs(m["policy"] - prev_policy) > 1e-9:
            await self.dm(f"Policy rate changed: {prev_policy:.2f} → **{m['policy']:.2f}%/day**")
        amo = fx.get("AMO")
        if amo and amo["status"] == "clear" and self.store.get("amo_status", "clear") != "clear":
            await self.dm(f"AMO: Emergency Meeting has ended. Holding AMO earns {amo['rate']:.2f}%/day again.")
            self.store.put("amo_status", "clear")
        # opportunity alerts (always on)
        for message in alerts.due(self.store, alerts.find(ctx)):
            await self.dm(message)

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
            accrue_fx(pf, ctx.fx)
            for line in paper_execute(pf, strat.decide(ctx, pf, st), ctx):
                self.store.trade("paper", name, line)
            self.store.put(f"paper:{name}", pf.to_json())
            self.store.put(f"paper_state:{name}", st)
            values[name] = pf.value(ctx.prices, ctx.fx)
        self.store.equity(values)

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
            await self.dm(f"⚠️ Could not read `{CMD_PORTFOLIO}`; no live trades this tick.")
            return
        st = self.store.get(self.state_key, {})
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

    async def send_order(self, o, ctx, pf):
        cmd = self.order_to_cmd(o, ctx, pf)
        if not cmd:
            return
        if self.dry:
            self.store.trade("dry", self.live, cmd)
            await self.dm(f"Simulated: `{cmd}`")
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
        self.store.trade("live", self.live, cmd, reply)
        if not failed and o[0] == "fxbuy":
            self.store.put(self.amo_key, True)
        if not failed and o[0] == "fxsell":
            self.store.put(self.amo_key, False)
        await self.dm(f"{'❌ Failed' if failed else '✅ Filled'}: `{cmd}`\n> {reply[:300]}")

    # ---------- Events between ticks ----------
    async def on_message(self, msg: discord.Message):
        if msg.author.id == CARROTEH_ID:
            text = P.message_text(msg)
            if msg.channel.id != CHANNEL_ID:   # announcements, e.g. #market-news
                self.store.news(getattr(msg.channel, "name", str(msg.channel.id)), text)
            warning = P.amo_warning(text)
            if warning:
                await self.on_amo_warning(warning)
        elif msg.author.id == OWNER_ID and msg.content.startswith("!cb"):
            await self.owner_command(msg)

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
            if self.dry:
                self.store.put(self.amo_key, False)
                await self.dm("Simulated: `>xs AMO all` (Emergency Meeting warning)")
            else:
                reply = await self.ask(">xs AMO all")
                ok = not P.looks_failed(reply)
                if ok:
                    self.store.put(self.amo_key, False)
                self.store.trade("live", self.live, ">xs AMO all (meeting warning)", reply)
                await self.dm(f"{'✅ Filled' if ok else '❌ Failed'}: `>xs AMO all` (Emergency Meeting warning)\n> {reply[:300]}")
        if last == "clear":
            await self.dm(f"AMO: Emergency Meeting **{status.replace('_', ' ')}**.")
        self.store.put("amo_status", status)

    # ---------- Leaderboard ----------
    SHORT = {"equal_weight": "eq_wt", "equal_rebalance": "eq_rebal", "dip_buyer": "dip", "sus_cycle": "sus_cyc",
             "regime_rotation": "regime", "amo_carry": "amo", "momentum": "momentum", "reversal": "reversal",
             "trend_3": "trend_3", "sus_flip": "sus_flip", "volatility_chaser": "vol_chs", "LIVE": "LIVE"}

    def leaderboard(self):
        """Compact table (fits Discord on mobile): value, return since reset, gap to LIVE,
        change over the last tick and the last day."""
        db, base = self.store.db, self.baseline

        def value_at_or_before(name, ts):
            row = db.execute("SELECT value FROM equity WHERE strategy = ? AND ts <= ? ORDER BY ts DESC LIMIT 1",
                             (name, ts)).fetchone()
            return row[0] if row else None

        latest = db.execute("SELECT strategy, MAX(ts), value FROM equity GROUP BY strategy").fetchall()
        if not latest:
            return "No data yet; the leaderboard fills in after the next tick."  # plain text
        total = {s: 100 * (v / base - 1) for s, _, v in latest}
        live_total = total.get("LIVE")

        def pct(x):
            return f"{x:+.1f}" if x is not None else "-"

        def change(name, now_ts, now_value, seconds):
            old = value_at_or_before(name, now_ts - seconds)
            return 100 * (now_value / old - 1) if old else None

        rows = []
        for s, ts, v in sorted(latest, key=lambda r: -total[r[0]]):
            vs_live = None if s == "LIVE" or live_total is None else total[s] - live_total
            rows.append(f"{'>' if s == self.live else ' '}{self.SHORT.get(s, s[:8]):<8}{v:>6,.0f}"
                        f"{pct(total[s]):>6}{pct(vs_live):>6}{pct(change(s, ts, v, 600)):>6}"
                        f"{pct(change(s, ts, v, 86400)):>6}")
        header = f" {'strat':<8}{'val':>6}{'tot%':>6}{'vsLV':>6}{'tick%':>6}{'day%':>6}"
        embed = discord.Embed(title="🌿 Carrot Fund · Leaderboard", color=EMBED_COLOR,
                              description="```\n" + header + "\n" + "\n".join(rows) + "\n```",
                              timestamp=dt.datetime.now(dt.timezone.utc))
        if not self.paper:
            embed.add_field(name="Paper trading is off", value="Paper strategies aren't updating · `!cb paper on`", inline=False)
        embed.set_footer(text=f"{self.version} · > live · tot since reset ({base:,.2f}) · vsLV = pts vs LIVE")
        return embed

    # ---------- Owner commands ----------
    async def owner_command(self, msg):
        parts = msg.content.split()
        sub = parts[1] if len(parts) > 1 else "help"
        arg = parts[2] if len(parts) > 2 else None
        reply = None

        if sub == "lb":
            reply = self.leaderboard()
        elif sub == "status":
            c = self.last_ctx
            market = (f"{c.regime} · inflation {c.inflation}%/day · policy {c.policy}%/day · "
                      f"AMO {str(c.fx.get('AMO', {}).get('status', 'n/a')).replace('_', ' ')}") if c else "no tick yet"
            reply = (f"**Settings** · {self.version}\n"
                     f"Live strategy: **{self.live or 'off'}**\n"
                     f"Dry run: **{'on' if self.dry else 'off'}** ({'live trades simulated' if self.dry else 'real trades'})\n"
                     f"Paper trading: **{'on' if self.paper else 'off'}**\n"
                     f"\n"
                     f"**Market:** {market}")
        elif sub == "strats":
            reply = "**Strategies**\n" + "\n".join(
                f"`{n}` — {s.description}" + (" **(live)**" if n == self.live else "") for n, s in ALL.items())
        elif sub == "live" and arg:
            name = resolve(arg)
            if arg != "off" and not name:
                reply = "Unknown strategy. Options: " + ", ".join(ALL)
            else:
                self.live = name
                self.store.put("live_strategy", self.live)
                reply = f"Live strategy set to **{self.live or 'off'}**."
                await self.update_presence()
        elif sub == "dry" and arg in ("on", "off"):
            self.dry = arg == "on"
            self.store.put("dry_run", self.dry)
            reply = "Dry run **on**: live trades are simulated." if self.dry else "Dry run **off**: live trades are real."
            await self.update_presence()
        elif sub == "paper" and arg in ("on", "off"):
            self.paper = arg == "on"
            self.store.put("paper_trading", self.paper)
            reply = ("Paper trading **on**." if self.paper
                     else "Paper trading **off**. Only the live strategy runs; market data is still logged.")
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
            source = "the live wallet's current value" if live else "START_CASH (live value unavailable)"
            reply = f"Paper portfolios reset to {base:,.2f}, {source}. Returns are now measured from this value."
        elif sub == "update":
            code, out = await run_cmd("git", "pull", "--ff-only")
            if code != 0:
                reply = f"❌ Update failed:\n```\n{out[-1500:]}\n```"
            elif "Already up to date" in out:
                reply = f"Already up to date ({self.version})."
            else:
                await msg.channel.send("Update downloaded. Installing and restarting; you'll get a DM when the bot is back online.")
                await run_cmd(sys.executable, "-m", "pip", "install", "-q", "-r", "requirements.txt")
                await self.close()  # the service manager restarts the bot on the new version
                return
        elif sub == "tick":
            await msg.channel.send("Running a tick…")
            await self.run_tick()
            reply = "Tick complete."
        elif sub == "say" and arg:
            text = msg.content.split(None, 2)[2]
            reply = "Carroteh replied:\n> " + (await self.ask(text))[:1500]
        else:
            reply = HELP
        if isinstance(reply, discord.Embed):
            await msg.channel.send(embed=reply)
        else:
            await msg.channel.send(reply)


if __name__ == "__main__":
    CarrotBot().run(TOKEN)
