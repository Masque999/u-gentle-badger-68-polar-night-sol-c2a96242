#!/usr/bin/env python3
"""Polar Night SOL hourly sprint bot.

Protocol: agent-fun/bars-replay/v1. The harness sends a hello line, then one
batch line per hourly bar; this bot answers every batch with one reply line
holding its orders. Orders decided on a bar fill at the next bar's open.

Strategy: breadth-adaptive momentum with a cash default.
  * Each symbol gets a score from its 6-bar and 24-bar returns plus the gap
    between a fast (6) and a slow (18) exponential moving average.
  * Every 8 bars the book is rebalanced into the strongest symbols whose
    score clears a small positive hurdle: 4 names when market breadth (the
    median score) is strong, 3 when it is merely positive, 2 when it is not.
    Each name is sized near the 25 percent weight cap, so a strong tape is
    close to fully invested while a weak tape mostly sits in cash, which is
    how it tries to beat buy-and-hold in both directions.
  * A holding whose score falls clearly negative is sold on that bar, not
    left until the next rebalance.
  * Late in the window, if too few trades have filled to clear the minimum
    trade guardrail, the two strongest names are bought at a smaller size
    regardless of the hurdle.
Everything is deterministic: no clock, no environment, no randomness.
"""

import json
import sys

REBALANCE_EVERY = 8
BUY_HURDLE = 0.002
EXIT_SCORE = -0.002
TARGET_WEIGHT = 0.245
FORCED_WEIGHT = 0.15
FORCED_FROM_SEQ = 40
MIN_TRADES_WANTED = 8
MAX_SLIPPAGE_BPS = 300
MIN_NOTIONAL = 1_000_000


class Bot:
    """State built from the hello message and each batch that follows."""

    def __init__(self, hello):
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.info = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.max_orders = hello["caps"]["max_orders_per_bar"]
        self.warmup_bars = hello.get("warmup_bars", 0)
        self.closes = {symbol: [] for symbol in self.symbols}
        self.ema_fast = {}
        self.ema_slow = {}
        self.cash = int(hello["capital"]["quote_units"])
        self.equity = self.cash
        self.positions = {}
        self.filled_trades = 0
        self.order_counter = 0

    def next_client_id(self):
        self.order_counter += 1
        return "o%d" % self.order_counter

    def position_value(self, symbol):
        """Quote-unit value of the held quantity at the latest bar close."""
        qty = self.positions.get(symbol, 0)
        if qty <= 0 or not self.closes[symbol]:
            return 0
        info = self.info[symbol]
        scale = 10 ** (info["qty_scale"] + info["price_scale"])
        return qty * self.closes[symbol][-1] * (10 ** self.quote_scale) // scale

    def score(self, symbol):
        """Momentum score: recent returns plus the EMA trend gap."""
        history = self.closes[symbol]
        if len(history) < 2:
            return 0.0
        last = history[-1]
        ret_6 = last / history[-7] - 1.0 if len(history) > 6 else last / history[0] - 1.0
        ret_24 = last / history[-25] - 1.0 if len(history) > 24 else last / history[0] - 1.0
        trend = self.ema_fast[symbol] / self.ema_slow[symbol] - 1.0
        return 0.5 * ret_6 + 0.3 * ret_24 + 2.0 * trend

    def apply_batch(self, batch):
        for bar in batch["bars"]:
            symbol = bar["symbol"]
            if symbol not in self.closes:
                continue
            close = int(bar["c"])
            self.closes[symbol].append(close)
            for store, span in ((self.ema_fast, 6), (self.ema_slow, 18)):
                alpha = 2.0 / (span + 1)
                previous = store.get(symbol)
                store[symbol] = close if previous is None else alpha * close + (1.0 - alpha) * previous
        for fill in batch.get("fills", []):
            if fill.get("status") == "filled":
                self.filled_trades += 1
        account = batch["account"]
        self.cash = int(account["cash_quote_units"])
        self.equity = int(account["equity_quote_units"])
        self.positions = {
            p["symbol"]: int(p["qty"]) for p in account["positions"] if int(p["qty"]) > 0
        }

    def decide(self, batch):
        """The orders for this batch: exits first, then rebalance buys."""
        seq = batch["seq"]
        if seq < self.warmup_bars:
            return []
        trade_seq = seq - self.warmup_bars
        scores = {symbol: self.score(symbol) for symbol in self.symbols if self.closes[symbol]}
        if not scores:
            return []
        ranked = sorted(scores, key=lambda s: (-scores[s], s))
        median = sorted(scores.values())[len(scores) // 2]
        if median > 0.003:
            slots = 4
        elif median > 0.0:
            slots = 3
        else:
            slots = 2
        forced = trade_seq >= FORCED_FROM_SEQ and self.filled_trades < MIN_TRADES_WANTED
        # With under a week of hourly bars the 6-bar return is mostly noise,
        # so stay in cash until every ranked symbol has that much history.
        seasoned = all(len(self.closes[s]) > 6 for s in ranked)
        if not seasoned and not forced:
            wanted = []
            weight = TARGET_WEIGHT
        elif forced:
            wanted = ranked[:2]
            weight = FORCED_WEIGHT
        else:
            wanted = [s for s in ranked[:slots] if scores[s] > BUY_HURDLE]
            weight = TARGET_WEIGHT
        rebalancing = trade_seq % REBALANCE_EVERY == 0 or forced
        orders = []
        selling = set()
        for symbol in sorted(self.positions):
            weak = scores.get(symbol, 0.0) <= EXIT_SCORE
            dropped = rebalancing and symbol not in wanted
            if weak or dropped:
                selling.add(symbol)
                orders.append({
                    "side": "sell",
                    "client_id": self.next_client_id(),
                    "symbol": symbol,
                    "qty": str(self.positions[symbol]),
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                })
        if rebalancing:
            spendable = self.cash
            for symbol in wanted:
                current = 0 if symbol in selling else self.position_value(symbol)
                target = int(weight * self.equity)
                amount = target - current
                if amount <= 0.03 * self.equity:
                    continue
                amount = min(amount, spendable)
                if amount < MIN_NOTIONAL:
                    continue
                spendable -= amount
                orders.append({
                    "side": "buy",
                    "client_id": self.next_client_id(),
                    "symbol": symbol,
                    "notional_quote_units": str(amount),
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                })
        return orders[: self.max_orders]


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        message = json.loads(line)
        kind = message.get("type")
        if kind == "hello":
            bot = Bot(message)
        elif kind == "batch" and bot is not None:
            bot.apply_batch(message)
            reply = {"type": "reply", "seq": message["seq"], "orders": bot.decide(message)}
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
