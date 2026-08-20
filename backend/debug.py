import httpx, asyncio

async def debug():
    # Check status
    async with httpx.AsyncClient(timeout=5) as c:
        r = await c.get("http://localhost:8000/api/bot/status")
        status = r.json()
        print(f"State: {status['state']}")
        print(f"Tick: {status['tick']}")
        print(f"Trades: {status['total_trades']}")
        print(f"Capital: {status['capital_available']}")
        print(f"Open: {len(status['open_positions'])}")
    
    # Check klines endpoint
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.get("http://localhost:8000/api/market/klines/BTCUSDT?limit=5")
        data = r.json()
        print(f"Klines for BTCUSDT: {len(data.get('klines', []))}")
        if data.get('klines'):
            print(f"  Last: {data['klines'][-1]}")

    # Check signals endpoint
    async with httpx.AsyncClient(timeout=5) as c:
        r = await c.get("http://localhost:8000/api/bot/signals")
        data = r.json()
        print(f"Open signals: {len(data.get('signals', []))}")
        print(f"Trade history: {len(data.get('trades', []))}")

asyncio.run(debug())
