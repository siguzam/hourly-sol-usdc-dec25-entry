# Hourly SOL/USDC Paper Bot

[![Bounty](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)
[![Rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/siguzam/hourly-sol-usdc-dec25-entry/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)
[![Reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/siguzam/hourly-sol-usdc-dec25-entry/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)

## Strategy

Ranks symbols by a deterministic 12-hour and 24-hour trend score, preferring SOL on ties. Targets 70% of equity when the best symbol has positive 12-hour return, 35% when mixed, and zero when its 24-hour return is below -4%. Rebalances every six tradable bars with a 5% deadband, exits on a 7% drawdown from the held symbol's peak, and opens no new buys after tradable bar 68.

## Protocol

Reads newline-delimited JSON for the agent-fun/bars-replay/v1 protocol. It ignores hello and done messages and emits one flushed reply for each batch, with deterministic paper orders. Malformed input lines are skipped.

## Run

python3 main.py

Paper trading only, deterministic, offline, stdlib only.
