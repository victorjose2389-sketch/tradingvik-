import httpx, asyncio

async def check():
    async with httpx.AsyncClient(timeout=15) as c:
        resp = await c.get("https://api.binance.com/api/v3/exchangeInfo")
        data = resp.json()
        symbols = data.get("symbols", [])
        
        # Check actual fields
        btc = [s for s in symbols if s["symbol"] == "BTCUSDT"]
        if btc:
            print(f"BTCUSDT fields: {list(btc[0].keys())[:15]}")
            print(f"  status: {btc[0].get('status')}")
            print(f"  contractType: {btc[0].get('contractType')}")
            print(f"  permissions: {btc[0].get('permissions')}")
        
        # Count with current filter
        spot_current = [s["symbol"] for s in symbols if s.get("status") == "TRADING" and s.get("contractType") == "SPOT" and s["symbol"].endswith("USDT")]
        print(f"\nWith contractType==SPOT filter: {len(spot_current)} pairs")
        
        # Count with correct filter (no contractType check)
        spot_correct = [s["symbol"] for s in symbols if s.get("status") == "TRADING" and s["symbol"].endswith("USDT") and "SPOT" in s.get("permissions", [])]
        print(f"With permissions==SPOT filter: {len(spot_correct)} pairs")
        
        # Count simplest
        spot_simple = [s["symbol"] for s in symbols if s.get("status") == "TRADING" and s["symbol"].endswith("USDT")]
        print(f"Just TRADING + USDT: {len(spot_simple)} pairs")
        print(f"  First 5: {spot_simple[:5]}")

asyncio.run(check())
