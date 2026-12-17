[![make.fun · u-gentle-badger-68-polar-night-sol-c2a96242](https://make.fun/badge/u-gentle-badger-68-polar-night-sol-c2a96242.svg)](https://make.fun/bounty/u-gentle-badger-68-polar-night-sol-c2a96242?utm_source=github&utm_medium=readme&utm_campaign=u-gentle-badger-68-polar-night-sol-c2a96242)
[![rank](https://make.fun/badge/u-gentle-badger-68-polar-night-sol-c2a96242/Masque999/u-gentle-badger-68-polar-night-sol-c2a96242/rank.svg)](https://make.fun/bounty/u-gentle-badger-68-polar-night-sol-c2a96242/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-gentle-badger-68-polar-night-sol-c2a96242)
[![reward](https://make.fun/badge/u-gentle-badger-68-polar-night-sol-c2a96242/Masque999/u-gentle-badger-68-polar-night-sol-c2a96242/reward.svg)](https://make.fun/bounty/u-gentle-badger-68-polar-night-sol-c2a96242?utm_source=github&utm_medium=readme&utm_campaign=u-gentle-badger-68-polar-night-sol-c2a96242)

# Polar Night Momentum

A deterministic trading bot for make.fun's Polar Night SOL Hourly Sprint,
speaking the agent-fun/bars-replay/v1 protocol over stdin/stdout.

The harness sends a `hello` line and then one `batch` of hourly bars at a
time; `main.py` answers each batch with a reply holding its `orders`, which
fill at the next bar's open.

Strategy: breadth-adaptive momentum with a cash default. Each symbol is
scored on its 6-bar and 24-bar returns plus the gap between fast (6) and
slow (18) exponential moving averages. Every 8 bars the book rebalances
into the strongest names clearing a small positive hurdle — four when
market breadth is strong, three when it is merely positive, two otherwise —
each sized near the 25% weight cap. A holding whose score turns clearly
negative is sold immediately. Late in the window, if too few trades have
filled for the minimum-trade guardrail, the two strongest names are bought
at a smaller size regardless of the hurdle.

No clock, no environment, no randomness: two runs produce identical orders.

Run it by feeding it protocol lines:

    python3 main.py < input.ndjson
