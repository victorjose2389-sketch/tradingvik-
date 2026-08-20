import asyncio, sys
sys.path.insert(0, '.')
from market import MarketFeed

async def test():
    m = MarketFeed()
    klines = await m.fetch_klines('BTCUSDT', limit=10)
    print(f'BTCUSDT klines: {len(klines)}')
    if klines:
        last = klines[-1]
        print(f'  O={last["open"]} H={last["high"]} L={last["low"]} C={last["close"]} V={last["volume"]}')
    else:
        print('FAILED - no klines returned')

asyncio.run(test())
