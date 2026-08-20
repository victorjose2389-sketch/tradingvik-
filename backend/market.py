"""
Fuente de datos de mercado — Binance WebSocket + Forex REST polling.
Optimizado para pares forex de binary options.
"""

import asyncio
import json
import time
from typing import Optional

import httpx
import websockets

from logger import get_logger

logger = get_logger("market")

FOREX_PAIRS = [
    "EURUSD", "GBPUSD", "USDJPY", "USDCAD", "USDCHF", "AUDUSD", "NZDUSD",
    "EURGBP", "EURJPY", "EURCHF", "EURAUD", "EURNZD", "EURCAD",
    "GBPJPY", "GBPCHF", "GBPAUD", "GBPNZD", "GBPCAD",
    "AUDJPY", "AUDCHF", "AUDCAD", "AUDNZD",
    "NZDJPY", "NZDCHF", "NZDCAD",
    "CADJPY", "CADCHF", "CHFJPY",
    "USDMXN", "USDZAR", "USDBRL", "USDTRY", "USDSEK", "USDNOK",
    "USDSGD", "USDHKD", "USDKRW",
    "EURTRY", "EURSEK", "EURNOK", "EURPLN", "EURHUF", "EURCZK",
    "GBPTRY", "GBPSEK", "GBPNOK", "GBPPLN",
    "AUDCNH", "AUDHKD", "AUDSGD",
    "NZDSGD", "NZDHKD",
    "SGDJPY", "CNHJPY", "HKDJPY",
]

_FOREX_BASE = {
    "EUR": "EURUSD", "GBP": "GBPUSD", "AUD": "AUDUSD",
    "NZD": "NZDUSD", "USD": "USDCAD",
    "CHF": "USDCHF", "JPY": "USDJPY", "CAD": "USDCAD",
    "MXN": "USDMXN", "ZAR": "USDZAR", "BRL": "USDBRL",
    "TRY": "USDTRY", "SEK": "USDSEK", "NOK": "USDNOK",
    "SGD": "USDSGD", "HKD": "USDHKD", "KRW": "USDKRW",
    "PLN": "EURPLN", "HUF": "EURHUF", "CZK": "EURCZK",
    "CNH": "USDCNH",
}


