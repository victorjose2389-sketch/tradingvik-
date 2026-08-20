import asyncio
import json
import time

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from sse_starlette.sse import EventSourceResponse

import httpx

from engine import SimulationEngine, CAPITAL_INICIAL, PAYOUT_PCT, MIN_TRADE, BINARY_PAIRS
from strategies import STRATEGIES
from logger import capture
from market import FOREX_PAIRS

app = FastAPI(title="Binary Options Signal System")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

engine = SimulationEngine()


@app.on_event("startup")
async def startup():
    capture.start()
    print("[SERVER] Binary Options Signal System started")


@app.on_event("shutdown")
async def shutdown():
    capture.stop()


@app.post("/api/bot/start")
async def bot_start():
    await engine.start()
    return {"status": "ok", "state": engine.state.value}


@app.post("/api/bot/stop")
async def bot_stop():
    await engine.stop()
    return {"status": "ok", "state": engine.state.value}


@app.post("/api/bot/reset")
async def bot_reset():
    await engine.reset()
    return {"status": "ok", "state": engine.state.value}


@app.get("/api/bot/status")
async def bot_status():
    return engine.get_status()


@app.get("/api/mercados/pares")
async def mercados_pares():
    return {
        "crypto": [],
        "forex": [{"symbol": s, "exchange": "PocketOption", "tipo": "forex"} for s in FOREX_PAIRS],
        "binary": [{"symbol": s, "exchange": "PocketOption OTC", "tipo": "binary"} for s in BINARY_PAIRS],
        "total": len(FOREX_PAIRS) + len(BINARY_PAIRS),
    }


@app.get("/api/bot/stream")
async def bot_stream(request: Request):
    async def event_generator():
        while True:
            if await request.is_disconnected():
                break
            status = engine.get_status()
            yield {"event": "status", "data": json.dumps(status.model_dump(), default=str)}
            await asyncio.sleep(2)
    return EventSourceResponse(event_generator())


@app.get("/api/market/klines/{symbol}")
async def market_klines(symbol: str, limit: int = 200, interval: str = "5m"):
    ohlcv = await engine._market.fetch_klines(symbol.upper(), limit=limit, interval=interval)
    return {"symbol": symbol.upper(), "klines": ohlcv, "interval": interval}


@app.get("/api/bot/signals")
async def bot_signals():
    signals = []
    for pos in engine.positions:
        signals.append({
            "id": pos.id,
            "symbol": pos.symbol,
            "side": pos.side.value,
            "strategy": pos.strategy,
            "entry_price": pos.entry_price,
            "current_price": pos.current_price,
            "pnl": round(pos.pnl, 4),
            "pnl_pct": round(pos.pnl_pct * 100, 2),
            "confidence": round(pos.confidence, 1),
            "expiry_minutes": pos.expiry_minutes,
            "opened_at": pos.opened_at,
            "time_remaining": round(pos.time_remaining, 0),
        })
    return {
        "signals": signals,
        "trades": [
            {
                "id": t.id, "symbol": t.symbol, "side": t.side.value,
                "strategy": t.strategy, "entry_price": t.entry_price,
                "exit_price": t.exit_price, "pnl": t.pnl, "reason": t.reason,
                "time": t.time, "result": t.result, "confidence": t.confidence,
            }
            for t in engine.trades
        ],
        "last_signal": engine.last_signal,
        "signal_history": engine.signal_history[-20:],
    }


@app.get("/api/bot/logs")
async def bot_logs(request: Request):
    async def event_generator():
        async for entry in capture.stream():
            if await request.is_disconnected():
                break
            if entry.get("type") == "keepalive":
                yield {"event": "keepalive", "data": ""}
            else:
                yield {"event": "log", "data": json.dumps(entry)}
    return EventSourceResponse(event_generator())


@app.post("/api/bot/create")
async def bot_create(req: Request):
    body = await req.json()
    pair = body.get("pair", "").upper()
    grid_type = body.get("grid_type", "long")
    take_profit = float(body.get("take_profit", 30))
    stop_loss = float(body.get("stop_loss", 50))
    engine._bot_configs.append({
        "pair": pair, "grid_type": grid_type,
        "tp": take_profit, "sl": stop_loss,
        "created_at": time.time(),
    })
    return {"status": "ok", "pair": pair, "grid_type": grid_type, "tp": take_profit, "sl": stop_loss}


