import asyncio, sys
sys.path.insert(0, '.')
from market import MarketFeed
from strategies import STRATEGIES

async def test():
    m = MarketFeed()
    pairs = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT",
             "DOGEUSDT", "ADAUSDT", "AVAXUSDT", "DOTUSDT", "LINKUSDT"]
    
    for sym in pairs:
        klines = await m.fetch_klines(sym, limit=100)
        if not klines or len(klines) < 20:
            print(f'{sym}: only {len(klines)} klines')
            continue
        
        for sname, sdef in STRATEGIES.items():
            try:
                signal = sdef["calc"](klines)
            except Exception as e:
                signal = None
            if signal:
                price = klines[-1]["close"]
                print(f'SIGNAL: {sym} {signal.upper()} via {sdef["name"]} @ {price}')

asyncio.run(test())
