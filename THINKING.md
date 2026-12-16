# Thinking

The scored window is 72 hourly bars over seven symbols, a 25% per-symbol
weight cap, roughly 15 bps of friction per side, a guardrail of at least
8 trades with drawdown under 25%, and a placement bar set by an
equal-weight buy-and-hold of the whole universe. Pure cash cannot place;
full-time momentum churn pays fees to whipsaw, and on the dev tape most
momentum entries finished deep negative while dip-buyers led.

The twist here versus a plain washout buyer is timing the turn instead
of catching the fall. A candidate must be genuinely washed out (down 3%
in 8 bars or 5% in 24, at least 0.8 hourly-vol sigmas deep on the fast
leg), but also decelerating — the last 3 bars falling more slowly than
the 8-bar pace — with the latest bar closing green or in the upper half
of its range. In rolling 72-bar windows cut from the dev dataset this
exhaustion confirmation beat both the unconfirmed dip and either
confirmation alone, and it keeps the bot out of the steepest part of a
continuing slide, which is where a 72-bar window does its damage.

Four seats at 24.5% keep a full book nearly invested without breaching
the weight cap. The one exception to cash-by-default is a broad up-tape
(five of seven up over 12 bars, average move above 1%) with a flat
book: then the two strongest names are bought, because the placement bar
is buy-and-hold and sitting out a rally forfeits it. Exits are
mechanical — +5% take profit, a trailing brake after a +2% peak, a -4%
stop, a 40-bar hold cap — and a tiny late insurance sleeve guarantees
the 8-trade guardrail on a quiet tape without moving PnL.