@app.post("/api/backtest")
async def backtest(req: Request):
    body = await req.json()
    symbol = body.get("symbol", "EURUSD").upper()
    strategy_name = body.get("strategy")
    interval = body.get("interval", "5m")
    limit = body.get("limit", 500)

    klines = []
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            resp = await client.get(
                "https://api.binance.com/api/v3/klines",
                params={"symbol": symbol, "interval": interval, "limit": limit},
            )
            if resp.status_code == 200:
                data = resp.json()
                klines = [{"time": k[0], "open": float(k[1]), "high": float(k[2]),
                           "low": float(k[3]), "close": float(k[4]), "volume": float(k[5])}
                          for k in data]
        except Exception as e:
            return {"error": f"No se pudieron obtener datos: {e}"}

    if not klines:
        return {"error": f"No hay datos para {symbol}"}

    trades = []
    equity = CAPITAL_INICIAL
    peak = equity
    max_dd = 0.0
    wins = 0
    losses_count = 0

    strats_to_test = [strategy_name] if strategy_name and strategy_name in STRATEGIES else list(STRATEGIES.keys())

    for sname in strats_to_test:
        sdef = STRATEGIES[sname]
        strat_trades = 0
        strat_wins = 0
        strat_pnl = 0.0
        strat_equity = CAPITAL_INICIAL
        strat_peak = strat_equity
        strat_max_dd = 0.0

        for i in range(sdef.get("min_klines", 30), len(klines) - 5):
            window = klines[:i + 1]
            try:
                result = sdef["calc"](window)
            except Exception:
                continue

            if result and isinstance(result, dict):
                direction = result.get("direction")
                score = result.get("score", 0)

                if direction and score >= 55:
                    entry_price = klines[i]["close"]
                    expiry_idx = min(i + 5, len(klines) - 1)
                    exit_price = klines[expiry_idx]["close"]

                    if direction == "buy":
                        win = exit_price > entry_price
                    else:
                        win = exit_price < entry_price

                    trade_size = max(MIN_TRADE, strat_equity * 0.10)
                    if win:
                        pnl = trade_size * PAYOUT_PCT
                        strat_wins += 1
                    else:
                        pnl = -trade_size

                    strat_pnl += pnl
                    strat_equity += pnl
                    strat_trades += 1

                    if strat_equity > strat_peak:
                        strat_peak = strat_equity
                    dd = (strat_peak - strat_equity) / strat_peak * 100 if strat_peak > 0 else 0
                    if dd > strat_max_dd:
                        strat_max_dd = dd

                    trades.append({
                        "strategy": sname,
                        "direction": direction,
                        "score": score,
                        "entry": entry_price,
                        "exit": exit_price,
                        "pnl": round(pnl, 4),
                        "result": "WIN" if win else "LOSS",
                        "bar_index": i,
                    })

        if strat_trades > 0:
            wr = strat_wins / strat_trades * 100
            trades_by_strat = [t for t in trades if t["strategy"] == sname]
            wins_by_strat = sum(1 for t in trades_by_strat if t["result"] == "WIN")
            trades_count_strat = len(trades_by_strat)
            total_pnl_strat = sum(t["pnl"] for t in trades_by_strat)

            if sname == strategy_name or len(strats_to_test) == 1:
                equity = strat_equity
                wins = strat_wins
                losses_count = strat_trades - strat_wins
                max_dd = strat_max_dd
            else:
                wins += strat_wins
                losses_count += (strat_trades - strat_wins)

    total_trades = len(trades)
    total_wins = sum(1 for t in trades if t["result"] == "WIN")
    total_pnl = sum(t["pnl"] for t in trades)
    final_equity = CAPITAL_INICIAL + total_pnl

    strat_results = {}
    for t in trades:
        s = t["strategy"]
        if s not in strat_results:
            strat_results[s] = {"trades": 0, "wins": 0, "pnl": 0.0}
        strat_results[s]["trades"] += 1
        if t["result"] == "WIN":
            strat_results[s]["wins"] += 1
        strat_results[s]["pnl"] += t["pnl"]

    ranking = []
    for sname, data in strat_results.items():
        ranking.append({
            "strategy": sname,
            "name": STRATEGIES.get(sname, {}).get("name", sname),
            "trades": data["trades"],
            "wins": data["wins"],
            "win_rate": round(data["wins"] / data["trades"] * 100, 1) if data["trades"] > 0 else 0,
            "pnl": round(data["pnl"], 4),
        })
    ranking.sort(key=lambda r: r["pnl"], reverse=True)

    return {
        "symbol": symbol,
        "interval": interval,
        "total_bars": len(klines),
        "total_trades": total_trades,
        "wins": total_wins,
        "losses": total_trades - total_wins,
        "win_rate": round(total_wins / total_trades * 100, 1) if total_trades > 0 else 0,
        "total_pnl": round(total_pnl, 4),
        "final_equity": round(final_equity, 4),
        "max_drawdown": round(max_dd, 2),
        "payout": f"{PAYOUT_PCT*100:.0f}%",
        "break_even_wr": f"{1/(1+PAYOUT_PCT)*100:.1f}%",
        "ranking": ranking,
        "trades": trades[-30:],
    }


