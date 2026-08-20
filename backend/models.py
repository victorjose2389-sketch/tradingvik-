from pydantic import BaseModel
from enum import Enum
from typing import Optional


class BotState(str, Enum):
    OFF = "Apagado"
    ON = "Encendido"


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class SignalRequest(BaseModel):
    symbol: str
    strategy: str
    side: Side
    price: float
    equity: float


class PositionResponse(BaseModel):
    id: int
    strategy: str
    symbol: str
    side: Side
    capital: float
    entry_price: float
    current_price: float
    pnl: float
    pnl_pct: float
    confidence: float = 0.0
    expiry_minutes: int = 5
    opened_at: float = 0.0


class TradeLog(BaseModel):
    id: int
    strategy: str
    symbol: str
    side: Side
    capital: float
    entry_price: float
    exit_price: float
    pnl: float
    pnl_pct: float
    reason: str
    balance: float = 0.0
    time: float = 0.0
    confidence: float = 0.0
    expiry_minutes: int = 5
    result: str = ""


class StrategyStat(BaseModel):
    strategy: str
    name: str
    trades: int = 0
    wins: int = 0
    pnl: float = 0.0
    last_signal: Optional[str] = None
    max_drawdown: float = 0.0
    equity: float = 0.0
    score: float = 0.0
    win_rate: float = 0.0
    profit_factor: float = 0.0
    expectancy: float = 0.0


class BotConfigResponse(BaseModel):
    pair: str
    grid_type: str = "long"
    tp: float = 30.0
    sl: float = 50.0
    created_at: float = 0.0


class StatusResponse(BaseModel):
    state: BotState
    capital_initial: float
    capital_available: float
    capital_locked: float
    total_equity: float
    total_pnl: float
    total_gain: float = 0.0
    total_loss: float = 0.0
    max_drawdown: float = 0.0
    peak_equity: float = 0.0
    open_positions: list[PositionResponse]
    trades: list[TradeLog]
    total_trades: int
    wins: int
    losses: int
    win_rate: float
    tick: int
    equity_history: list[float] = []
    best_strategy: Optional[str] = None
    strategies: list[StrategyStat] = []
    bot_configs: list[BotConfigResponse] = []
    market_filter: str = "all"
    compounding_phase: int = 1
    withdrawal_ready: bool = False
    withdrawal_target: float = 350.0
    total_withdrawn: float = 0.0
    daily_pnl: float = 0.0
    daily_target_reached: bool = False
    consecutive_losses: int = 0
    consecutive_wins: int = 0
    current_session: str = ""
    last_signal: Optional[dict] = None
    signal_history: list[dict] = []


class MarketFilter(str, Enum):
    ALL = "all"
    BINANCE = "binance"
    FOREX = "forex"
    CUSTOM = "custom"
