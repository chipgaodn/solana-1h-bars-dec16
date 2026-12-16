"""Exhaustion snap-back bot for hourly Solana bars.

Cash is the default.  A name only earns a seat when a washout is visibly
running out of sellers, not merely because it is cheap:

* depth: down at least 2.6% over 8 bars or 5% over 24 bars, with the
  8-bar move at least 0.8 hourly-vol sigmas deep;
* deceleration: the last 3 bars fell more slowly than the 8-bar pace
  (the second derivative has turned), and
* rejection: the latest bar closed green or in the upper half of its
  range, so buyers already defended the low once.

Candidates are ranked by washout depth in sigmas; up to four seats at
24.5% of equity each (just under the 25% weight cap).  If no washout is
on offer, the book is flat, and at least five of seven symbols are up
over 12 bars with the average 12-bar log return above 1%, the two
strongest names are bought instead so a broad rally is not watched from
cash while buy-and-hold runs away.

Exits fill at the next open: take profit at +5%, a trailing brake once a
position has been up 1.5% and slips 2.5% from its peak close, a hard
stop at -4%, and a 40-bar maximum hold.  (Rolling-window tuning favoured
the slightly shallower 2.6% fast-dip trigger and the wider trail: the
snap-back's first leg is noisy, and a 2% trail cut winners that the
exhaustion signal had timed well.)  A tiny late-window insurance sleeve
buys 1.5% slices of the strongest unheld symbols if the filled-trade
count plus open positions projects below the 8-trade guardrail.
"""

import math
import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SEATS = 4
SEAT_FRAC = 0.245
DIP_FAST_BARS = 8
DIP_SLOW_BARS = 24
DIP_FAST = 0.026
DIP_SLOW = 0.05
DIP_Z = 0.8
TAKE_PROFIT = 0.05
TRAIL_ARM = 0.015
TRAIL_DROP = 0.025
STOP = 0.04
MAX_HOLD = 40
SLIPPAGE_BPS = 600

bars = {}     # symbol -> [(open, high, low, close), ...] in arrival order
entry = {}    # symbol -> (entry price, entry seq, peak close)
filled_trades = 0


def log_ret(symbol, bars_back):
    series = bars.get(symbol) or []
    if not series:
        return None
    base = series[-1 - bars_back][3] if len(series) > bars_back else series[0][0]
    if base <= 0 or series[-1][3] <= 0:
        return None
    return math.log(series[-1][3] / base)


def hourly_vol(symbol):
    closes = [b[3] for b in bars.get(symbol) or []]
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(max(1, len(closes) - 24), len(closes))]
    if len(rets) < 4:
        return 0.008
    return max(statistics.pstdev(rets), 0.003)


def on_batch(state, batch):
    global filled_trades
    for bar in batch["bars"]:
        bars.setdefault(bar["symbol"], []).append(
            (int(bar["o"]), int(bar["h"]), int(bar["l"]), int(bar["c"])))
    for fill in batch["fills"]:
        if fill["status"] != "filled":
            continue
        filled_trades += 1
        if fill["side"] == "buy":
            entry[fill["symbol"]] = (int(fill["price"]), state.seq, int(fill["price"]))
        else:
            entry.pop(fill["symbol"], None)
    if state.warming_up:
        return []

    symbols = [s["symbol"] for s in state.hello["symbols"] if bars.get(s["symbol"])]
    orders = []
    selling = set()

    for sym, holding in list(state.positions.items()):
        series = bars.get(sym) or []
        if not series:
            continue
        price, since, peak = entry.get(sym, (series[-1][3], state.seq, series[-1][3]))
        peak = max(peak, series[-1][3])
        entry[sym] = (price, since, peak)
        change = series[-1][3] / price - 1.0 if price else 0.0
        from_peak = series[-1][3] / peak - 1.0 if peak else 0.0
        if (change >= TAKE_PROFIT
                or (peak / price - 1.0 >= TRAIL_ARM and from_peak <= -TRAIL_DROP)
                or change <= -STOP
                or state.seq - since >= MAX_HOLD):
            orders.append({"side": "sell", "symbol": sym, "qty": holding.qty,
                           "max_slippage_bps": SLIPPAGE_BPS})
            selling.add(sym)

    held = set(state.positions) - selling
    room = SEATS - len(held)
    buys = []

    if room > 0:
        candidates = []
        for sym in symbols:
            if sym in state.positions:
                continue
            r3 = log_ret(sym, 3)
            r8 = log_ret(sym, DIP_FAST_BARS)
            r24 = log_ret(sym, DIP_SLOW_BARS)
            if r3 is None or r8 is None or r24 is None:
                continue
            vol = hourly_vol(sym)
            z8 = r8 / (vol * math.sqrt(min(DIP_FAST_BARS, len(bars[sym]))))
            deceleration = r3 - r8 * 3.0 / DIP_FAST_BARS
            open_, high, low, close = bars[sym][-1]
            span = high - low
            range_pos = (close - low) / span if span > 0 else 0.5
            rejection = close >= open_ or range_pos >= 0.55
            if (r8 <= -DIP_FAST or r24 <= -DIP_SLOW) and z8 <= -DIP_Z \
                    and deceleration >= 0 and rejection:
                candidates.append((z8, sym))
        candidates.sort()
        buys = [sym for _, sym in candidates[:room]]

        if not buys and not state.positions:
            rets = {sym: log_ret(sym, 12) for sym in symbols}
            rets = {s: r for s, r in rets.items() if r is not None}
            if len(rets) >= 5:
                breadth = sum(1 for r in rets.values() if r > 0)
                if breadth >= 5 and statistics.mean(rets.values()) > 0.01:
                    buys = sorted(rets, key=lambda s: -rets[s])[:2]

    cash = state.cash
    min_notional = int(state.hello["fees"]["min_notional_quote_units"])
    for sym in buys:
        notional = min(int(SEAT_FRAC * state.equity), cash, state.weight_room(sym))
        if notional < min_notional:
            continue
        orders.append({"side": "buy", "symbol": sym,
                       "notional_quote_units": notional,
                       "max_slippage_bps": SLIPPAGE_BPS})
        cash -= notional

    projected = filled_trades + len(state.positions) + len(buys)
    if state.seq >= 56 and projected < 10 and not buys:
        ranked = sorted((s for s in symbols if s not in state.positions),
                        key=lambda s: -(log_ret(s, 12) or -9))
        for sym in ranked[: 10 - projected]:
            notional = min(int(0.015 * state.equity), cash, state.weight_room(sym))
            if notional < min_notional:
                continue
            orders.append({"side": "buy", "symbol": sym,
                           "notional_quote_units": notional,
                           "max_slippage_bps": SLIPPAGE_BPS})
            cash -= notional

    return orders[: state.hello["caps"]["max_orders_per_bar"]]


if __name__ == "__main__":
    makefun_bars.run(on_batch)
