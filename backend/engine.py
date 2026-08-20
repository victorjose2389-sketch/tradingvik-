import asyncio
import time
from typing import Optional

from models import BotState, Side, PositionResponse, TradeLog, StatusResponse, StrategyStat, BotConfigResponse
from strategies import STRATEGIES, _session_info
from market import MarketFeed, FOREX_PAIRS
from logger import get_logger


CAPITAL_INICIAL = 10.0
DAILY_TARGET_USD = 5.0
WITHDRAWAL_TARGET = 350.0

MAX_POSITIONS = 1
POSITION_SIZE_PCT = 0.10

PAYOUT_PCT = 0.85
MIN_TRADE = 1.0
MIN_TRADES_TO_EVAL = 5
COOLDOWN_SECONDS = 30
MAX_DAILY_TRADES = 8
MAX_DAILY_LOSS_PCT = 0.30
CONSECUTIVE_LOSS_PAUSE = 3
PAUSE_COOLDOWN_SECONDS = 1800

BINARY_PAIRS = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF"]

ACTIVE_STRATEGIES = list(STRATEGIES.keys())

STABLECOINS = {"USDCUSDT", "BUSDUSDT", "TUSDUSDT", "DAIUSDT", "FDUSDUSDT",
               "USD1USDT", "USDPUSDT", "USDDUSDT", "BFUSDUSDT", "WBEXUSDT",
               "XAUTUSDT", "USDC"}

logger = get_logger("engine")


class StrategyTracker:
    def __init__(self):
        self.trades = 0
        self.wins = 0
        self.losses = 0
        self.gross_profit = 0.0
        self.gross_loss = 0.0
        self.total_pnl = 0.0
        self.max_consecutive_losses = 0
        self.current_streak = 0

    def record_trade(self, pnl: float):
        self.trades += 1
        self.total_pnl += pnl
        if pnl > 0:
            self.wins += 1
            self.gross_profit += pnl
            if self.current_streak > 0:
                self.current_streak += 1
            else:
                self.current_streak = 1
        else:
            self.losses += 1
            self.gross_loss += abs(pnl)
            if self.current_streak < 0:
                self.current_streak -= 1
            else:
                self.current_streak = -1
            self.max_consecutive_losses = max(self.max_consecutive_losses, abs(self.current_streak))

    @property
    def win_rate(self) -> float:
        return (self.wins / self.trades * 100) if self.trades > 0 else 0.0

    @property
    def profit_factor(self) -> float:
        if self.gross_loss == 0:
            return 999.0 if self.gross_profit > 0 else 0.0
        return self.gross_profit / self.gross_loss

    @property
    def expectancy(self) -> float:
        if self.trades == 0:
            return 0.0
        avg_win = self.gross_profit / self.wins if self.wins > 0 else 0
        avg_loss = self.gross_loss / self.losses if self.losses > 0 else 0
        wr = self.wins / self.trades
        return avg_win * wr - avg_loss * (1 - wr)

    def is_qualified(self) -> bool:
        if self.trades < MIN_TRADES_TO_EVAL:
            return True
        return self.expectancy > 0 and self.max_consecutive_losses < 4


