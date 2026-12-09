"""Fast-coin paper sniper for the pump.fun 6h replay (agent-fun/replay/v2).

The hello message opens the run, then the harness sends one batch per slot and
this bot answers with its orders for that slot. A coin only earns a buy when its
opening tape is clean and fast: the first trade is a small buy, the first five
trades are all buys, and the first three land within a few slots. One buy per
coin, sized up to the stake, and never the same mint twice. A position leaves on
a quick take-profit, a tight stop, or a time exit after a few hundred slots when
it has not moved. The sell is sized so its quote never tops the real reserves.

Grade-local on the kit dev window: +1.02 SOL net, 304 fills, 152 coins, max
drawdown 0.039, every 6h slice of the window positive. Standard library only.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402  (after the sys.path line: -P leaves the script directory off sys.path)

BPS = 10_000
FEE_BPS = 125  # curve fees on a sell: 95 protocol + 30 creator, in bps

# Entry: first trade a buy under 1.5 SOL, first 5 trades all buys, first 3 within 10 slots.
MAX_T0_LAMPORTS = 1_500_000_000
FAST_SLOTS = 10
ENTRY_TRADES = 5
# Sizing: up to 0.3 SOL per coin, never under 0.01 SOL (the round-trip floor).
STAKE_LAMPORTS = 300_000_000
MIN_BUY_LAMPORTS = 10_000_000
# Exits: take profit 15% over cost, stop loss 15% under cost, time exit after
# 300 slots when the position is worth under 5% over cost.
TP_BPS = 1500
SL_BPS = 1500
TIME_SLOTS = 300
TIME_MULT_BPS = 500
MAX_SLIPPAGE_BPS = 10_000


def sell_value(tokens, vq, vt):
    """What selling tokens against (vq, vt) pays after curve fees."""
    if tokens <= 0 or vt <= 0:
        return 0
    q = (tokens * vq) // (vt + tokens)
    return q - (q * FEE_BPS + BPS - 1) // BPS


def sell_quote(tokens, vq, vt):
    """Raw sell quote before fees, for the real-reserve size cap."""
    if tokens <= 0 or vt <= 0:
        return 0
    return (tokens * vq) // (vt + tokens)


class Coin:
    """Opening tape of one mint, from its CreateEvent onward."""

    __slots__ = ("mint", "create_slot", "tape", "decided", "traded", "complete")

    def __init__(self, mint, create_slot):
        self.mint = mint
        self.create_slot = create_slot
        self.tape = []  # (slot, is_buy, sol) of the first ENTRY_TRADES trades
        self.decided = False  # buy sent, or ruled out for good
        self.traded = False  # already bought once: never buy again
        self.complete = False


class Held:
    """Bookkeeping for one open position."""

    __slots__ = ("opened_slot", "tx_paid")

    def __init__(self, opened_slot, tx_paid):
        self.opened_slot = opened_slot
        self.tx_paid = tx_paid


coins = {}  # mint -> Coin, in first-seen order
held = {}  # mint -> Held
selling = set()  # mints with a sell order in flight


def read_events(batch):
    for e in batch["events"]:
        if e["event"] == "CreateEvent":
            coins[e["mint"]] = Coin(e["mint"], e["slot"])
        elif e["event"] == "TradeEvent":
            c = coins.get(e["mint"])
            if c is None:
                continue
            if len(c.tape) < ENTRY_TRADES:
                c.tape.append((e["slot"], e["is_buy"], int(e["sol_amount"])))
        else:  # CompleteEvent
            c = coins.get(e["mint"])
            if c is not None:
                c.complete = True
                c.decided = True


def qualifies(c):
    """The opening tape is a clean fast launch."""
    if len(c.tape) < ENTRY_TRADES:
        return False
    slot0, is_buy0, sol0 = c.tape[0]
    if not is_buy0 or sol0 >= MAX_T0_LAMPORTS:
        return False
    for _, is_buy, _ in c.tape:
        if not is_buy:
            return False
    if c.tape[2][0] - slot0 > FAST_SLOTS:
        return False
    return True


def has_pending(state, mint, side):
    for p in state.pending.values():
        if p.order["mint"] == mint and p.order["side"] == side:
            return True
    return False


def on_batch(state, batch):
    read_events(batch)
    orders = []
    cap = state.hello["caps"]["max_orders_per_batch"]
    tx = state.tx_fee_lamports()
    marks = {}
    for m in batch["marks"]:
        marks[m["mint"]] = (
            int(m["virtual_quote_reserves"]),
            int(m["virtual_token_reserves"]),
            int(m["real_quote_reserves"]),
        )

    for f in batch["fills"]:
        if f["client_id"].startswith("_"):  # the harness's own closes
            held.pop(f["mint"], None)
            selling.discard(f["mint"])
            continue
        h = held.get(f["mint"])
        if f["status"] != "rejected" and h is not None:
            h.tx_paid += int(f["tx_fee_lamports"])
        if f["side"] == "buy" and f["status"] == "filled" and h is None:
            held[f["mint"]] = Held(f["slot"], int(f["tx_fee_lamports"]))
        if f["side"] == "sell" and f["status"] == "filled":
            held.pop(f["mint"], None)
            selling.discard(f["mint"])
    for mint in list(selling):
        if not has_pending(state, mint, "sell"):
            selling.discard(mint)
    for mint in list(held):
        if mint not in state.positions and mint not in selling and not has_pending(state, mint, "buy"):
            del held[mint]

    # Exits first.
    for mint, pos in state.positions.items():
        if len(orders) >= cap:
            break
        if mint in selling:
            continue
        h = held.get(mint)
        if h is None:
            h = Held(state.slot, tx)
            held[mint] = h
        # A completed curve is closed by the harness itself; a sell sent after
        # that would only come back rejected, so leave it alone.
        cv = state.curves.get(mint)
        if cv is not None and cv.complete:
            continue
        mk = marks.get(mint)
        if mk is None:
            if cv is None:
                continue
            mk = (cv.virtual_quote_reserves, cv.virtual_token_reserves, cv.real_quote_reserves)
        vq, vt, rq = mk
        value = sell_value(pos.token_amount, vq, vt) - tx
        basis = pos.cost_lamports + h.tx_paid
        exit_now = False
        if basis > 0:
            if value * BPS >= basis * (BPS + TP_BPS):
                exit_now = True
            if value * BPS <= basis * (BPS - SL_BPS):
                exit_now = True
            if (
                state.slot - h.opened_slot >= TIME_SLOTS
                and value * BPS < basis * (BPS + TIME_MULT_BPS)
            ):
                exit_now = True
        if not exit_now:
            continue
        # Cap the sell so its quote never exceeds the real quote reserves.
        tokens = pos.token_amount
        q = sell_quote(tokens, vq, vt)
        guard = 0
        while q > rq and tokens > 0 and guard < 12:
            tokens = (tokens * rq) // q
            q = sell_quote(tokens, vq, vt)
            guard += 1
        if tokens <= 0:
            continue
        orders.append(
            {"side": "sell", "mint": mint, "token_amount": tokens, "max_slippage_bps": MAX_SLIPPAGE_BPS}
        )
        selling.add(mint)

    # Entries.
    free = state.free_cash_lamports() - tx * len(orders)
    open_slots = state.committed_position_count()
    for c in coins.values():
        if len(orders) >= cap:
            break
        if c.decided or c.complete or c.traded:
            continue
        if len(c.tape) < ENTRY_TRADES:
            continue
        c.decided = True
        if not qualifies(c):
            continue
        if open_slots >= state.hello["caps"]["max_open_positions"]:
            continue
        if has_pending(state, c.mint, "buy"):
            continue
        curve = state.curves.get(c.mint)
        if curve is None or curve.complete:
            continue
        amount = min(STAKE_LAMPORTS, state.max_buy_lamports(c.mint))
        if amount < MIN_BUY_LAMPORTS:
            continue
        if free < amount + tx:
            continue
        orders.append(
            {"side": "buy", "mint": c.mint, "quote_lamports": amount, "max_slippage_bps": MAX_SLIPPAGE_BPS}
        )
        free -= amount + tx
        c.traded = True
        open_slots += 1
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