class MarketFeed:
    def __init__(self):
        self._prices: dict[str, float] = {}
        self._forex_rates: dict[str, float] = {}
        self._pairs_spot: list[str] = []
        self._pairs_futures: list[str] = []
        self._running = False
        self._tasks: list[asyncio.Task] = []
        self._ws_connected = False
        self._forex_updated = 0.0
        self._http_client: Optional[httpx.AsyncClient] = None

    async def start(self):
        self._running = True
        logger.info("Starting market feeds...")
        self._http_client = httpx.AsyncClient(timeout=15)
        self._tasks.append(asyncio.create_task(self._binance_ws_spot()))
        self._tasks.append(asyncio.create_task(self._binance_ws_futures()))
        self._tasks.append(asyncio.create_task(self._forex_poller()))
        await asyncio.sleep(3)
        logger.info(f"Market feeds active — {len(self._prices)} crypto pairs, {len(self._forex_rates)} forex rates")

    async def stop(self):
        self._running = False
        for t in self._tasks:
            t.cancel()
        self._tasks.clear()
        if self._http_client:
            await self._http_client.aclose()
            self._http_client = None
        logger.info("Market feeds stopped")

    async def load_pairs(self) -> dict:
        if not self._http_client:
            self._http_client = httpx.AsyncClient(timeout=15)
        try:
            resp = await self._http_client.get("https://api.binance.com/api/v3/ticker/24hr")
            if resp.status_code != 200:
                raise Exception(f"HTTP {resp.status_code}")
            tickers = resp.json()
            exclude = {"USDCUSDT", "BUSDUSDT", "TUSDUSDT", "DAIUSDT", "FDUSDUSDT",
                       "USD1USDT", "USDPUSDT", "USDDUSDT", "BFUSDUSDT", "WBEXUSDT",
                       "XAUTUSDT", "WBETHUSDT", "WBTCUSDT", "STETHUSDT", "BETHUSDT",
                       "PAXGUSDT", "AEURUSDT"}
            usdt_tickers = [
                t for t in tickers
                if t.get("symbol", "").endswith("USDT")
                and float(t.get("quoteVolume", 0)) > 0
                and t.get("symbol", "") not in exclude
            ]
            usdt_tickers.sort(key=lambda t: float(t.get("quoteVolume", 0)), reverse=True)
            top_pairs = [t["symbol"] for t in usdt_tickers[:80]]
            self._pairs_spot = top_pairs
            self._pairs_futures = top_pairs
            logger.info(f"Loaded {len(top_pairs)} top-volume USDT pairs")
        except Exception as e:
            logger.error(f"Error loading pairs: {e}")
            self._pairs_spot = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"]
            self._pairs_futures = self._pairs_spot
        return {"spot": self._pairs_spot, "futures": self._pairs_futures}

    async def _binance_ws_spot(self):
        uri = "wss://stream.binance.com:9443/ws/!miniTicker@arr"
        await self._ws_loop(uri, "spot")

    async def _binance_ws_futures(self):
        uri = "wss://fstream.binance.com/ws/!miniTicker@arr"
        await self._ws_loop(uri, "future")

    async def _ws_loop(self, uri: str, market_type: str):
        while self._running:
            try:
                async with websockets.connect(uri, ping_interval=20) as ws:
                    self._ws_connected = True
                    logger.info(f"WebSocket connected: {market_type}")
                    async for raw in ws:
                        if not self._running:
                            break
                        try:
                            data = json.loads(raw)
                            for ticker in data:
                                sym = ticker.get("s", "")
                                price = float(ticker.get("c", 0))
                                if price > 0 and sym.endswith("USDT"):
                                    self._prices[sym] = price
                        except Exception:
                            continue
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning(f"WebSocket {market_type} disconnected: {e}")
                await asyncio.sleep(5)

    async def _forex_poller(self):
        while self._running:
            try:
                if not self._http_client:
                    self._http_client = httpx.AsyncClient(timeout=10)
                resp = await self._http_client.get(
                    "https://open.er-api.com/v6/latest/USD",
                    headers={"Accept": "application/json"},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    rates = data.get("rates", {})
                    for currency, rate in rates.items():
                        self._forex_rates[currency] = float(rate)
                    self._forex_updated = time.time()
            except Exception:
                try:
                    if not self._http_client:
                        self._http_client = httpx.AsyncClient(timeout=10)
                    resp2 = await self._http_client.get(
                        "https://api.exchangerate-api.com/v4/latest/USD",
                    )
                    if resp2.status_code == 200:
                        data = resp2.json()
                        rates = data.get("rates", {})
                        for currency, rate in rates.items():
                            self._forex_rates[currency] = float(rate)
                        self._forex_updated = time.time()
                except Exception:
                    pass
            await asyncio.sleep(10)

    def _calc_forex(self, symbol: str) -> Optional[float]:
        if not self._forex_rates:
            return None
        if symbol == "USDCAD":
            return 1.0 / self._forex_rates.get("CAD", 1)
        if symbol == "USDCHF":
            return 1.0 / self._forex_rates.get("CHF", 1)
        if symbol == "USDJPY":
            return 1.0 / self._forex_rates.get("JPY", 1)
        if symbol.startswith("USD") and len(symbol) == 6:
            quote = symbol[3:]
            if quote in self._forex_rates:
                return 1.0 / self._forex_rates[quote]
        if symbol.endswith("USD") and len(symbol) == 6:
            base = symbol[:3]
            if base in self._forex_rates:
                return self._forex_rates[base]
        if len(symbol) == 6:
            b, q = symbol[:3], symbol[3:]
            b_usd = self._forex_rates.get(b) if b != "USD" else 1.0
            q_usd = self._forex_rates.get(q) if q != "USD" else 1.0
            if b_usd and q_usd:
                return b_usd / q_usd
        return None

    def get_price(self, symbol: str) -> Optional[float]:
        crypto = self._prices.get(symbol)
        if crypto is not None:
            return crypto
        return self._calc_forex(symbol)

    def get_all_crypto_pairs(self) -> list[str]:
        return list(self._prices.keys())

    def get_all_forex_rates(self) -> dict[str, float]:
        rates = {}
        for sym in FOREX_PAIRS:
            p = self._calc_forex(sym)
            if p is not None:
                rates[sym] = p
        return rates

    async def fetch_klines(self, symbol: str, limit: int = 100, interval: str = "5m") -> list[dict]:
        if not self._http_client:
            self._http_client = httpx.AsyncClient(timeout=15)
        try:
            resp = await self._http_client.get(
                "https://api.binance.com/api/v3/klines",
                params={"symbol": symbol, "interval": interval, "limit": limit},
            )
            if resp.status_code != 200:
                return []
            data = resp.json()
            return [
                {"time": k[0], "open": float(k[1]), "high": float(k[2]),
                 "low": float(k[3]), "close": float(k[4]), "volume": float(k[5])}
                for k in data
            ]
        except Exception:
            return []

    async def get_ticker(self, symbol: str) -> Optional[float]:
        return self.get_price(symbol)

    async def close(self):
        await self.stop()