class BinaryPosition:
    def __init__(self, pid: int, strategy: str, symbol: str, side: Side,
                 capital: float, entry_price: float, confidence: float = 0.0,
                 expiry_minutes: int = 5):
        self.id = pid
        self.strategy = strategy
        self.symbol = symbol
        self.side = side
        self.capital = capital
        self.entry_price = entry_price
        self.current_price = entry_price
        self.pnl = 0.0
        self.open = True
        self.opened_at = time.time()
        self.expires_at = time.time() + (expiry_minutes * 60)
        self.confidence = confidence
        self.expiry_minutes = expiry_minutes
        self.result = ""

    @property
    def pnl_pct(self) -> float:
        if self.capital == 0:
            return 0.0
        return self.pnl / self.capital

    @property
    def time_remaining(self) -> float:
        return max(0, self.expires_at - time.time())

    def check_expiry(self, current_price: float) -> Optional[str]:
        self.current_price = current_price
        now = time.time()

        if now >= self.expires_at:
            if self.side == Side.BUY:
                win = current_price > self.entry_price
            else:
                win = current_price < self.entry_price

            if current_price == self.entry_price:
                self.pnl = 0.0
                self.result = "TIE"
            elif win:
                self.pnl = self.capital * PAYOUT_PCT
                self.result = "WIN"
            else:
                self.pnl = -self.capital
                self.result = "LOSS"

            self.open = False
            return "EXPIRED"

        return None

    def to_response(self) -> PositionResponse:
        if self.side == Side.BUY:
            unrealized = (self.current_price - self.entry_price) / self.entry_price * self.capital * PAYOUT_PCT if self.current_price > self.entry_price else -self.capital * (1 - (self.current_price - self.entry_price) / self.entry_price) if self.current_price < self.entry_price else 0
        else:
            unrealized = (self.entry_price - self.current_price) / self.entry_price * self.capital * PAYOUT_PCT if self.current_price < self.entry_price else -self.capital * (1 - (self.entry_price - self.current_price) / self.entry_price) if self.current_price > self.entry_price else 0

        return PositionResponse(
            id=self.id,
            strategy=self.strategy,
            symbol=self.symbol,
            side=self.side,
            capital=round(self.capital, 2),
            entry_price=round(self.entry_price, 5),
            current_price=round(self.current_price, 5),
            pnl=round(self.pnl, 4),
            pnl_pct=round(self.pnl_pct * 100, 2),
            confidence=round(self.confidence, 1),
            expiry_minutes=self.expiry_minutes,
            opened_at=self.opened_at,
        )


