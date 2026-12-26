import json
import sys
from collections import deque


class Bot:
    def __init__(self):
        self.config = {}
        self.warmup_bars = 0
        self.symbols = []
        self.price_scales = {}
        self.qty_scales = {}
        self.quote_scale = 1
        self.min_notional = 0
        self.max_orders_per_bar = 0
        self.max_open_positions = 0
        self.max_weight_bps = 10000
        self.history = {}
        self.peak_equity = 0
        self.peak_prices = {}
        self.tradable_bars = 0
        self.last_rebalance_bar = 0
        self.last_account = {"cash_quote_units": 0, "equity_quote_units": 0, "positions": []}

    @staticmethod
    def _number(value, default=0):
        try:
            return int(value)
        except (TypeError, ValueError, OverflowError):
            return default

    @staticmethod
    def _return(prices, periods):
        if len(prices) <= periods:
            return None
        base = prices[-periods - 1]
        if base <= 0:
            return None
        return prices[-1] / base - 1.0

    @classmethod
    def _score(cls, prices):
        short_return = cls._return(prices, 12)
        medium_return = cls._return(prices, 24)
        if short_return is None or medium_return is None:
            return None
        return short_return + 0.5 * medium_return

    def configure(self, message):
        self.config = message
        self.warmup_bars = self._number(message.get("warmup_bars"), 0)
        capital = message.get("capital", {})
        fees = message.get("fees", {})
        caps = message.get("caps", {})
        self.quote_scale = max(1, self._number(capital.get("quote_scale"), 1))
        self.min_notional = max(0, self._number(fees.get("min_notional_quote_units"), 0))
        self.max_orders_per_bar = max(0, self._number(caps.get("max_orders_per_bar"), 0))
        self.max_open_positions = max(0, self._number(caps.get("max_open_positions"), 0))
        self.max_weight_bps = max(0, self._number(caps.get("max_weight_bps"), 10000))
        self.symbols = sorted(
            item.get("symbol") for item in message.get("symbols", [])
            if isinstance(item, dict) and isinstance(item.get("symbol"), str)
        )
        for item in message.get("symbols", []):
            if not isinstance(item, dict) or not isinstance(item.get("symbol"), str):
                continue
            symbol = item["symbol"]
            self.price_scales[symbol] = max(1, self._number(item.get("price_scale"), 1))
            self.qty_scales[symbol] = max(1, self._number(item.get("qty_scale"), 1))
            self.history[symbol] = deque(maxlen=120)
            self.peak_prices[symbol] = 0

    def strategy_orders(self, seq, bars, account):
        self.last_account = account
        bar_map = {}
        for bar in bars:
            if not isinstance(bar, dict):
                continue
            symbol = bar.get("symbol")
            close = self._number(bar.get("c"), 0)
            if symbol in self.history and close > 0:
                self.history[symbol].append(close)
                bar_map[symbol] = close

        if seq < self.warmup_bars or not bar_map:
            return []

        self.tradable_bars += 1
        equity = max(0, self._number(account.get("equity_quote_units"), 0))
        self.peak_equity = max(self.peak_equity, equity)
        positions = {
            p.get("symbol"): max(0, self._number(p.get("qty"), 0))
            for p in account.get("positions", []) if isinstance(p, dict)
        }

        held = [symbol for symbol, qty in positions.items() if qty > 0]
        drawdown_exit = False
        for symbol in held:
            close = bar_map.get(symbol)
            if close is None:
                continue
            self.peak_prices[symbol] = max(self.peak_prices.get(symbol, close), close)
            peak = self.peak_prices[symbol]
            if peak > 0 and close <= peak * 0.93:
                drawdown_exit = True

        if drawdown_exit:
            return [
                {"side": "sell", "client_id": "s{}-{}".format(seq, symbol),
                 "symbol": symbol, "qty": str(positions[symbol]), "max_slippage_bps": 100}
                for symbol in sorted(held) if positions[symbol] > 0 and symbol in bar_map
            ]

        if self.tradable_bars > 68:
            return []
        if self.tradable_bars - self.last_rebalance_bar < 6:
            return []
        self.last_rebalance_bar = self.tradable_bars

        candidates = []
        returns_12 = {}
        returns_24 = {}
        for symbol in self.symbols:
            prices = self.history[symbol]
            r12 = self._return(prices, 12)
            r24 = self._return(prices, 24)
            returns_12[symbol] = r12
            returns_24[symbol] = r24
            score = self._score(prices)
            if score is not None:
                candidates.append((score, symbol))
        candidates.sort(key=lambda entry: (-entry[0], 0 if entry[1] == "SOL" else 1, entry[1]))
        best = candidates[0][1] if candidates else None

        target_weight = 0.0
        if best is not None:
            if returns_24[best] is not None and returns_24[best] < -0.04:
                target_weight = 0.0
            elif returns_12[best] is not None and returns_12[best] > 0:
                target_weight = 0.70
            else:
                target_weight = 0.35

        orders = []
        cash = max(0, self._number(account.get("cash_quote_units"), 0))
        for symbol in sorted(set(held) | ({best} if best else set())):
            if symbol not in bar_map:
                continue
            price = bar_map[symbol]
            price_scale = self.price_scales.get(symbol, 1)
            qty_scale = self.qty_scales.get(symbol, 1)
            current_qty = positions.get(symbol, 0)
            current_value = current_qty * price * self.quote_scale // (qty_scale * price_scale)
            weight = current_value / equity if equity > 0 else 0.0
            desired = target_weight if symbol == best else 0.0
            if abs(weight - desired) < 0.05:
                continue
            if desired <= 0:
                if current_qty > 0:
                    orders.append({"side": "sell", "client_id": "s{}-{}".format(seq, symbol),
                                   "symbol": symbol, "qty": str(current_qty), "max_slippage_bps": 100})
                continue
            target_value = int(equity * desired)
            notional = max(0, target_value - current_value)
            notional = min(notional, cash)
            if notional >= self.min_notional:
                orders.append({"side": "buy", "client_id": "b{}-{}".format(seq, symbol),
                               "symbol": symbol, "notional_quote_units": str(notional),
                               "max_slippage_bps": 100})
        return orders

    def batch_reply(self, message):
        seq = self._number(message.get("seq"), 0)
        bars = message.get("bars", [])
        account = message.get("account", {})
        if not isinstance(bars, list):
            bars = []
        if not isinstance(account, dict):
            account = {}
        proposals = self.strategy_orders(seq, bars, account)
        bar_prices = {
            bar.get("symbol"): self._number(bar.get("c"), 0)
            for bar in bars if isinstance(bar, dict)
        }
        positions = {}
        for item in account.get("positions", []):
            if isinstance(item, dict) and isinstance(item.get("symbol"), str):
                positions[item["symbol"]] = max(0, self._number(item.get("qty"), 0))
        equity = max(0, self._number(account.get("equity_quote_units"), 0))
        cash = max(0, self._number(account.get("cash_quote_units"), 0))
        open_count = sum(1 for qty in positions.values() if qty > 0)
        weight_limit = equity * min(self.max_weight_bps, 10000) // 10000
        weight_limit = weight_limit * 98 // 100

        accepted = []
        for order in proposals:
            if len(accepted) >= self.max_orders_per_bar:
                break
            symbol = order["symbol"]
            if order["side"] == "sell":
                if positions.get(symbol, 0) > 0:
                    accepted.append(order)
                    positions[symbol] = 0
                    open_count = max(0, open_count - 1)
                continue
            if order["side"] != "buy":
                continue
            if positions.get(symbol, 0) <= 0 and open_count >= self.max_open_positions:
                continue
            price = bar_prices.get(symbol, 0)
            price_scale = self.price_scales.get(symbol, 1)
            qty_scale = self.qty_scales.get(symbol, 1)
            current_value = positions.get(symbol, 0) * price * self.quote_scale // (qty_scale * price_scale)
            remaining_weight = max(0, weight_limit - current_value)
            notional = min(self._number(order.get("notional_quote_units"), 0), remaining_weight, cash)
            if notional < self.min_notional:
                continue
            bounded = dict(order)
            bounded["notional_quote_units"] = str(notional)
            accepted.append(bounded)
            cash -= notional
            if positions.get(symbol, 0) <= 0:
                open_count += 1
            positions[symbol] = max(1, positions.get(symbol, 0))
        return {"type": "reply", "seq": seq, "orders": accepted}


def main():
    bot = Bot()
    for raw_line in sys.stdin:
        try:
            message = json.loads(raw_line)
            if not isinstance(message, dict):
                continue
            message_type = message.get("type")
            if message_type == "hello":
                bot.configure(message)
            elif message_type == "batch":
                reply = bot.batch_reply(message)
                sys.stdout.write(json.dumps(reply, separators=(",", ":")) + "\n")
                sys.stdout.flush()
        except Exception:
            continue


if __name__ == "__main__":
    main()
