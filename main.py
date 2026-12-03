"""BTC 1-minute scalp bot for make.fun btc-race-4h-20261202-1000.

Two layers, one position at a time (long only, cbBTC/USDC):

1. Snap-back core: after a sharp 5-bar drop (>= 45 bps) the pool price
   tends to snap back over the next ~10 bars (dev-window finding:
   mean +17 bps over 10 bars after a 5-bar drop beyond -30 bps, larger
   after deeper drops). Buy $700, add $300 if the drop deepens to
   >= 65 bps, exit at +120 bps or after 12 bars held, whichever first.
   No stop-loss on the core: the exit is time-boxed, the snap-back
   either happens within 12 bars or the trade is closed flat-ish.

2. Pace-keeper filler: the race needs >= 20 filled orders per 240 bars.
   While the trailing-240-bar fill count runs behind a pace of 21,
   buy $100 dips (>= 8 bps below the 10-bar high), exit at +25 bps,
   -15 bps, or after 10 bars. A core signal always pre-empts a filler
   position (sell the filler, buy the core next bar).

Everything is a pure function of the bars seen: no clock, no
environment, no randomness. Two runs on the same data are identical.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
BPS = 10_000
MAX_SLIPPAGE_BPS = 300

# Core layer.
CORE_DROP_BPS = 45          # 5-bar drop that triggers a core buy
CORE_SIZE_UNITS = 700_000_000      # $700
CORE_ADD_DROP_BPS = 65      # drop that triggers the $300 add-on
CORE_ADD_UNITS = 300_000_000       # $300
CORE_TP_BPS = 120
CORE_MAX_HOLD = 12          # bars

# Filler layer.
FILLER_DIP_BPS = 8          # dip below the 10-bar high
FILLER_SIZE_UNITS = 100_000_000    # $100 (the minimum buy)
FILLER_TP_BPS = 25
FILLER_SL_BPS = 15
FILLER_MAX_HOLD = 10
FILLER_HIGH_BARS = 10

# Pace keeper: 21 filled orders per 240 bars.
PACE_TARGET = 21
PACE_WINDOW = 240


class Bot:
    def __init__(self):
        self.closes = []        # raw close ints, one per bar seen
        self.fills = []         # fill_bar seq of every filled order
        self.mode = None        # None | "core" | "filler"
        self.hold = 0           # bars held (first bar after fill counts as 1)
        self.added = False      # core add-on already used for this position

    def entry_price(self, state):
        """Average entry price (raw price units) from the position's cost
        basis, which includes fees. None when flat."""
        pos = state.positions.get(SYMBOL)
        if pos is None or pos.qty <= 0:
            return None
        sym = state.symbols[SYMBOL]
        qs = state.hello["capital"]["quote_scale"]
        scale = 10 ** (sym["qty_scale"] + sym["price_scale"])
        return pos.cost * scale // (pos.qty * 10 ** qs)

    def drop_bps(self, bars_back):
        """How far the latest close fell from the close `bars_back` ago, bps."""
        n = len(self.closes)
        if n <= bars_back:
            return 0
        old = self.closes[n - 1 - bars_back]
        new = self.closes[-1]
        if old <= 0:
            return 0
        return (old - new) * BPS // old

    def high_dip_bps(self):
        """How far the latest close sits below the trailing high, bps."""
        n = len(self.closes)
        if n == 0:
            return 0
        hi = max(self.closes[max(0, n - FILLER_HIGH_BARS):])
        if hi <= 0:
            return 0
        return (hi - self.closes[-1]) * BPS // hi

    def behind_pace(self, seq):
        """True when filled orders in the trailing window lag the pace."""
        lo = seq - PACE_WINDOW + 1
        count = sum(1 for f in self.fills if f >= lo)
        seen = min(seq + 1, PACE_WINDOW)
        return count * PACE_WINDOW < PACE_TARGET * seen

    def on_batch(self, state, batch):
        bar = state.latest.get(SYMBOL)
        if bar is None:
            return []
        self.closes.append(int(bar["c"]))
        for fill in batch.get("fills", []):
            if fill.get("status") == "filled" and fill.get("symbol") == SYMBOL:
                self.fills.append(int(fill["fill_bar"]))

        if state.warming_up:
            return []

        pos = state.positions.get(SYMBOL)
        qty = pos.qty if pos is not None else 0
        if qty <= 0:
            # Flat: reconcile (a buy may have been rejected, a sell filled).
            self.mode = None
            self.hold = 0
            self.added = False
        else:
            self.hold += 1

        # --- holding: manage the open position -------------------------
        if qty > 0:
            # A core signal pre-empts a filler position: sell now, the
            # core buy follows on the next bar.
            if self.mode == "filler" and self.drop_bps(5) >= CORE_DROP_BPS:
                self.mode = None
                self.hold = 0
                self.added = False
                return [{"side": "sell", "symbol": SYMBOL, "qty": qty,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            entry = self.entry_price(state)
            close = int(bar["c"])
            ret_bps = 0 if not entry else (close - entry) * BPS // entry
            if self.mode == "core":
                if ret_bps >= CORE_TP_BPS or self.hold >= CORE_MAX_HOLD:
                    self.mode = None
                    self.hold = 0
                    self.added = False
                    return [{"side": "sell", "symbol": SYMBOL, "qty": qty,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}]
                if (not self.added and self.drop_bps(5) >= CORE_ADD_DROP_BPS
                        and state.cash >= 150_000_000):
                    self.added = True
                    size = min(CORE_ADD_UNITS, state.cash)
                    return [{"side": "buy", "symbol": SYMBOL,
                             "notional_quote_units": size,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            else:
                if (ret_bps >= FILLER_TP_BPS or ret_bps <= -FILLER_SL_BPS
                        or self.hold >= FILLER_MAX_HOLD):
                    self.mode = None
                    self.hold = 0
                    self.added = False
                    return [{"side": "sell", "symbol": SYMBOL, "qty": qty,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            return []

        # --- flat: look for an entry ------------------------------------
        if self.drop_bps(5) >= CORE_DROP_BPS and state.cash >= CORE_SIZE_UNITS:
            self.mode = "core"
            self.hold = 0
            self.added = False
            return [{"side": "buy", "symbol": SYMBOL,
                     "notional_quote_units": CORE_SIZE_UNITS,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        if (self.behind_pace(state.seq)
                and self.high_dip_bps() >= FILLER_DIP_BPS
                and state.cash >= FILLER_SIZE_UNITS):
            self.mode = "filler"
            self.hold = 0
            self.added = False
            return [{"side": "buy", "symbol": SYMBOL,
                     "notional_quote_units": FILLER_SIZE_UNITS,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        return []


makefun_bars.run(Bot().on_batch)