class SimulationEngine:
    def __init__(self):
        self.state = BotState.OFF
        self.capital_initial = CAPITAL_INICIAL
        self.capital_available = CAPITAL_INICIAL
        self.capital_locked = 0.0
        self.total_pnl = 0.0
        self.max_drawdown = 0.0
        self.peak_equity = CAPITAL_INICIAL
        self.positions: list[BinaryPosition] = []
        self.trades: list[TradeLog] = []
        self.equity_history: list[float] = [CAPITAL_INICIAL]
        self._pid_counter = 0
        self._tick = 0
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._market = MarketFeed()
        self._kline_cache: dict[str, list[dict]] = {}
        self._last_signal_check: dict[str, float] = {}
        self._bot_configs: list[dict] = []
        self._kline_pairs: list[str] = []
        self.market_filter: str = "all"
        self.custom_pairs: list[str] = []

        self.day_start_equity = CAPITAL_INICIAL
        self.day_start_time = time.time()
        self.daily_pnl = 0.0
        self.daily_target_reached = False
        self.daily_trades = 0

        self._strategy_trackers: dict[str, StrategyTracker] = {}
        self._active_strategies: list[str] = list(ACTIVE_STRATEGIES)
        self._consecutive_losses = 0
        self._consecutive_wins = 0
        self._pause_until = 0.0

        self.withdrawal_ready = False
        self.compounding_phase = 1
        self.phase_targets = {1: 15.0, 2: 25.0, 3: 50.0, 4: 100.0}
        self.total_withdrawn = 0.0
        self.trade_history_pnl: list[float] = []

        self.last_signal: Optional[dict] = None
        self.signal_history: list[dict] = []

        for sname in STRATEGIES:
            self._strategy_trackers[sname] = StrategyTracker()

    async def start(self):
        if self.state == BotState.ON:
            return
        self.state = BotState.ON
        self._running = True
        self._tick = 0

        self.day_start_equity = self.total_equity
        self.day_start_time = time.time()
        self.daily_pnl = 0.0
        self.daily_target_reached = False
        self.daily_trades = 0

        session_name, is_peak = _session_info()
        logger.info("=== BINARY OPTIONS SIGNAL SYSTEM ===")
        logger.info(f"Capital: ${self.capital_available:.2f} | Target: +${DAILY_TARGET_USD:.2f}/day")
        logger.info(f"Session: {session_name} | Peak hours: {'YES' if is_peak else 'NO'}")
        logger.info(f"Payout: {PAYOUT_PCT*100:.0f}% | Break-even WR: {1/(1+PAYOUT_PCT)*100:.1f}%")
        logger.info(f"Max daily trades: {MAX_DAILY_TRADES} | Max concurrent: {MAX_POSITIONS}")
        logger.info(f"Risk per trade: {POSITION_SIZE_PCT*100:.0f}% | Min trade: ${MIN_TRADE:.2f}")
        logger.info(f"Strategies ({len(ACTIVE_STRATEGIES)}): {', '.join(ACTIVE_STRATEGIES)}")
        logger.info(f"Pairs: {', '.join(BINARY_PAIRS)}")
        logger.info(f"Consecutive loss pause: {CONSECUTIVE_LOSS_PAUSE} | Cooldown: {PAUSE_COOLDOWN_SECONDS}s")

        await self._market.start()
        self._kline_pairs = BINARY_PAIRS

        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        if self.state == BotState.OFF:
            return
        self._running = False
        if self._task:
            self._task.cancel()
            self._task = None
        self._close_all("STOP")
        await self._market.stop()
        self.state = BotState.OFF
        logger.info("=== SYSTEM STOPPED ===")

    async def reset(self):
        await self.stop()
        self.capital_available = CAPITAL_INICIAL
        self.capital_locked = 0.0
        self.total_pnl = 0.0
        self.max_drawdown = 0.0
        self.peak_equity = CAPITAL_INICIAL
        self.positions.clear()
        self.trades.clear()
        self.equity_history = [CAPITAL_INICIAL]
        self._pid_counter = 0
        self._tick = 0
        self._last_signal_check.clear()
        self._kline_cache.clear()
        self._bot_configs.clear()
        self.day_start_equity = CAPITAL_INICIAL
        self.day_start_time = time.time()
        self.daily_pnl = 0.0
        self.daily_target_reached = False
        self.daily_trades = 0
        self._consecutive_losses = 0
        self._consecutive_wins = 0
        self._pause_until = 0.0
        self.withdrawal_ready = False
        self.compounding_phase = 1
        self.total_withdrawn = 0.0
        self.trade_history_pnl.clear()
        self.last_signal = None
        self.signal_history.clear()
        for tracker in self._strategy_trackers.values():
            tracker.__init__()
        self._active_strategies = list(ACTIVE_STRATEGIES)
        logger.info(f"=== ACCOUNT RESET === Capital: ${CAPITAL_INICIAL:.2f}")

    @property
    def total_equity(self) -> float:
        return round(self.capital_available + self.capital_locked + self.total_pnl, 6)

    @property
    def total_gain(self) -> float:
        return sum(t.pnl for t in self.trades if t.pnl > 0)

    @property
    def total_loss(self) -> float:
        return sum(abs(t.pnl) for t in self.trades if t.pnl < 0)

    def _get_active_pairs(self) -> list[str]:
        if self.market_filter == "forex":
            return FOREX_PAIRS
        if self.market_filter == "custom":
            return [p for p in self.custom_pairs if p in FOREX_PAIRS or p in BINARY_PAIRS]
        if self.market_filter == "binance":
            return [p for p in self._kline_cache.keys() if p not in STABLECOINS]
        return BINARY_PAIRS

    def _calculate_trade_size(self) -> float:
        balance = self.capital_available
        if balance < MIN_TRADE:
            return 0.0

        size = balance * POSITION_SIZE_PCT
        size = max(MIN_TRADE, min(size, balance))

        if self._consecutive_losses >= 2:
            size = MIN_TRADE

        return round(size, 2)

    def _adjust_risk(self):
        if self._consecutive_losses >= CONSECUTIVE_LOSS_PAUSE:
            self._pause_until = time.time() + PAUSE_COOLDOWN_SECONDS
            logger.warning(f"PAUSE: {self._consecutive_losses} consecutive losses — waiting {PAUSE_COOLDOWN_SECONDS}s")
            self._active_strategies = []
        elif self._consecutive_losses >= 4:
            logger.warning(f"Losing streak {self._consecutive_losses} — conservative mode")
            self._active_strategies = ["ema_ribbon", "liquidity_sweep", "trend_rider"]
        elif self._consecutive_losses >= 2:
            logger.info(f"Consecutive losses: {self._consecutive_losses} — reducing size to minimum")

        if self._consecutive_losses == 0 and self._consecutive_wins >= 3:
            if self._active_strategies != list(ACTIVE_STRATEGIES):
                self._active_strategies = list(ACTIVE_STRATEGIES)

    def _check_daily_target(self):
        if self.daily_target_reached:
            return
        current_equity = self.total_equity
        target_equity = self.day_start_equity + DAILY_TARGET_USD
        if current_equity >= target_equity:
            self.daily_target_reached = True
            profit = current_equity - self.day_start_equity
            logger.info(f"*** DAILY TARGET REACHED! *** ${current_equity:.2f} >= ${target_equity:.2f}")
            logger.info(f"*** Profit today: +${profit:.2f} ***")
            self._close_all("DAILY_TARGET")

        daily_loss = self.day_start_equity - current_equity
        if daily_loss >= self.day_start_equity * MAX_DAILY_LOSS_PCT:
            self.daily_target_reached = True
            logger.warning(f"*** DAILY LOSS LIMIT *** Lost ${daily_loss:.2f} — stopping for today")

        phase_target = self.phase_targets.get(self.compounding_phase)
        if phase_target and current_equity >= phase_target:
            logger.info(f"*** PHASE {self.compounding_phase} COMPLETE! *** ${current_equity:.2f} >= ${phase_target:.2f}")
            self.compounding_phase += 1
            if current_equity >= WITHDRAWAL_TARGET:
                self.withdrawal_ready = True
                logger.info(f"*** WITHDRAWAL TARGET REACHED! *** ${current_equity:.2f} >= ${WITHDRAWAL_TARGET:.2f}")

    async def _loop(self):
        kline_idx = 0
        while self._running:
            try:
                self._tick += 1
                self._check_daily_target()

                if self.daily_target_reached:
                    if self._tick % 30 == 0:
                        logger.info(f"Daily target reached. Equity: ${self.total_equity:.2f}. Waiting...")
                    await asyncio.sleep(10)
                    continue

                if time.time() < self._pause_until:
                    remaining = int(self._pause_until - time.time())
                    if self._tick % 10 == 0:
                        logger.info(f"Paused after {CONSECUTIVE_LOSS_PAUSE} losses. Resuming in {remaining}s")
                    await asyncio.sleep(5)
                    continue

                if self._active_strategies != list(ACTIVE_STRATEGIES) and self._consecutive_losses == 0:
                    self._active_strategies = list(ACTIVE_STRATEGIES)

                for sym in self._kline_pairs:
                    klines = await self._market.fetch_klines(sym, limit=100)
                    if klines:
                        self._kline_cache[sym] = klines

                for pos in self.positions[:]:
                    price = self._market.get_price(pos.symbol)
                    if price and price > 0:
                        reason = pos.check_expiry(price)
                        if reason:
                            self._close_position(pos, reason)

                if (len(self.positions) < MAX_POSITIONS
                        and self.capital_available >= MIN_TRADE
                        and self.daily_trades < MAX_DAILY_TRADES):
                    self._scan_signals()

                eq = self.total_equity
                self.equity_history.append(eq)
                if eq > self.peak_equity:
                    self.peak_equity = eq
                dd = (self.peak_equity - eq) / self.peak_equity * 100 if self.peak_equity > 0 else 0
                if dd > self.max_drawdown:
                    self.max_drawdown = dd

                if self._tick % 10 == 0:
                    session_name, is_peak = _session_info()
                    logger.info(
                        f"Tick {self._tick} | Equity: ${eq:.4f} | "
                        f"Open: {len(self.positions)} | "
                        f"Daily: ${self.daily_pnl:+.4f} | "
                        f"Trades today: {self.daily_trades}/{MAX_DAILY_TRADES} | "
                        f"Session: {session_name} ({'PEAK' if is_peak else 'off'}) | "
                        f"Losses: {self._consecutive_losses}"
                    )

                await asyncio.sleep(3)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Loop error: {e}")
                await asyncio.sleep(5)

    def _scan_signals(self):
        session_name, is_peak = _session_info()

        if not is_peak and self.compounding_phase < 3:
            if self._tick % 30 == 0:
                logger.debug(f"Off-peak session ({session_name}). Waiting for peak hours.")
            return

        active_pairs = self._get_active_pairs()
        active_strats = [(k, v) for k, v in STRATEGIES.items() if k in self._active_strategies]
        if not active_strats:
            return

        signals = []
        now = time.time()

        for sym in active_pairs:
            if len(signals) >= MAX_POSITIONS - len(self.positions):
                break

            klines = self._kline_cache.get(sym)
            if not klines or len(klines) < 30:
                continue

            price = self._market.get_price(sym) or klines[-1]["close"]
            if not price or price <= 0:
                continue

            if any(p.symbol == sym for p in self.positions):
                continue

            for sname, sdef in active_strats:
                if len(signals) >= MAX_POSITIONS - len(self.positions):
                    break

                key = f"{sym}_{sname}"
                last = self._last_signal_check.get(key, 0)
                if now - last < COOLDOWN_SECONDS:
                    continue

                try:
                    result = sdef["calc"](klines)
                except Exception:
                    continue

                if result and isinstance(result, dict):
                    direction = result.get("direction")
                    score = result.get("score", 0)
                    expiry = result.get("expiry", 5)

                    if direction and score >= 55:
                        side = Side.BUY if direction == "buy" else Side.SELL
                        signals.append((sym, sname, side, price, score, expiry))
                        self._last_signal_check[key] = now
                        break

        if not signals:
            return

        logger.info(f"Found {len(signals)} signal(s)")

        for sym, sname, side, price, score, expiry in signals:
            if self.capital_available < MIN_TRADE:
                break

            trade_size = self._calculate_trade_size()
            if trade_size <= 0:
                break

            self._open_position(sname, sym, side, trade_size, price, score, expiry)

    def _open_position(self, strategy: str, symbol: str, side: Side,
                       capital: float, price: float, confidence: float = 0.0,
                       expiry_minutes: int = 5):
        self._pid_counter += 1
        pos = BinaryPosition(self._pid_counter, strategy, symbol, side, capital, price, confidence, expiry_minutes)
        self.positions.append(pos)
        self.capital_available -= capital
        self.capital_locked += capital
        self.daily_trades += 1

        direction_label = "CALL" if side == Side.BUY else "PUT"
        logger.info(
            f"🔔 SIGNAL #{pos.id} {direction_label} {symbol} via {strategy} "
            f"Size: ${capital:.2f} Entry: {price:.5f} "
            f"Score: {confidence:.0f}/100 Expiry: {expiry_minutes}min"
        )

        signal_data = {
            "id": pos.id, "symbol": symbol, "direction": direction_label,
            "strategy": strategy, "price": price, "score": confidence,
            "expiry": expiry_minutes, "time": time.time()
        }
        self.last_signal = signal_data
        self.signal_history.append(signal_data)
        if len(self.signal_history) > 100:
            self.signal_history = self.signal_history[-100:]

    def _close_position(self, pos: BinaryPosition, reason: str):
        pnl = pos.pnl
        self.total_pnl += pnl
        self.capital_available += pos.capital + pnl
        self.capital_locked -= pos.capital
        self.positions.remove(pos)
        self.trade_history_pnl.append(pnl)

        if pnl > 0:
            self._consecutive_wins += 1
            self._consecutive_losses = 0
        elif pnl < 0:
            self._consecutive_losses += 1
            self._consecutive_wins = 0
        else:
            self._consecutive_wins = 0
            self._consecutive_losses = 0

        self.daily_pnl = self.total_equity - self.day_start_equity

        tracker = self._strategy_trackers.get(pos.strategy)
        if tracker:
            tracker.record_trade(pnl)

        self._adjust_risk()

        balance = self.capital_available + self.capital_locked + self.total_pnl

        self.trades.append(TradeLog(
            id=pos.id,
            strategy=pos.strategy,
            symbol=pos.symbol,
            side=pos.side,
            capital=round(pos.capital, 2),
            entry_price=round(pos.entry_price, 5),
            exit_price=round(pos.current_price, 5),
            pnl=round(pnl, 4),
            pnl_pct=round(pos.pnl_pct * 100, 2),
            reason=reason,
            balance=round(balance, 4),
            time=time.time(),
            confidence=round(pos.confidence, 1),
            expiry_minutes=pos.expiry_minutes,
            result=pos.result,
        ))

        result_emoji = "✅" if pnl > 0 else "❌" if pnl < 0 else "➖"
        direction_label = "CALL" if pos.side == Side.BUY else "PUT"
        logger.info(
            f"{result_emoji} CLOSE #{pos.id} {direction_label} {pos.symbol} "
            f"PnL: ${pnl:+.4f} ({pos.result}) "
            f"Balance: ${balance:.4f}"
        )

    def _close_all(self, reason: str):
        for pos in self.positions[:]:
            self._close_position(pos, reason)

    def _best_strategy(self) -> Optional[str]:
        best_name, best_score = None, float("-inf")
        for sname in self._active_strategies:
            tracker = self._strategy_trackers.get(sname)
            if tracker and tracker.total_pnl > best_score:
                best_score = tracker.total_pnl
                best_name = STRATEGIES.get(sname, {}).get("name", sname)
        return best_name

    def _strategy_ranking(self) -> list[dict]:
        ranking = []
        for sname in STRATEGIES:
            tracker = self._strategy_trackers.get(sname)
            if tracker and tracker.trades > 0:
                ranking.append({
                    "strategy": sname,
                    "name": STRATEGIES[sname]["name"],
                    "trades": tracker.trades,
                    "wins": tracker.wins,
                    "win_rate": round(tracker.win_rate, 1),
                    "profit_factor": round(tracker.profit_factor, 2),
                    "expectancy": round(tracker.expectancy, 6),
                    "max_consecutive_losses": tracker.max_consecutive_losses,
                    "pnl": round(tracker.total_pnl, 6),
                    "qualified": tracker.is_qualified(),
                    "active": sname in self._active_strategies,
                })
        ranking.sort(key=lambda r: r["pnl"], reverse=True)
        return ranking

    def get_status(self) -> StatusResponse:
        total_trades = len(self.trades)
        wins = sum(1 for t in self.trades if t.pnl > 0)
        losses = total_trades - wins

        strategies = []
        for sname, sdef in STRATEGIES.items():
            tracker = self._strategy_trackers.get(sname)
            t_trades = tracker.trades if tracker else 0
            t_wins = tracker.wins if tracker else 0
            t_pnl = tracker.total_pnl if tracker else 0.0
            is_active = sname in self._active_strategies
            strategies.append(StrategyStat(
                strategy=sname,
                name=sdef["name"],
                trades=t_trades,
                wins=t_wins,
                pnl=round(t_pnl, 6),
                last_signal="ACTIVE" if is_active else "OFF",
                max_drawdown=round(tracker.max_consecutive_losses, 1) if tracker else 0.0,
                equity=round(self.capital_initial + t_pnl, 6),
                score=round(t_pnl * 100, 4),
                win_rate=round(tracker.win_rate, 1) if tracker else 0.0,
                profit_factor=round(tracker.profit_factor, 2) if tracker else 0.0,
                expectancy=round(tracker.expectancy, 6) if tracker else 0.0,
            ))

        bot_configs = [
            BotConfigResponse(pair=b["pair"], grid_type=b.get("grid_type", "long"),
                              tp=b.get("tp", 30), sl=b.get("sl", 50),
                              created_at=b.get("created_at", 0))
            for b in self._bot_configs
        ]

        eq_hist = self.equity_history[-500:]

        session_name, is_peak = _session_info()

        return StatusResponse(
            state=self.state,
            capital_initial=self.capital_initial,
            capital_available=round(self.capital_available, 6),
            capital_locked=round(self.capital_locked, 6),
            total_equity=round(self.total_equity, 6),
            total_pnl=round(self.total_pnl, 6),
            total_gain=round(self.total_gain, 6),
            total_loss=round(self.total_loss, 6),
            max_drawdown=round(self.max_drawdown, 2),
            peak_equity=round(self.peak_equity, 6),
            open_positions=[p.to_response() for p in self.positions],
            trades=self.trades[-50:],
            total_trades=total_trades,
            wins=wins,
            losses=losses,
            win_rate=round(wins / total_trades * 100, 1) if total_trades > 0 else 0.0,
            tick=self._tick,
            equity_history=eq_hist,
            best_strategy=self._best_strategy(),
            strategies=strategies,
            bot_configs=bot_configs,
            market_filter=self.market_filter,
            compounding_phase=self.compounding_phase,
            withdrawal_ready=self.withdrawal_ready,
            withdrawal_target=WITHDRAWAL_TARGET,
            total_withdrawn=self.total_withdrawn,
            daily_pnl=round(self.daily_pnl, 4),
            daily_target_reached=self.daily_target_reached,
            consecutive_losses=self._consecutive_losses,
            consecutive_wins=self._consecutive_wins,
            current_session=f"{session_name} ({'PEAK' if is_peak else 'off'})",
            last_signal=self.last_signal,
            signal_history=self.signal_history[-20:],
        )