@app.post("/api/optimize")
async def optimize(req: Request):
    body = await req.json()
    symbol = body.get("symbol", "EURUSD").upper()
    interval = body.get("interval", "5m")
    limit = body.get("limit", 500)

    klines = []
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            resp = await client.get(
                "https://api.binance.com/api/v3/klines",
                params={"symbol": symbol, "interval": interval, "limit": limit},
            )
            if resp.status_code == 200:
                data = resp.json()
                klines = [{"time": k[0], "open": float(k[1]), "high": float(k[2]),
                           "low": float(k[3]), "close": float(k[4]), "volume": float(k[5])}
                          for k in data]
        except Exception as e:
            return {"error": f"No se pudieron obtener datos: {e}"}

    if not klines:
        return {"error": f"No hay datos para {symbol}"}

    results = []
    for sname, sdef in STRATEGIES.items():
        equity = CAPITAL_INICIAL
        wins = 0
        trades_count = 0
        peak = equity
        max_dd = 0.0

        for i in range(sdef.get("min_klines", 30), len(klines) - 5):
            try:
                result = sdef["calc"](klines[:i + 1])
            except Exception:
                continue

            if result and isinstance(result, dict):
                direction = result.get("direction")
                score = result.get("score", 0)

                if direction and score >= 55:
                    entry_price = klines[i]["close"]
                    expiry_idx = min(i + 5, len(klines) - 1)
                    exit_price = klines[expiry_idx]["close"]

                    if direction == "buy":
                        win = exit_price > entry_price
                    else:
                        win = exit_price < entry_price

                    trade_size = max(MIN_TRADE, equity * 0.10)
                    if win:
                        pnl = trade_size * PAYOUT_PCT
                        wins += 1
                    else:
                        pnl = -trade_size

                    equity += pnl
                    trades_count += 1

                    if equity > peak:
                        peak = equity
                    dd = (peak - equity) / peak * 100 if peak > 0 else 0
                    if dd > max_dd:
                        max_dd = dd

        results.append({
            "strategy": sname,
            "name": sdef["name"],
            "trades": trades_count,
            "wins": wins,
            "win_rate": round(wins / trades_count * 100, 1) if trades_count > 0 else 0,
            "pnl": round(equity - CAPITAL_INICIAL, 4),
            "final_equity": round(equity, 4),
            "max_drawdown": round(max_dd, 2),
            "profit_factor": round((wins * PAYOUT_PCT * CAPITAL_INICIAL * 0.1) / max(1, (trades_count - wins) * CAPITAL_INICIAL * 0.1), 2) if trades_count > 0 else 0,
        })

    results.sort(key=lambda r: r["pnl"], reverse=True)
    return {"symbol": symbol, "results": results}


@app.post("/api/market/filter")
async def market_filter(req: Request):
    body = await req.json()
    filter_type = body.get("filter", "all")
    pairs = body.get("pairs", [])

    valid_filters = ["all", "binance", "forex", "custom"]
    if filter_type not in valid_filters:
        return {"error": f"Invalid filter. Use: {valid_filters}"}

    engine.market_filter = filter_type
    if filter_type == "custom":
        engine.custom_pairs = [p.upper() for p in pairs]

    return {
        "status": "ok",
        "market_filter": filter_type,
        "pairs_count": len(engine._get_active_pairs()) if hasattr(engine, '_get_active_pairs') else 0,
    }


@app.get("/api/market/filter")
async def market_filter_get():
    return {
        "market_filter": engine.market_filter,
        "custom_pairs": engine.custom_pairs,
    }


@app.get("/api/strategies/ranking")
async def strategies_ranking():
    return {"ranking": engine._strategy_ranking()}


app.mount("/static", StaticFiles(directory="../frontend", html=True), name="frontend")


@app.get("/")
async def root():
    return FileResponse("../frontend/index.html")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
