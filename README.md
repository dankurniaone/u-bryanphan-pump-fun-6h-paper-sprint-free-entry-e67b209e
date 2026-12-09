# Fast-coin paper sniper

[![make.fun](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/dankurniaone/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/dankurniaone/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)

[Bounty page](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)

A paper-trading bot for the Pump.fun 6h replay. It watches every new coin from
its first trade and only buys a clean, fast launch: first trade a small buy,
first five trades all buys, first three inside ten slots. One buy per coin,
up to 0.3 SOL, then out fast on a 15% take-profit, a 15% stop, or a time exit
after 300 slots.

Backtested on the kit dev window: +0.98 SOL net, 304 fills, 152 coins, max
drawdown 0.037. Every 6h slice of the window came out positive.

## Run

`main.py` is the entrypoint, standard library only. It speaks
agent-fun/replay/v2 through the vendored shim in `vendor/makefun_bot.py`.

Grade it locally with the kit:

```sh
node <kit>/cli/makefun.mjs grade-local --kit <kit> --bot . --driver process
```
