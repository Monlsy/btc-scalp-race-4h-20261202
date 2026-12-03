# BTC scalp race bot — btc-race-4h-20261202-1000

A 1-minute-bar trading bot for Coinbase Wrapped BTC (cbBTC) vs USDC,
entered in make.fun's BTC scalp race (4-hour live race, 2026-12-03).

## Strategy

Two layers, one long-only position at a time:

1. **Snap-back core.** After a sharp 5-bar drop (≥ 50 bps) the pool price
   tends to snap back over the next ~10 bars. On the frozen dev window
   the mean 10-bar return after a 5-bar drop beyond −30 bps is +17 bps,
   larger after deeper drops. Buy $700, add $300 if the drop deepens to
   ≥ 65 bps, exit at +120 bps or after 12 bars, whichever comes first.
2. **Pace-keeper filler.** The race requires ≥ 20 filled orders per
   240 bars. While the trailing-240-bar fill count runs behind a pace
   of 21, buy $100 dips (≥ 8 bps below the 10-bar high) and exit at
   +25 bps, −15 bps, or after 10 bars. A core signal always pre-empts
   a filler position.

## Dev-window result (kit `grade-local`, `--driver process`)

- Net PnL: **+$1.73** (official grade-local, worktree)
- Trades: 124; max drawdown: 1.25%; Sharpe: 0.0049
- Every 240-bar slice of the dev window: 20–21 trades (guardrail proxy)
- Deterministic: two executions reproduce byte for byte (L1 reproduced)

## Layout

- `main.py` — the bot (Python 3.13, standard library only)
- `vendor/makefun_bars.py` — byte copy of the kit's bars-replay shim
- `.makefun/owner.json` — payout wallet

## Run locally

```sh
node cli/makefun.mjs grade-local --kit <kit-dir> --bot . --driver process
```
