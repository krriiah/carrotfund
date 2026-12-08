"""SQLite storage: market history, raw replies, trades, and saved state."""
import json
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS ticks  (ts REAL, regime TEXT, inflation REAL, policy REAL, open INTEGER);
CREATE TABLE IF NOT EXISTS prices (ts REAL, ticker TEXT, price REAL, now_pct REAL);
CREATE TABLE IF NOT EXISTS fx     (ts REAL, ccy TEXT, price REAL, rate REAL, status TEXT);
CREATE TABLE IF NOT EXISTS raw    (ts REAL, cmd TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS news   (ts REAL, channel TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS trades (ts REAL, mode TEXT, strategy TEXT, action TEXT, reply TEXT);
CREATE TABLE IF NOT EXISTS equity (ts REAL, strategy TEXT, value REAL);
CREATE TABLE IF NOT EXISTS state  (key TEXT PRIMARY KEY, value TEXT);
"""


class Store:
    def __init__(self, path="carrot.db"):
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)

    def _w(self, sql, rows):
        self.db.executemany(sql, rows)
        self.db.commit()

    def news(self, channel, text):
        self._w("INSERT INTO news VALUES (?,?,?)", [(time.time(), channel, text)])

    def raw(self, cmd, text):
        self._w("INSERT INTO raw VALUES (?,?,?)", [(time.time(), cmd, text)])

    def market(self, m, fx):
        ts = time.time()
        self._w("INSERT INTO ticks VALUES (?,?,?,?,?)",
                [(ts, m["regime"], m["inflation"], m["policy"], int(m["open"]))])
        self._w("INSERT INTO prices VALUES (?,?,?,?)",
                [(ts, t, p, m["now"].get(t)) for t, p in m["prices"].items()])
        self._w("INSERT INTO fx VALUES (?,?,?,?,?)",
                [(ts, c, i["price"], i["rate"], i["status"]) for c, i in fx.items()])

    def trade(self, mode, strategy, action, reply=""):
        self._w("INSERT INTO trades VALUES (?,?,?,?,?)", [(time.time(), mode, strategy, action, reply)])

    def equity(self, values: dict):
        ts = time.time()
        self._w("INSERT INTO equity VALUES (?,?,?)", [(ts, k, v) for k, v in values.items()])

    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, key, value):
        self._w("INSERT OR REPLACE INTO state VALUES (?,?)", [(key, json.dumps(value))])
